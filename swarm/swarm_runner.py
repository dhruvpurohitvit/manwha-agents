"""Starts as many workers as the machine can feed and lets them pull work from the board."""
from __future__ import annotations
import contextlib, threading, time, traceback
from pathlib import Path
import cv2
import soundfile as sf
from PIL import Image
from . import MODELS, ROOT, visual
from .blackboard import Blackboard, LostLease
from .chapter_stitcher import build_segment, stitch
from .critic import inspect
from .hardware_profiler import Profile
from .lettering import strip
from .lore import Lore
from .parallax_animator import animate
from .schemas import Fact, PanelBlueprint, SegmentManifest, StoryStateHandoff, SwarmTask
from .storyboard import Writer, extract, write_segment
from .voice_engine import Chatterbox, Registry, speak
from .vram_mutex import VramMutex, release_memory

ROLE = {"lore": "Lorekeeper", "board": "Showrunner", "art": "Visual forager", "voice": "Voice", "move": "Animator", "check": "Critic", "join": "Assembler"}


class GpuStage:
    """The program holds the computer-wide GPU lease while it runs. Inside, a model stays loaded
    until a different stage needs the card, so 24 voice lines load the voice model once, not 24 times."""

    def __init__(self, slots: int, multiplex: bool):
        MODELS.mkdir(exist_ok=True)
        self.slots, self.multiplex, self.now, self.lease = slots, multiplex, None, None
        self.mutex, self.sem, self.lock = VramMutex(MODELS / "gpu.db", 1), threading.Semaphore(max(1, slots)), threading.Lock()
        self.unload = {"board": Writer.unload, "voice": Chatterbox.unload}
        self.loads: list[str] = []

    @contextlib.contextmanager
    def use(self, kind: str):
        with self.sem:
            with self.lock:
                if self.lease is None:
                    self.lease = self.mutex.lease("bear")
                    self.lease.__enter__()
                if self.now != kind:
                    if self.multiplex and self.now in self.unload:
                        self.unload[self.now]()
                        release_memory()
                    self.now = kind
                    self.loads.append(kind)
            yield

    def close(self):
        with self.lock:
            for f in self.unload.values():
                f()
            if self.lease:
                self.lease.__exit__(None, None, None)
            self.lease = self.now = None


