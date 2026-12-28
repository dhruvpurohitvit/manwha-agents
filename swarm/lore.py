"""Long memory: facts that are true from one clip to another, plus search over everything that happened."""
from __future__ import annotations
import hashlib, json, re, sqlite3
from pathlib import Path
import numpy as np, sqlite_vec, yaml
from .blackboard import Blackboard
from .schemas import CharacterSheet, Fact, StoryStateHandoff

DIM = 384
VOICES = {("he", "protagonist"): "deep_lead", ("he", "antagonist"): "gravelly_antagonist", ("he", "ally"): "energetic_sidekick", ("she", "protagonist"): "soft_female", ("she", "antagonist"): "older_woman", ("she", "ally"): "bright_female"}
SPARE = {"he": ["Doyun", "Rowan", "Taeho", "Silas"], "she": ["Mira", "Sora", "Elin", "Yuna"]}
SINGLE = {"status", "injury", "location"}  # one value at a time; the rest can add up
GONE = ("dead", "missing")
CARRY_ON = "Continue from the last moment."  # the request of a part that the author said nothing about


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", t.lower())} - {"the", "and", "his", "her", "that", "was", "with", "from", "their", "for"}


def whole(t: str, limit: int) -> str:
    """Text that hit its limit was cut anywhere, so go back to the last complete part."""
    t = t.strip()
    if len(t) >= limit - 1:
        t = re.split(r"[,.;](?!.*[,.;])", t)[0] if re.search(r"[,.;]", t[12:]) else t.rsplit(" ", 1)[0]
    return re.sub(r"( (and|or|with|a|an|the|of|to|in|for|on|by|from|at|as|her|his|their))+$", "", t.strip(" ,.;-"))


BUILDS = ["slim", "lean", "average", "athletic", "muscular", "stocky", "heavy", "tall and thin", "tall and broad", "short and slight", "short and round"]
HAIRS = ["jet-black", "dark brown", "chestnut brown", "copper red", "ash-blond", "golden blond", "silver-grey", "snow-white", "dark navy-blue", "wine-red"]
CUTS = ["short", "cropped", "messy short", "slicked-back", "chin-length", "shoulder-length", "long straight", "long wavy", "curly", "braided", "tied-back", "side-parted"]
COLOURS = ["black", "charcoal", "slate grey", "white", "cream", "beige", "mustard yellow", "burnt orange", "brick red", "wine red", "rose pink", "violet", "navy blue", "sky blue", "teal", "olive green", "forest green", "chocolate brown", "silver", "gold"]
BEINGS = r"\b(robot|android|drone|cyborg|cat|kitten|dog|puppy|wolf|fox|owl|crow|raven|bird|goose|duck|horse|rabbit|mouse|rat|bear|tiger|lion|monkey|snake|dragon|fish|frog|ghost|demon|vampire|mermaid|alien|monster|goblin|elf|fairy|golem|angel|devil)\b"


ONE_PIECE = r"\b(dress|gown|robes?|overalls|jumpsuit|coveralls|kimono|hanbok|sari|cassock|tunic dress)\b"  # nobody wears trousers over it


def plain(wear: str) -> str:
    """One piece of clothing without its article and without a second colour: the form asks for the colour apart."""
    return re.sub(rf"\b(an?|the|{'|'.join(x.split()[-1] for x in COLOURS)}|navy|short (?=trousers|pants|shorts))\b ?", "", whole(wear, 26)).strip() or wear


