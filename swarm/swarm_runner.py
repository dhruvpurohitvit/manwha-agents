"""Starts as many workers as the machine can feed and lets them pull work from the board."""
from __future__ import annotations
import contextlib, dataclasses, json, shutil, threading, time, traceback
from pathlib import Path
import soundfile as sf
from PIL import Image
from . import HOME, MODELS, read_image, visual
from .blackboard import Blackboard, LostLease
from .chapter_stitcher import build_segment, stitch
from .critic import inspect
from .hardware_profiler import Profile
from .lettering import strip
from .lore import Lore
from .parallax_animator import animate
from .schemas import PanelBlueprint, SegmentManifest, SwarmTask
from .storyboard import NOTES, PIECE, Writer, extract, read_plan, spread, write_segment
from .voice_engine import Chatterbox, Registry, save, speak
from .vram_mutex import Paused, VramMutex, release_memory, stop_leftovers

# How much to make in one go: parts, and panels in each part. The film speed of a part is about 2.5 seconds a panel.
MODES = {"page": (1, 5), "clip": (1, 22), "chapter": (6, 22), "arc": (33, 22)}
CARRY_ON = "Continue from the last moment."
ROLE = {"lore": "Scout", "board": "Showrunner", "art": "Painter", "voice": "Voice", "move": "Animator", "check": "Critic", "join": "Publisher"}


class GpuStage:
    """The program holds the computer-wide GPU lease while it runs. Inside, a model stays loaded
    until a different stage needs the card, so 24 voice lines load the voice model once, not 24 times."""

    def __init__(self, slots: int, multiplex: bool, waiting):
        MODELS.mkdir(exist_ok=True)
        self.multiplex, self.waiting = multiplex, waiting
        self.now: str | None = None
        self.lease: contextlib.AbstractContextManager | None = None
        self.mutex, self.sem, self.lock = VramMutex(MODELS / "gpu.db", 1), threading.Semaphore(max(1, slots)), threading.Lock()
        self.unload = {"board": Writer.unload, "voice": Chatterbox.unload, "art": visual.PAINTER.stop}
        self.loads: list[str] = []

    @contextlib.contextmanager
    def use(self, kind: str, stop: threading.Event):
        while True:
            self.sem.acquire()
            # With one card, finish all waiting work of the loaded model before loading another.
            if not (self.multiplex and self.now not in (None, kind) and self.waiting(self.now)):
                break
            self.sem.release()
            if stop.wait(.05):
                raise Paused(kind)
        try:
            with self.lock:
                if self.lease is None:
                    lease = self.mutex.lease("bear", stop=stop)
                    lease.__enter__()  # kept only if it was really granted
                    self.lease = lease
                if self.now != kind:
                    if self.multiplex and self.now in self.unload:
                        self.unload[self.now]()
                        release_memory()
                    self.now = kind
                    self.loads.append(kind)
            yield
        finally:
            self.sem.release()

    def close(self):
        with self.lock:
            for f in self.unload.values():
                f()
            if self.lease:
                self.lease.__exit__(None, None, None)
            self.lease = self.now = None


