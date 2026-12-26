"""Long memory: facts that are true from one clip to another, plus search over everything that happened."""
from __future__ import annotations
import hashlib, re, sqlite3
import numpy as np, sqlite_vec, yaml
from .blackboard import Blackboard
from .schemas import CharacterSheet, Fact, StoryStateHandoff

DIM = 384


def embed(text: str) -> bytes:
    """Hashed word pieces. Not a neural embedding: it catches spelling and word overlap, and costs no memory."""
    v = np.zeros(DIM, np.float32)
    for w in re.findall(r"\w+", text.lower()):
        for g in [w] + [f"#{w}#"[i:i + 3] for i in range(len(w))]:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "little")
            v[h % DIM] += 1 if h >> 63 else -1
    return (v / (np.linalg.norm(v) or 1)).astype(np.float32).tobytes()


class Lore:
    def __init__(self, board: Blackboard):
        self.b = board
        self._ext()
        self.con.executescript(f"""
        CREATE TABLE IF NOT EXISTS characters(id TEXT PRIMARY KEY, sheet TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, subject TEXT, predicate TEXT, object TEXT, since INT, until INT, UNIQUE(subject,predicate,object,since));
        CREATE TABLE IF NOT EXISTS threads(id INTEGER PRIMARY KEY, text TEXT UNIQUE, opened INT, closed INT);
        CREATE TABLE IF NOT EXISTS handoffs(segment INTEGER PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, segment INT, text TEXT, UNIQUE(segment,text));
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, content='memories', content_rowid='id');
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_vec USING vec0(id INTEGER PRIMARY KEY, e float[{DIM}] distance_metric=cosine);""")

    def _ext(self):
        c = self.b.con
        if not getattr(self.b._local, "vec", False):
            c.enable_load_extension(True)
            sqlite_vec.load(c)
            c.enable_load_extension(False)
            self.b._local.vec = True
        return c

    @property
    def con(self) -> sqlite3.Connection:
        return self._ext()

    def load_bible(self, path) -> None:
        d = yaml.safe_load(open(path, encoding="utf8"))
        for c in d["characters"]:
            s = CharacterSheet(**c)
            self.con.execute("INSERT OR IGNORE INTO characters VALUES(?,?)", (s.id, s.model_dump_json()))
        for f in d.get("facts", []):
            self.add_fact(Fact(**f))
        for t in d.get("threads", []):
            self.con.execute("INSERT OR IGNORE INTO threads(text,opened) VALUES(?,1)", (t,))

    def characters(self) -> dict[str, CharacterSheet]:
        return {r[0]: CharacterSheet.model_validate_json(r[1]) for r in self.con.execute("SELECT * FROM characters")}

    def add_fact(self, f: Fact, replaces: bool = False) -> None:
        """replaces=True closes the old value, e.g. an outfit change or a healed arm."""
        with self.b.tx() as c:
            if replaces:
                c.execute("UPDATE facts SET until=? WHERE subject=? AND predicate=? AND until IS NULL AND object<>?", (f.since - 1, f.subject, f.predicate, f.object))
            c.execute("INSERT OR IGNORE INTO facts(subject,predicate,object,since,until) VALUES(?,?,?,?,?)", (f.subject, f.predicate, f.object, f.since, f.until))

    def facts(self, segment: int, who: list[str] | None = None) -> list[Fact]:
        rows = self.con.execute("SELECT subject,predicate,object,since,until FROM facts WHERE since<=? AND (until IS NULL OR until>=?) ORDER BY since DESC,id", (segment, segment))
        return [Fact(**dict(r)) for r in rows if who is None or r["subject"] in who]

    def absent(self, segment: int) -> set[str]:
        return {f.subject for f in self.facts(segment) if f.predicate == "status" and f.object in ("dead", "missing")}

    def remember(self, segment: int, text: str) -> None:
        self._ext()
        with self.b.tx() as c:
            cur = c.execute("INSERT OR IGNORE INTO memories(segment,text) VALUES(?,?)", (segment, text))
            if cur.rowcount:
                c.execute("INSERT INTO memories_fts(rowid,text) VALUES(?,?)", (cur.lastrowid, text))
                c.execute("INSERT INTO memories_vec(id,e) VALUES(?,?)", (cur.lastrowid, embed(text)))

    def recall(self, query: str, k: int = 4) -> list[tuple[int, str]]:
        words = re.findall(r"\w+", query.lower())
        if not words:
            return []
        score: dict[int, float] = {}
        a = self.con.execute("SELECT rowid FROM memories_fts WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT 20", (" OR ".join(f'"{w}"' for w in words),))
        v = self.con.execute("SELECT id FROM memories_vec WHERE e MATCH ? AND k=20 ORDER BY distance", (embed(query),))
        for rows in (a.fetchall(), v.fetchall()):  # reciprocal rank fusion
            for i, r in enumerate(rows):
                score[r[0]] = score.get(r[0], 0) + 1 / (60 + i)
        top = sorted(score, key=score.get, reverse=True)[:k]
        return [tuple(self.con.execute("SELECT segment,text FROM memories WHERE id=?", (i,)).fetchone()) for i in top]

    def save_handoff(self, h: StoryStateHandoff) -> None:
        self.con.execute("INSERT OR REPLACE INTO handoffs VALUES(?,?)", (h.segment, h.model_dump_json()))

    def handoff(self, segment: int) -> StoryStateHandoff | None:
        r = self.con.execute("SELECT body FROM handoffs WHERE segment=?", (segment,)).fetchone()
        return StoryStateHandoff.model_validate_json(r[0]) if r else None

    def open_threads(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT text FROM threads WHERE closed IS NULL ORDER BY id")]

    def brief(self, segment: int, request: str) -> dict:
        """The small, fixed-size packet a writer reads, whatever the length of the series."""
        prev, gone = self.handoff(segment - 1), self.absent(segment)
        cast = {k: c for k, c in self.characters().items() if k not in gone}
        return {"segment": segment, "request": request[:600], "previous": prev.model_dump() if prev else None,
                "cast": [f"{c.id}: {c.name}, {c.role}, {', '.join(c.traits)}, wears {c.outfit}" for c in cast.values()][:8],
                "facts": [f"{f.subject} {f.predicate} {f.object}" for f in self.facts(segment, list(cast))][:12], "absent": sorted(gone),
                "memories": [f"clip {s}: {t}"[:240] for s, t in self.recall(request + " " + (prev.summary if prev else ""))],
                "threads": self.open_threads()[:4]}