def describe(c: dict) -> dict:
    """What the painter reads in every panel. It starts with plain words from code; only what the user's words name is not human."""
    young, being = c["age"] < 18, re.search(BEINGS, c["job"], re.I)
    who = {"he": "boy" if young else "man", "she": "girl" if young else "woman"}[c["gender"]]
    human = f"{'an' if str(c['age'])[0] == '8' or c['age'] in (11, 18) else 'a'} {c['age']}-year-old {who}, {c['build']} build, {c['origin']}, {c['cut']} {c['hair']} hair"
    if being and being[1].lower() not in ("ghost", "demon", "vampire", "mermaid", "alien", "elf", "fairy", "monster", "goblin", "angel", "devil"):
        return dict(look=f"a {being[1].lower()} that is not human, {c['hair']}", body=f"{c['build']} build", face=whole(c["face"], 80), outfit=f"no clothes, only a {c['top_colour']} scarf")
    return dict(look=human + (f", {'an' if being[1][0].lower() in 'aeiou' else 'a'} {being[1].lower()}" if being else ""), body=f"{c['build']} build", face=whole(c["face"], 80),
                outfit=", ".join([f"{c[k + '_colour']} {plain(c[k])}" for k in ("top", "legs", "shoes") if k != "legs" or not re.search(ONE_PIECE, c["top"])] + [whole(c["badge"], 40)] * bool(c["badge"])))


def embed(text: str) -> bytes:
    """Hashed word pieces. Not a neural embedding: it catches spelling and word overlap, and costs no memory."""
    v = np.zeros(DIM, np.float32)
    for w in re.findall(r"\w+", text.lower()):
        for g in [w] + [f"#{w}#"[i:i + 3] for i in range(len(w))]:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "little")
            v[h % DIM] += 1 if h >> 63 else -1
    return (v / (np.linalg.norm(v) or 1)).astype(np.float32).tobytes()


