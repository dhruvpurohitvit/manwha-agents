"""One big model on the GPU at a time, even across separate processes."""
from __future__ import annotations
import contextlib, gc, os, sqlite3, sys, threading, time, uuid
import psutil


class Paused(RuntimeError):
    pass


def release_memory() -> None:
    gc.collect()
    torch = sys.modules.get("torch")  # only if some backend already loaded it
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def _same(pid: int, born: float) -> psutil.Process | None:
    """The process only if it is still the one we meant: numbers are reused."""
    try:
        p = psutil.Process(pid)
        return p if abs(p.create_time() - born) < 1 and p.status() != psutil.STATUS_ZOMBIE else None
    except psutil.Error:
        return None


def _children(db) -> sqlite3.Connection:
    c = sqlite3.connect(str(db), timeout=30, isolation_level=None)
    c.execute("CREATE TABLE IF NOT EXISTS children(pid INTEGER PRIMARY KEY, born REAL, exe TEXT, owner INTEGER, owner_born REAL)")
    return c


def remember_child(db, pid: int) -> None:
    p = psutil.Process(pid)
    with contextlib.closing(_children(db)) as c:
        c.execute("REPLACE INTO children VALUES(?,?,?,?,?)", (pid, p.create_time(), p.exe(), os.getpid(), psutil.Process().create_time()))


def stop_leftovers(db) -> int:
    """If Bear was killed, its model server lives on and holds graphics memory. Stop it, and nothing else."""
    n = 0
    with contextlib.closing(_children(db)) as c:
        for pid, born, exe, owner, owner_born in c.execute("SELECT * FROM children").fetchall():
            if _same(owner, owner_born):
                continue
            p = _same(pid, born)
            with contextlib.suppress(psutil.Error):
                if p and p.exe() == exe:
                    p.kill()
                    p.wait(10)
                    n += 1
            c.execute("DELETE FROM children WHERE pid=? AND owner=?", (pid, owner))
    return n


class VramMutex:
    """Lease lifecycle: wait -> hold (heartbeat) -> unload -> release. A lease from a dead process is taken over."""

    def __init__(self, db: str, slots: int = 1, ttl: float = 20):
        self.db, self.slots, self.ttl = str(db), max(1, slots), ttl
        with self._con() as c:
            c.execute("CREATE TABLE IF NOT EXISTS gpu_lease(slot INTEGER PRIMARY KEY, token TEXT, stage TEXT, pid INTEGER, born REAL, beat REAL)")

    @contextlib.contextmanager
    def _con(self):
        c = sqlite3.connect(self.db, timeout=30, isolation_level=None)
        try:
            c.execute("PRAGMA busy_timeout=30000")
            yield c
        finally:
            c.close()

    def _dead(self, pid: int, born: float, beat: float) -> bool:
        return _same(pid, born) is None  # alive but slow still holds real GPU memory: never steal it

    def _try(self, stage: str) -> tuple[int, str] | None:
        with self._con() as c:
            c.execute("BEGIN IMMEDIATE")
            held = {r[0]: r[1:] for r in c.execute("SELECT slot,pid,born,beat FROM gpu_lease")}
            for s in range(self.slots):
                if s in held and not self._dead(*held[s]):
                    continue
                t = uuid.uuid4().hex
                c.execute("REPLACE INTO gpu_lease VALUES(?,?,?,?,?,?)", (s, t, stage, os.getpid(), psutil.Process().create_time(), time.time()))
                c.execute("COMMIT")
                return s, t
            c.execute("COMMIT")
            return None

    def holders(self) -> list[tuple]:
        with self._con() as c:
            return c.execute("SELECT slot,stage,pid,beat FROM gpu_lease").fetchall()

    @contextlib.contextmanager
    def lease(self, stage: str, timeout: float = 3600, unload=None, stop: threading.Event | None = None):
        end, got = time.monotonic() + timeout, None
        while not (got := self._try(stage)):
            if stop is not None and stop.is_set():
                raise Paused(stage)
            if time.monotonic() > end:
                raise TimeoutError(f"still in use by another Bear after {timeout:.0f}s: {self.holders()}")
            time.sleep(.05)
        slot, token = got
        stop = threading.Event()

        def beat():
            while not stop.wait(self.ttl / 4):
                with self._con() as c:
                    c.execute("UPDATE gpu_lease SET beat=? WHERE slot=? AND token=?", (time.time(), slot, token))
        th = threading.Thread(target=beat, daemon=True)
        th.start()
        try:
            yield token
        finally:
            try:
                if unload:
                    unload()
                release_memory()  # memory is freed before anyone else may enter
            finally:
                stop.set()
                th.join()
                with self._con() as c:
                    c.execute("DELETE FROM gpu_lease WHERE slot=? AND token=?", (slot, token))