class Swarm:
    def __init__(self, project: Path, profile: Profile, size: tuple[int, int] | None = None, clone: dict[str, str] | None = None, voices: Path | None = None, say=print):
        self.dir, self.say = Path(project), say
        self.dir.mkdir(parents=True, exist_ok=True)
        # A series keeps its size, speed, artist and voices, so later clips always join.
        f = self.dir / "project.json"
        old = json.loads(f.read_text(encoding="utf8")) if f.is_file() else {}
        if old and size and list(size) != old["size"]:
            say(f"  this series is {old['size'][0]}x{old['size'][1]}, so the new clips are too")
        self.w, self.h = old.get("size") or size or (profile.width, profile.height)
        if self.w % 2 or self.h % 2 or min(self.w, self.h) < 160:
            raise ValueError("the size must be even numbers of at least 160, for example 720x1280")
        self.p = profile = dataclasses.replace(profile, fps=old.get("fps", profile.fps))
        self.clone = old.get("clone", {}) if clone is None else clone
        self.units = old.get("units", [])
        self._save()
        self.b = Blackboard(self.dir / "board.db")
        self.lore = Lore(self.b)
        self.gpu = GpuStage(profile.gpu_slots, profile.multiplex, self.b.waiting)
        self.art, self.reg = visual.Artist(self.dir / "cast", 1024 if profile.gpu_slots else 768), Registry(voices or HOME / "voices")
        self.stop, self.lock = threading.Event(), VramMutex(self.dir / "board.db")

    def _save(self) -> None:
        f = self.dir / "project.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"size": [self.w, self.h], "fps": self.p.fps, "clone": self.clone, "units": self.units}), encoding="utf8")
        tmp.replace(f)

    # ---- planning ----
    def plan(self, mode: str, text: str = "", seed: int = 1, parts: int = 0) -> dict:
        """Add a page, a clip, a chapter or a long arc after whatever is there already. Any mode can follow any other."""
        n, panels = MODES[mode]
        first = self.b.con.execute("SELECT COALESCE(MAX(segment),0) FROM tasks").fetchone()[0] + 1
        notes, chapters = read_plan(text)
        if first == 1 and not text.strip():
            raise ValueError("a new series needs an idea to start from, short or long")
        if len(notes) > NOTES:
            raise ValueError(f"the general part of the idea has {len(notes)} letters and {NOTES} fit: move events into chapters, such as Chapter 1: ...")
        n = parts or (max(1, n // len(chapters)) if mode == "arc" and chapters else n)  # an arc is shared out; every other size is made once for each chapter
        if first > 1 and chapters and notes:
            chapters[0], notes = f"{notes} {chapters[0]}", ""
        # The author's words steer their own part. A part without any follows from the story itself.
        todo = [spread(c, n) for c in chapters] or [[notes or CARRY_ON] + [CARRY_ON] * (n - 1)]
        for i, c in enumerate(todo):
            if chapters and (long := max(map(len, c))) > PIECE:
                raise ValueError(f"chapter {i + 1} has {long} letters for one part and {PIECE} fit: choose a bigger size, or split the chapter")
        if first == 1 and notes:
            self.lore.con.execute("INSERT OR REPLACE INTO about VALUES('notes',?)", (notes,))
        for i, c in enumerate(todo):
            for j, x in enumerate(c):
                self.request(first + i * n + j, x, panels, seed)
            self.units.append({"mode": mode, "first": first + i * n, "last": first + i * n + n - 1})
        self._save()
        return {"mode": mode, "first": first, "last": first + len(todo) * n - 1}

    def request(self, segment: int, text: str, panels: int, seed: int = 1) -> None:
        s, panels = f"s{segment:04d}", max(2, panels)
        before = [f"s{segment - 1:04d}/board"] if self.b.con.execute("SELECT 1 FROM tasks WHERE key=?", (f"s{segment - 1:04d}/board",)).fetchone() else []
        self.b.add(SwarmTask(key=f"{s}/lore", kind="lore", segment=segment, payload={"text": text}, needs=before, priority=10),
                   SwarmTask(key=f"{s}/board", kind="board", segment=segment, payload={"panels": panels, "seed": seed}, needs=[f"{s}/lore"], priority=10, gpu=True))

    # ---- the agents ----
    def do_lore(self, t):
        w = Writer(self.p.llm, self.p.ctx, self.p.gpu_slots > 0)
        with self.gpu.use("board", self.stop) if self.p.gpu_slots else contextlib.nullcontext():
            if not self.lore.characters():  # first clip of a new series
                self.lore.ensure_bible(w, t["payload"]["text"])
            elif w.kind != "template":  # somebody new may walk in later
                self.lore.join(w, t["segment"], t["payload"]["text"])
        self.lore.bring_back(t["segment"], t["payload"]["text"])
        return self.lore.brief(t["segment"], t["payload"]["text"]), []

    def do_board(self, t):
        s = t["key"].split("/")[0]
        w = Writer(self.p.llm, self.p.ctx, self.p.gpu_slots > 0)
        panels, hand, stats = write_segment(w, self.b.result(f"{s}/lore"), t["payload"]["panels"], t["payload"]["seed"] * 100 + t["segment"], note=lambda step: self.b.log(t["key"], "now", step))
        text = self.b.result(f"{s}/lore")["request"]
        self.lore.save_handoff(hand)
        self.lore.remember(t["segment"], f"Decided by the author: {text}")
        self.lore.remember(t["segment"], hand.summary)
        for p in panels:
            if p.line:
                self.lore.remember(t["segment"], f"{p.speaker}: {p.line}")
        learned = self.lore.learn(t["segment"], extract(w, self.lore, t["segment"], panels, hand, stats["beats"], text))
        kids, checks = [], []
        for p in panels:
            k, d = f"{s}/p{p.index:03d}", p.model_dump()
            kids += [SwarmTask(key=f"{k}/art", kind="art", segment=t["segment"], payload={"panel": d}, priority=5, gpu=True),
                     SwarmTask(key=f"{k}/voice", kind="voice", segment=t["segment"], payload={"panel": d}, priority=5),
                     SwarmTask(key=f"{k}/move", kind="move", segment=t["segment"], payload={"panel": d, "last": len(panels) - 1}, needs=[f"{k}/art", f"{k}/voice"], priority=6),
                     SwarmTask(key=f"{k}/check", kind="check", segment=t["segment"], payload={"panel": d}, needs=[f"{k}/move"], priority=7)]
            checks.append(f"{k}/check")
        kids.append(SwarmTask(key=f"{s}/join", kind="join", segment=t["segment"], payload={"panels": len(panels)}, needs=checks, priority=8))
        return {"panels": [p.model_dump() for p in panels], "summary": hand.summary, "learned": learned, "stats": stats}, kids

    def _dir(self, t) -> Path:
        d = self.dir / "work" / "/".join(t["key"].split("/")[:2])
        d.mkdir(parents=True, exist_ok=True)
        return d

    def do_art(self, t):
        p = PanelBlueprint(**t["payload"]["panel"])
        about = self.lore.about()
        p.seed += 7919 * t["payload"].get("redo", 0)
        # One name per attempt: a slow, replaced worker can never overwrite newer art.
        return self.art.draw(p, self.w, self.h, self._dir(t) / f"art-{t['token'][:8]}", sheets=self.lore.characters(), world=about["world"]), []

    def do_voice(self, t):
        p = PanelBlueprint(**t["payload"]["panel"])
        if not p.line:
            return {"path": None, "seconds": 0}, []
        sheet = self.lore.characters().get(p.speaker)
        v = self.reg.resolve(sheet.voice if sheet else "narrator", self.clone.get(p.speaker) or self.clone.get("*"))
        feel = next((c.emotion for c in p.cast if c.id == p.speaker), "calm")
        x, eng = speak(p.line, v, p.seed + t["payload"].get("redo", 0), feel)
        f = self._dir(t) / f"voice-{t['token'][:8]}.wav"
        save(f, x)
        return {"path": str(f), "seconds": len(x) / 24000, "engine": eng, "voice": v.id}, []

    def do_move(self, t):
        p, k = PanelBlueprint(**t["payload"]["panel"]), t["key"].rsplit("/", 1)[0]
        art, v = self.b.result(k + "/art"), self.b.result(k + "/voice")
        frames = round(max(p.seconds, v["seconds"] + .4 if v["path"] else 0) * self.p.fps)
        x = sf.read(v["path"], dtype="float32")[0] if v["path"] else None
        if x is not None:
            import numpy as np
            x = np.pad(x, (int(.12 * 24000), 0))
        fade = "in" if p.index == 0 else "out" if p.index == t["payload"]["last"] else ""
        return animate(p, art, self._dir(t) / f"move-{t['token'][:8]}.mp4", self.w, self.h, self.p.fps, frames, x, fade=fade), []

    def do_check(self, t):
        p, k = PanelBlueprint(**t["payload"]["panel"]), t["key"].rsplit("/", 1)[0]
        r = inspect(p, self.b.result(k + "/art"), self.b.result(k + "/move"), self.b.result(k + "/voice"), self.p.fps, self.lore.absent(t["segment"]))
        if not r["ok"] and t["attempts"] < t["max_attempts"]:
            keys = [f"{k}/{x}" for x in r["redo"] if x != "move"]
            self.b.redo(t, keys + [k + "/move"], {"redo": t["attempts"]})
            return None, []
        return r, []  # after the last try the problem is recorded, never hidden

    def do_join(self, t):
        s, n = t["key"].split("/")[0], t["payload"]["panels"]
        ks = [f"{s}/p{i:03d}" for i in range(n)]
        panels = [PanelBlueprint(**x) for x in self.b.result(f"{s}/board")["panels"]]
        mv = [self.b.result(k + "/move") for k in ks]
        m = build_segment(t["segment"], f"Part {t['segment']}", panels, [x["video"] for x in mv], [self.b.result(k + "/voice")["path"] for k in ks], [x["frames"] for x in mv], self.w, self.h, self.p.fps, self.dir / "clips" / s, [self.b.result(k + "/check") for k in ks])
        shots = [Image.fromarray(read_image(x["still"])[..., ::-1]) for x in mv]
        (self.dir / "clips" / s / "panels").mkdir(exist_ok=True)
        for i, x in enumerate(mv):  # the book is laid out from these
            shutil.copyfile(x["still"], self.dir / "clips" / s / "panels" / f"{i:03d}.jpg")
        strip(shots, panels, self.dir / "clips" / s / "strip.jpg")
        self.lore.checkpoint(t["segment"], self.dir / "clips" / s / "checkpoint.json")
        return {"manifest": str(self.dir / "clips" / s / "manifest.json"), "seconds": m.seconds}, []

    # ---- running ----
    def _run(self, t):
        stop = threading.Event()

        def beat():
            while not stop.wait(self.b.ttl / 4):
                self.b.beat(t)
        threading.Thread(target=beat, daemon=True).start()
        try:
            fn = getattr(self, "do_" + t["kind"])
            if t["gpu"] and self.p.gpu_slots:
                with self.gpu.use(t["kind"], self.stop):
                    res, kids = fn(t)
            else:
                res, kids = fn(t)
            if res is not None:
                self.b.finish(t, res, kids)
                self.say(f"  {ROLE[t['kind']]:<15} {t['key']}")
                if t["kind"] == "join":
                    self._tidy(t["key"].split("/")[0])
        except LostLease:
            pass
        except Paused:
            self.b.give_back(t)
        except Exception as e:
            how = self.b.fail(t, traceback.format_exc())
            self.say(f"  ! {t['key']} {how}: {type(e).__name__}: {e}")
        finally:
            stop.set()

    def _tidy(self, s: str) -> None:
        """A joined clip needs no panel files any more: they are about ten times its size."""
        shutil.rmtree(self.dir / "work" / s, ignore_errors=True)

    def _worker(self, kinds):
        while not self.stop.is_set():
            try:
                t = self.b.lease(kinds)
                if t:
                    self._run(t)
                    continue
            except Exception as e:  # the board itself failed: keep the worker alive
                self.say(f"  ! {type(e).__name__}: {e}")
            self.stop.wait(.15)

    def run(self) -> bool:
        self.stop.clear()
        try:
            hold = self.lock.lease("series", timeout=1)
            hold.__enter__()
        except TimeoutError:
            raise RuntimeError("another Bear is already working on this series; your request was added to its list") from None
        try:
            return self._run_all()
        finally:
            hold.__exit__(None, None, None)

    def _run_all(self) -> bool:
        stop_leftovers(MODELS / "gpu.db")
        self.b.give_back()  # only one program runs a series, so old leases belong to a program that was closed
        for r in self.b.con.execute("SELECT key FROM tasks WHERE kind='join' AND status='done'").fetchall():
            self._tidy(r["key"].split("/")[0])
        pools = [(["art"], self.p.art_workers), (["voice"], 1), (["lore", "board"], 1), (["move", "check", "join"], self.p.cpu_workers)]
        ths = [threading.Thread(target=self._worker, args=(k,), daemon=True) for k, n in pools for _ in range(n)]
        for x in ths:
            x.start()
        try:
            while not self.stop.is_set():
                c = self.b.counts()
                if not c.get("ready") and not c.get("leased") or self.b.stuck():
                    break
                if shutil.disk_usage(self.dir).free < 400 * 2**20:
                    raise RuntimeError("the disk is almost full; free some space, then run `bear resume`")
                time.sleep(.3)
        finally:
            self.stop.set()
            for x in ths:
                x.join()
            self.gpu.close()
            self.art.close()
        return not self.b.dead()

    def manifests(self) -> list[SegmentManifest]:
        return [SegmentManifest.model_validate_json(f.read_text(encoding="utf8")) for f in sorted((self.dir / "clips").glob("s*/manifest.json"))]

    def episode(self, title: str) -> dict:
        return stitch(self.manifests(), self.dir / "episode.mp4", title, every=6, units=self.units)
