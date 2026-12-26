"""One big model on the GPU at a time, even across separate processes."""
from __future__ import annotations
import contextlib, gc, os, sqlite3, sys, threading, time, uuid
import psutil


def release_memory() -> None:
    gc.collect()
    torch = sys.modules.get("torch")  # only if some backend already loaded it
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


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
        try:
            if abs(psutil.Process(pid).create_time() - born) > 1:
                return True  # the number was reused by another program
        except psutil.Error:
            return True
        return False  # alive but slow is still holding real GPU memory: never steal it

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
    def lease(self, stage: str, timeout: float = 3600, unload=None):
        end, got = time.monotonic() + timeout, None
        while not (got := self._try(stage)):
            if time.monotonic() > end:
                raise TimeoutError(f"GPU still busy after {timeout:.0f}s: {self.holders()}")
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
