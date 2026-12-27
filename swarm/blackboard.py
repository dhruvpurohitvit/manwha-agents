"""The shared board. Agents never talk to each other: they read tasks here and leave results and scent here."""
from __future__ import annotations
from collections.abc import Sequence
import contextlib, json, sqlite3, threading, time, uuid
from .schemas import SwarmTask

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
  key TEXT PRIMARY KEY, kind TEXT NOT NULL, segment INTEGER NOT NULL, payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN('ready','leased','done','dead')),
  priority REAL NOT NULL, scent REAL NOT NULL DEFAULT 0, scented REAL NOT NULL, born REAL NOT NULL,
  gpu INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  not_before REAL NOT NULL DEFAULT 0, token TEXT, lease_until REAL, result TEXT, error TEXT, started REAL, seconds REAL);
CREATE INDEX IF NOT EXISTS ready ON tasks(status, kind);
CREATE TABLE IF NOT EXISTS needs(task TEXT NOT NULL, need TEXT NOT NULL, PRIMARY KEY(task, need));
CREATE INDEX IF NOT EXISTS needed ON needs(need);
CREATE TABLE IF NOT EXISTS log(at REAL, key TEXT, event TEXT, note TEXT);
"""
FADE = .02  # scent lost per second
AGE = .005  # waiting tasks slowly rise, so nothing starves


class LostLease(RuntimeError):
    pass


class Blackboard:
    def __init__(self, path, lease_seconds: float = 60):
        self.path, self.ttl, self._local = str(path), lease_seconds, threading.local()
        self.con.executescript(SCHEMA)

    @property
    def con(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = self._local.c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            for p in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=30000", "foreign_keys=ON"):
                c.execute("PRAGMA " + p)
        return c

    @contextlib.contextmanager
    def tx(self):
        c = self.con
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    def _add(self, c, tasks: list[SwarmTask]) -> int:
        n, now = 0, time.time()
        for t in tasks:
            cur = c.execute("INSERT OR IGNORE INTO tasks(key,kind,segment,payload,priority,scented,born,gpu,max_attempts) VALUES(?,?,?,?,?,?,?,?,?)",
                            (t.key, t.kind, t.segment, json.dumps(t.payload, sort_keys=True), t.priority, now, now, t.gpu, t.max_attempts))
            if cur.rowcount:
                n += 1
                c.executemany("INSERT OR IGNORE INTO needs VALUES(?,?)", [(t.key, k) for k in t.needs])
        return n

    def add(self, *tasks: SwarmTask) -> int:
        """Same key twice is one task."""
        with self.tx() as c:
            return self._add(c, list(tasks))

    def lease(self, kinds: list[str]) -> dict | None:
        now, token = time.time(), uuid.uuid4().hex
        with self.tx() as c:
            self._recover(c, now)
            r = c.execute(f"""SELECT key FROM tasks t WHERE status='ready' AND not_before<=? AND kind IN({','.join('?' * len(kinds))})
                AND NOT EXISTS(SELECT 1 FROM needs n LEFT JOIN tasks d ON d.key=n.need WHERE n.task=t.key AND COALESCE(d.status,'')<>'done')
                ORDER BY priority + MAX(0, scent-(?-scented)*{FADE}) + (?-born)*{AGE} DESC, segment, born, key LIMIT 1""", (now, *kinds, now, now)).fetchone()
            if not r:
                return None
            c.execute("UPDATE tasks SET status='leased',token=?,lease_until=?,attempts=attempts+1,started=? WHERE key=?", (token, now + self.ttl, now, r["key"]))
            t = dict(c.execute("SELECT * FROM tasks WHERE key=?", (r["key"],)).fetchone())
        t["payload"] = json.loads(t["payload"])
        return t

    def _recover(self, c, now: float) -> None:
        for r in c.execute("SELECT key,attempts,max_attempts FROM tasks WHERE status='leased' AND lease_until<?", (now,)).fetchall():
            dead = r["attempts"] >= r["max_attempts"]
            c.execute("UPDATE tasks SET status=?,token=NULL,error='worker disappeared' WHERE key=?", ("dead" if dead else "ready", r["key"]))
            c.execute("INSERT INTO log VALUES(?,?,?,?)", (now, r["key"], "dead" if dead else "recovered", ""))

    def beat(self, t: dict) -> bool:
        return self.con.execute("UPDATE tasks SET lease_until=? WHERE key=? AND token=? AND status='leased'", (time.time() + self.ttl, t["key"], t["token"])).rowcount == 1

    def finish(self, t: dict, result: dict | None = None, children: Sequence[SwarmTask] = ()) -> None:
        """Result, new tasks and scent are saved together or not at all."""
        now = time.time()
        with self.tx() as c:
            if not c.execute("UPDATE tasks SET status='done',result=?,error=NULL,token=NULL,seconds=?-started WHERE key=? AND token=? AND status='leased'",
                             (json.dumps(result or {}), now, t["key"], t["token"])).rowcount:
                raise LostLease(t["key"])
            self._add(c, list(children))
            # Reward what this result feeds, so nearly finished panels get finished first.
            c.execute(f"UPDATE tasks SET scent=MIN(5, MAX(0, scent-(?-scented)*{FADE})+1), scented=? WHERE status='ready' AND key IN(SELECT task FROM needs WHERE need=?)", (now, now, t["key"]))

    def fail(self, t: dict, error: str) -> str:
        with self.tx() as c:
            dead = t["attempts"] >= t["max_attempts"]
            wait = time.time() + min(30, .5 * 2 ** t["attempts"])
            n = c.execute("UPDATE tasks SET status=?,token=NULL,error=?,not_before=? WHERE key=? AND token=? AND status='leased'",
                          ("dead" if dead else "ready", error[-2000:], wait, t["key"], t["token"])).rowcount
            c.execute("INSERT INTO log VALUES(?,?,?,?)", (time.time(), t["key"], "dead" if dead else "retry", error[-300:]))
        return "lost" if not n else "dead" if dead else "retry"

    def redo(self, t: dict, keys: list[str], patch: dict) -> None:
        """A critic sends only the faulty panel back. The critic's own attempts limit how often."""
        with self.tx() as c:
            if not c.execute("UPDATE tasks SET status='ready',token=NULL WHERE key=? AND token=?", (t["key"], t["token"])).rowcount:
                raise LostLease(t["key"])
            for k in keys:
                r = c.execute("SELECT payload FROM tasks WHERE key=?", (k,)).fetchone()
                c.execute("UPDATE tasks SET status='ready',attempts=0,payload=?,result=NULL WHERE key=?", (json.dumps({**json.loads(r[0]), **patch}, sort_keys=True), k))
            c.execute("INSERT INTO log VALUES(?,?,?,?)", (time.time(), t["key"], "redo", ",".join(keys)))

    def log(self, key: str, event: str, note: str = "") -> None:
        self.con.execute("INSERT INTO log VALUES(?,?,?,?)", (time.time(), key, event, note))

    def give_back(self, t: dict | None = None) -> None:
        """Paused before starting, or the owner program is gone: the task is ready at once and no attempt is used up."""
        q, a = ("", ()) if t is None else (" AND key=? AND token=?", (t["key"], t["token"]))
        self.con.execute("UPDATE tasks SET status='ready',token=NULL,attempts=MAX(0,attempts-1) WHERE status='leased'" + q, a)

    def waiting(self, kind: str) -> bool:
        return bool(self.con.execute("""SELECT 1 FROM tasks t WHERE kind=? AND (status='leased' OR status='ready' AND not_before<=? AND NOT EXISTS(
            SELECT 1 FROM needs n LEFT JOIN tasks d ON d.key=n.need WHERE n.task=t.key AND COALESCE(d.status,'')<>'done')) LIMIT 1""", (kind, time.time())).fetchone())

    def revive(self) -> int:
        """`bear resume`: give dead tasks another chance."""
        return self.con.execute("UPDATE tasks SET status='ready',attempts=0,not_before=0 WHERE status='dead'").rowcount

    def result(self, key: str) -> dict | None:
        r = self.con.execute("SELECT result FROM tasks WHERE key=? AND status='done'", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def counts(self, segment: int | None = None) -> dict:
        q, a = ("", ()) if segment is None else (" WHERE segment=?", (segment,))
        return dict(self.con.execute(f"SELECT status,COUNT(*) FROM tasks{q} GROUP BY status", a).fetchall())

    def stuck(self) -> bool:
        """True when work remains but everything left waits on something dead."""
        with self.tx() as c:
            self._recover(c, time.time())
        q = self.counts()
        if q.get("leased") or not q.get("ready"):
            return False
        return not self.con.execute("""SELECT 1 FROM tasks t WHERE status='ready' AND NOT EXISTS(
            SELECT 1 FROM needs n LEFT JOIN tasks d ON d.key=n.need WHERE n.task=t.key AND COALESCE(d.status,'')<>'done') LIMIT 1""").fetchone()

    def dead(self) -> list[dict]:
        return [dict(r) for r in self.con.execute("SELECT key,attempts,error FROM tasks WHERE status='dead'")]