class Swarm:
    def __init__(self, project: Path, profile: Profile, size: tuple[int, int] | None = None, backend: str | None = None, clone: dict[str, str] | None = None, voices: Path | None = None, say=print):
        self.dir, self.p, self.clone, self.say = Path(project), profile, clone or {}, say
        self.dir.mkdir(parents=True, exist_ok=True)
        self.w, self.h = size or (profile.width, profile.height)
        self.b = Blackboard(self.dir / "board.db")
        self.lore = Lore(self.b)
        self.gpu = GpuStage(profile.gpu_slots, profile.multiplex)
        self.art, self.reg = visual.get(backend or profile.visual, profile.gpu_slots > 0), Registry(voices or ROOT / "voices")
        self.stop = threading.Event()

    # ---- planning ----
    def request(self, segment: int, text: str, panels: int, seed: int = 1) -> None:
        s = f"s{segment:04d}"
        before = [f"s{segment - 1:04d}/board"] if self.b.con.execute("SELECT 1 FROM tasks WHERE key=?", (f"s{segment - 1:04d}/board",)).fetchone() else []
        self.b.add(SwarmTask(key=f"{s}/lore", kind="lore", segment=segment, payload={"text": text}, needs=before, priority=10),
                   SwarmTask(key=f"{s}/board", kind="board", segment=segment, payload={"panels": panels, "seed": seed}, needs=[f"{s}/lore"], priority=10, gpu=True))

    # ---- the agents ----
    def do_lore(self, t):
        if not self.lore.characters():  # first clip of a new series
            w = Writer(self.p.llm, self.p.ctx, self.p.gpu_slots > 0)
            with self.gpu.use("board") if self.p.gpu_slots else contextlib.nullcontext():
                self.lore.ensure_bible(w, t["payload"]["text"])
        self.lore.bring_back(t["segment"], t["payload"]["text"])
        return self.lore.brief(t["segment"], t["payload"]["text"]), []

    def do_board(self, t):
        s = t["key"].split("/")[0]
        w = Writer(self.p.llm, self.p.ctx, self.p.gpu_slots > 0)
        panels, hand, stats = write_segment(w, self.b.result(f"{s}/lore"), t["payload"]["panels"], t["payload"]["seed"] * 100 + t["segment"], actions=self.art.gpu)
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
            kids += [SwarmTask(key=f"{k}/art", kind="art", segment=t["segment"], payload={"panel": d}, priority=5, gpu=self.art.gpu),
                     SwarmTask(key=f"{k}/voice", kind="voice", segment=t["segment"], payload={"panel": d}, priority=5, gpu=bool(self.clone)),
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
        p.seed += 7919 * t["payload"].get("redo", 0)
        # One name per attempt: a slow, replaced worker can never overwrite newer art.
        return self.art.draw(p, self.w, self.h, self._dir(t) / f"art-{t['token'][:8]}", sheets=self.lore.characters()), []

    def do_voice(self, t):
        p = PanelBlueprint(**t["payload"]["panel"])
        if not p.line:
            return {"path": None, "seconds": 0}, []
        sheet = self.lore.characters().get(p.speaker)
        v = self.reg.resolve(sheet.voice if sheet else "narrator", self.clone.get(p.speaker) or self.clone.get("*"))
        x, eng = speak(p.line, v, p.seed + t["payload"].get("redo", 0))
        f = self._dir(t) / f"voice-{t['token'][:8]}.wav"
        sf.write(f, x, 24000)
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
            words = " ".join(r["problems"])
            keys = [k + "/voice"] if "voice" in words else [k + "/art"] if any(w in words for w in ("character", "face", "black", "white")) else []
            self.b.redo(t, keys + [k + "/move"], {"redo": t["attempts"]})
            return None, []
        return r, []  # after the last try the problem is recorded, never hidden

    def do_join(self, t):
        s, n = t["key"].split("/")[0], t["payload"]["panels"]
        ks = [f"{s}/p{i:03d}" for i in range(n)]
        panels = [PanelBlueprint(**x) for x in self.b.result(f"{s}/board")["panels"]]
        mv = [self.b.result(k + "/move") for k in ks]
        m = build_segment(t["segment"], f"Part {t['segment']}", panels, [x["video"] for x in mv], [self.b.result(k + "/voice")["path"] for k in ks], [x["frames"] for x in mv], self.w, self.h, self.p.fps, self.dir / "clips" / s, [self.b.result(k + "/check") for k in ks])
        shots = []
        for x in mv:  # late frame: bubble and impact are fully in, any fade is not
            c = cv2.VideoCapture(x["video"])
            c.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(x["frames"] - 8, int(x["frames"] * .6))))
            shots.append(Image.fromarray(cv2.cvtColor(c.read()[1], cv2.COLOR_BGR2RGB)))
            c.release()
        strip(shots, [p.framing for p in panels], self.dir / "clips" / s / "strip.jpg")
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
                with self.gpu.use(t["kind"]):
                    res, kids = fn(t)
            else:
                res, kids = fn(t)
            if res is not None:
                self.b.finish(t, res, kids)
                self.say(f"  {ROLE[t['kind']]:<15} {t['key']}")
        except LostLease:
            pass
        except Exception as e:
            how = self.b.fail(t, traceback.format_exc())
            self.say(f"  ! {t['key']} {how}: {type(e).__name__}: {e}")
        finally:
            stop.set()

    def _worker(self, kinds):
        while not self.stop.is_set():
            t = self.b.lease(kinds)
            if t:
                self._run(t)
            else:
                self.stop.wait(.15)

    def run(self) -> bool:
        pools = [(["art"], self.p.art_workers), (["voice"], 1), (["lore", "board"], 1), (["move", "check", "join"], self.p.cpu_workers)]
        self.stop.clear()
        ths = [threading.Thread(target=self._worker, args=(k,), daemon=True) for k, n in pools for _ in range(n)]
        [x.start() for x in ths]
        try:
            while not self.stop.is_set():
                c = self.b.counts()
                if not c.get("ready") and not c.get("leased"):
                    break
                if self.b.stuck():
                    break
                time.sleep(.3)
        finally:
            self.stop.set()
            [x.join() for x in ths]
            self.gpu.close()
        return not self.b.dead()

    def manifests(self) -> list[SegmentManifest]:
        return [SegmentManifest.model_validate_json(f.read_text()) for f in sorted((self.dir / "clips").glob("s*/manifest.json"))]

    def episode(self, title: str) -> dict:
        return stitch(self.manifests(), self.dir / "episode.mp4", title)