class Lore:
    FOR_GOOD = " for good, nobody has it"

    def __init__(self, board: Blackboard):
        self.b = board
        self._ext()
        self.con.executescript(f"""
        CREATE TABLE IF NOT EXISTS characters(id TEXT PRIMARY KEY, sheet TEXT NOT NULL, since INT DEFAULT 1);
        CREATE TABLE IF NOT EXISTS about(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, subject TEXT, predicate TEXT, object TEXT, since INT, until INT, UNIQUE(subject,predicate,object,since));
        CREATE TABLE IF NOT EXISTS threads(id INTEGER PRIMARY KEY, text TEXT UNIQUE, opened INT, closed INT);
        CREATE TABLE IF NOT EXISTS handoffs(segment INTEGER PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, segment INT, text TEXT, UNIQUE(segment,text));
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, content='memories', content_rowid='id');
        CREATE VIRTUAL TABLE IF NOT EXISTS memories_vec USING vec0(id INTEGER PRIMARY KEY, e float[{DIM}] distance_metric=cosine);""")

        if "since" not in {r[1] for r in self.con.execute("PRAGMA table_info(characters)")}:  # a series made by an older version
            self.con.execute("ALTER TABLE characters ADD COLUMN since INT DEFAULT 1")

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
        with open(path, encoding="utf8") as f:
            self.save_bible(yaml.safe_load(f))

    def save_bible(self, d: dict) -> None:
        for k in ("title", "logline", "genre", "world", "today"):
            self.con.execute("INSERT OR IGNORE INTO about VALUES(?,?)", (k, str(d.get(k, ""))))
        for c in d["characters"]:
            s = CharacterSheet(**c)
            self.con.execute("INSERT OR IGNORE INTO characters(id,sheet) VALUES(?,?)", (s.id, s.model_dump_json()))
        for f in d.get("facts", []):
            self.add_fact(Fact(**f))
        for t in d.get("threads", []):
            self.con.execute("INSERT OR IGNORE INTO threads(text,opened) VALUES(?,1)", (t,))

    def about(self) -> dict:
        return {"title": "Untitled", "logline": "", "genre": "drama", "world": "", "today": "yes"} | dict(self.con.execute("SELECT k,v FROM about WHERE v<>''").fetchall())

    def ensure_bible(self, writer, premise: str) -> None:
        """A series that has no cast yet gets one, from everything the user wrote."""
        if self.characters():
            return
        if writer.kind == "template":
            raise RuntimeError("Bear needs its story model to invent this story: run `bear setup`")
        from .storyboard import invent
        notes = self.about().get("notes", "")
        premise = notes if premise in notes else f"{notes}\n{premise}".strip()
        raw, cast = invent(writer, premise), []
        for c in raw["cast"]:
            cast.append(self.sheet(c, cast))
        if raw["genre"] in ("fantasy", "sci-fi") or re.search(r"\b1\d{3}s?\b", raw["world"] + premise):
            raw["today"] = "no"
        self.save_bible({**raw, "title": whole(raw["title"], 30), "world": whole(raw["world"], 90), "characters": [c.model_dump() for c in cast], "threads": raw["questions"]})

    def join(self, writer, segment: int, request: str) -> list[str]:
        """Somebody the user names for the first time in a later clip gets a face, a voice and a place in the story."""
        cast = list(self.characters().values())
        known = {w for c in cast for w in re.findall(r"\w+", c.name.lower())} | words(" ".join(v for k, v in self.about().items() if k != "notes"))
        if writer.kind == "template" or request.strip() == CARRY_ON or len(cast) >= 8 or not {w.lower() for w in re.findall(r"\b[^\W\d_a-z]\w+", request)} - known:
            return []
        from .storyboard import newcomer, people
        new = [p for p in people(writer, request) if p["name"] and not set(re.findall(r"\w+", p["name"].lower())) & known][:8 - len(cast)]
        for p in new:
            cast.append(self.sheet(newcomer(writer, self.brief(segment, request), request, p), cast))
            self.con.execute("INSERT OR IGNORE INTO characters VALUES(?,?,?)", (cast[-1].id, cast[-1].model_dump_json(), segment))
        return [p["name"] for p in new]

    @staticmethod
    def sheet(c: dict, cast: list[CharacterSheet]) -> CharacterSheet:
        """The model's form becomes a character who shares no id, and if possible no voice, with the others."""
        ids, free = {x.id for x in cast}, lambda pool, used: next((x for x in pool if x not in used), pool[len(cast) % len(pool)])
        name = c["name"].strip(" ,.;")
        cid = re.sub(r"[^a-z]", "", re.sub(r"^(mr|mrs|ms|dr|miss|sir|lady|lord|captain|professor)\b\.? *", "", name.lower()).split(" ")[0])[:20]
        if cid in ids:  # a repeated name would confuse the story
            name = next(n for n in SPARE[c["gender"]] if n.lower() not in ids)
            cid = name.lower()
        elif len(cid) < 2:  # a name in another alphabet
            cid = "person_" + "abcdefgh"[len(cast)]
        first = ("older_man" if c["gender"] == "he" else "older_woman") if c["age"] >= 60 else VOICES[c["gender"], c["role"]]
        return CharacterSheet(id=cid, name=name, gender=c["gender"], role=c["role"], traits=[whole(c["job"], 60), c["trait"]], want=whole(c["wants"], 70), talks=whole(c["talks"], 80),
                              voice=free([first] + [v for (g, _), v in VOICES.items() if g == c["gender"] and v != first] + ["neutral_protagonist"] * (c["gender"] == "he"), {x.voice for x in cast}),
                              **describe(c))

    def learn(self, segment: int, news: dict) -> list[str]:
        """Code decides what becomes true. A death counts from the next clip, because this one shows it."""
        cast, gone, out = self.characters(), self.absent(segment + 1), []
        for f in news["facts"]:
            s, p, v = f["subject"], f["predicate"], f["value"].strip(" .")
            if s not in cast or s in gone or not v or (p == "status" and v == "alive"):
                continue
            if p == "has" and any(f.predicate == "lost" and self.FOR_GOOD in f.object and words(f.object.replace((self.FOR_GOOD), "")) <= words(v) for f in self.facts(segment + 1)):
                continue  # the author said it is gone
            if p == "injury" and v.lower() in ("none", "healed", "recovered"):
                self.con.execute("UPDATE facts SET until=? WHERE subject=? AND predicate='injury' AND until IS NULL", (segment, s))
            elif p == "lost":
                for r in self.con.execute("SELECT id,object FROM facts WHERE subject=? AND predicate='has' AND until IS NULL", (s,)).fetchall():
                    if words(r["object"]) & words(v.replace(self.FOR_GOOD, "")):
                        self.con.execute("UPDATE facts SET until=? WHERE id=?", (segment, r["id"]))
                self.add_fact(Fact(subject=s, predicate="lost", object=v, since=segment + 1))
            else:
                old = [x.object for x in self.facts(segment + 1, [s]) if x.predicate == p]
                if any(words(v) <= words(o) or len(words(v) & words(o)) >= 3 for o in old):
                    continue  # already known in other words
                self.add_fact(Fact(subject=s, predicate=p, object=v, since=segment + 1), replaces=p in SINGLE)
            out.append(f"{s} {p} {v}")
        for q in news["answered"]:
            self.con.execute("UPDATE threads SET closed=? WHERE text=? AND closed IS NULL", (segment, q))
        if (q := news["question"].strip()) and len(self.open_threads()) < 4 and not any(len(words(q) & words(o)) >= 3 for o in self.open_threads()):
            self.con.execute("INSERT OR IGNORE INTO threads(text,opened) VALUES(?,?)", (q, segment))
        return out

    def bring_back(self, segment: int, request: str) -> None:
        """The author may write that a dead or missing person returns."""
        for i in self.absent(segment):
            n = re.escape(self.characters()[i].name.split()[0])
            lost = any(f.subject == i and f.predicate == "status" and f.object == "missing" for f in self.facts(segment))
            seen = lost and re.search(rf"\b{n} (?!(is|was|are) (still |now )?(missing|gone|taken|lost|dead|away)\b)[a-z]+s \w", request)  # "Mina is the wolf", "Mina opens the door"
            if seen or re.search(rf"\b{self.characters()[i].name.split()[0]}\b\W+(?:\w+\W+){{0,2}}?(returns?|comes? back|is alive|survived|is found|wakes up)\b", request, re.I):
                self.con.execute("UPDATE facts SET until=? WHERE subject=? AND predicate='status' AND until IS NULL", (segment - 1, i))

    def characters(self) -> dict[str, CharacterSheet]:
        return {r[0]: CharacterSheet.model_validate_json(r[1]) for r in self.con.execute("SELECT id,sheet FROM characters")}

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
        return {f.subject for f in self.facts(segment) if f.predicate == "status" and f.object in GONE}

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
        topic = words(("" if request.strip() == CARRY_ON else request) + " " + (prev.summary + " " + prev.last_line if prev else ""))
        now = [f for f in self.facts(segment) if f.subject in cast]
        # Wounds always count. After that: what this clip is about, then what is newest.
        now.sort(key=lambda f: (f.predicate != "injury" and self.FOR_GOOD not in f.object, -len(words(f"{f.subject} {f.object}") & topic), -f.since))
        return {"segment": segment, "request": request, "series": self.about(), "previous": prev.model_dump() if prev else None,
                "cast": [f"{c.id}: {c.name}, {c.gender}, {c.role}. {', '.join(c.traits)}. Wants {c.want or 'peace'}. Talks: {c.talks or 'plainly'}." for c in cast.values()][:8],
                "facts": [f"{f.subject} {f.predicate} {f.object}" for f in now][:10], "absent": [f"{f.subject} is {f.object}" for f in self.facts(segment) if f.predicate == "status" and f.object in GONE],
                "memories": [f"clip {s}: {t}"[:200] for s, t in self.recall(prev.summary if prev and request.strip() == CARRY_ON else request) if s < segment - 1][:3],
                "threads": self.open_threads()[:4]}

    def checkpoint(self, segment: int, path) -> Path:
        """Everything a later part needs to go on from the end of this one, in one file that is written once and never changed."""
        path = Path(path)
        if path.exists():
            return path
        h, n = self.handoff(segment), segment + 1  # what a part teaches is true from the next one on
        threads = self.con.execute("SELECT text,opened,closed FROM threads WHERE opened<=? ORDER BY id", (segment,)).fetchall()
        done = lambda t: t["closed"] is not None and t["closed"] <= segment
        d = {"segment": segment, "series": self.about(), "handoff": h and h.model_dump(),
             "characters": [json.loads(r[0]) for r in self.con.execute("SELECT sheet FROM characters WHERE since<=? ORDER BY rowid", (segment,))],
             "facts": [f.model_dump() | {"until": None} for f in self.facts(n)], "open": [t["text"] for t in threads if not done(t)], "answered": [t["text"] for t in threads if done(t)]}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf8")
        tmp.replace(path)
        return path
