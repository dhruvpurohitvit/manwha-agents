"""The studio page and its small local API. Only this computer can reach it."""
from __future__ import annotations
import asyncio, functools, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
from typing import Any, Literal
import soundfile as sf, yaml
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from . import HOME, MODELS, ROOT, listen
from .blackboard import Blackboard
from .hardware_profiler import Profile, probe, read_gpu
from .lore import Lore
from .voice_engine import Registry, save, speak

PAGE = Path(__file__).parent / "studio.html"
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
VOICE = re.compile(r"[a-z][a-z0-9_]{0,23}")
# The names people see, and the kinds of task on the board that each one does.
WORKERS = {"Scout": ("lore",), "Showrunner": ("board",), "Script-Doctor": ("board",), "Director": ("board",), "Painter": ("art",), "Voice": ("voice",), "Publisher": ("move", "check", "join")}
# While it writes, the runner may log event 'now' with one of these notes. Without a note the three write together.
STAGE = {"plan": "Showrunner", "dialogue": "Script-Doctor", "shots": "Director"}
SAY = {"lore": "Remembering the story for part {}", "plan": "Planning part {}", "dialogue": "Writing the dialogue of part {}", "shots": "Choosing the shots of part {}",
       "art": "Painting panel {1} of part {0}", "voice": "Speaking panel {1} of part {0}", "move": "Filming panel {1} of part {0}", "check": "Checking panel {1} of part {0}", "join": "Joining part {}"}
STEP = {"lore": "story memory", "board": "writing", "art": "painting", "voice": "voice", "move": "motion", "check": "check", "join": "joining"}
SAMPLE = "The rain stopped an hour ago. So who is still knocking?"


class Order(BaseModel):
    story: str = Field("", max_length=30000)
    mode: Literal["page", "clip", "chapter", "arc"] = "clip"
    parts: int = Field(0, ge=0, le=60)
    vertical: bool = False
    title: str = Field("", max_length=60)


class Casting(BaseModel):
    who: str = Field(pattern=r"^(\*|[a-z][a-z0-9_]{0,23})$")
    voice: str = Field("", pattern=r"^([a-z][a-z0-9_]{0,23})?$")


def swarm(*a, **k):
    from .swarm_runner import Swarm  # loaded with the first run, so the page opens at once
    return Swarm(*a, **k)


def builtin_voices() -> list[str]:
    return [k for k in yaml.safe_load((ROOT / "config/voice_presets.yaml").read_text(encoding="utf8")) if k != "clone_pitch"]


@functools.lru_cache(512)
def _length(manifest: str, changed: int) -> tuple[float, int]:
    m = json.loads(Path(manifest).read_text(encoding="utf8"))
    return m["frames"] / m["fps"], len(m["panels"])


@functools.lru_cache(512)
def _shape(picture: str, changed: int) -> list[int]:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None  # Bear's own strips are very tall
    with Image.open(picture) as im:
        return list(im.size)


def _place(key: str) -> tuple[int, int]:
    m = re.match(r"s(\d+)(?:/p(\d+))?", key)
    return (int(m[1]), int(m[2] or -1) + 1) if m else (0, 0)


def workers(b: Blackboard, live: bool) -> list[dict]:
    count: dict[str, list[int]] = {}
    for r in b.con.execute("SELECT kind,SUM(status='done') done,COUNT(*) n FROM tasks GROUP BY kind"):
        count[r["kind"]] = [r["done"], r["n"]]
    doing: dict[str, list[str]] = {w: [] for w in WORKERS}
    for r in b.con.execute("SELECT key,kind,started FROM tasks WHERE status='leased' ORDER BY started").fetchall() if live else ():
        at, kind = _place(r["key"]), r["kind"]
        if kind == "board":
            now = b.con.execute("SELECT note FROM log WHERE key=? AND event='now' AND at>=? ORDER BY at DESC LIMIT 1", (r["key"], r["started"])).fetchone()
            for stage in [now[0]] if now and now[0] in STAGE else STAGE:
                doing[STAGE[stage]].append(SAY[stage].format(*at))
        else:
            doing[next((w for w, k in WORKERS.items() if kind in k), "Publisher")].append(SAY.get(kind, kind).format(*at))
    return [{"name": w, "done": sum(count.get(k, [0, 0])[0] for k in kinds), "total": sum(count.get(k, [0, 0])[1] for k in kinds),
             "doing": doing[w][0] + (f", and {len(doing[w]) - 1} more" if len(doing[w]) > 1 else "") if doing[w] else ""} for w, kinds in WORKERS.items()]


def pace(b: Blackboard, p: Profile) -> tuple[float, float | None]:
    """Measured seconds to paint one panel, and seconds left. No guess is made until three panels are painted."""
    todo: dict[str, int] = {}
    spent: dict[str, float] = {}
    for r in b.con.execute("SELECT kind,COUNT(*) n FROM tasks WHERE status IN('ready','leased') GROUP BY kind"):
        todo[r["kind"]] = r["n"]
    for r in b.con.execute("SELECT payload FROM tasks WHERE kind='board' AND status IN('ready','leased')"):  # parts that are not written yet
        for k in ("art", "voice", "move", "check"):
            todo[k] = todo.get(k, 0) + json.loads(r["payload"]).get("panels", 0)
    for k in {*todo, "art"}:
        last = [r[0] for r in b.con.execute("SELECT seconds FROM tasks WHERE kind=? AND status='done' AND seconds IS NOT NULL ORDER BY started DESC LIMIT 12", (k,))]
        if last and (k != "art" or len(last) >= 3):
            spent[k] = sum(last) / len(last)
    if any(k not in spent for k in todo if k != "join"):
        return spent.get("art", 0), None
    need = lambda *ks: sum(todo.get(k, 0) * spent.get(k, 0) for k in ks)
    art, write, cpu = need("art") / p.art_workers, need("lore", "board"), need("move", "check", "join") / p.cpu_workers
    return spent.get("art", 0), max(art + write if p.multiplex else max(art, write), need("voice"), cpu)


def panels(b: Blackboard) -> list[dict]:
    """The panels of every part that is not joined yet. A file's number changes when it is made again."""
    out: dict[tuple[int, int], dict] = {}
    name = {"art": "art", "voice": "voice", "move": "clip"}
    for r in b.con.execute("""SELECT key,kind,status,started,result,CASE kind WHEN 'art' THEN payload END payload FROM tasks WHERE kind IN('art','voice','move')
                              AND segment NOT IN(SELECT segment FROM tasks WHERE kind='join' AND status='done') ORDER BY segment,key"""):
        at = _place(r["key"])
        t = out.setdefault(at, {"part": at[0], "n": at[1], "art": 0, "page": 0, "voice": 0, "clip": 0, "now": "", "line": "", "what": ""})
        if r["payload"]:
            p = json.loads(r["payload"])["panel"]
            t["line"], t["what"] = p.get("line", ""), p.get("action", "")
        if r["status"] == "done":
            made = r["kind"] != "voice" or json.loads(r["result"]).get("path")
            t[name[r["kind"]]] = round((r["started"] or 1) * 1000) if made else 0
            t["page"] = t["clip"]
        elif r["status"] in ("leased", "dead"):
            t["now"] = "failed" if r["status"] == "dead" else t["now"] or r["kind"]
    if r := b.con.execute("SELECT segment,payload FROM tasks WHERE kind='board' AND status IN('ready','leased') ORDER BY segment LIMIT 1").fetchone():
        for n in range(json.loads(r["payload"]).get("panels", 0)):  # keep the places of the part that is being written
            out[r["segment"], n + 1] = {"part": r["segment"], "n": n + 1, "art": 0, "page": 0, "voice": 0, "clip": 0, "now": "", "line": "", "what": ""}
    return list(out.values())


def progress(b: Blackboard, first: int) -> float:
    """The finished share of the last order. Parts that are not written yet count with the panels they will get."""
    done, n = b.con.execute("SELECT SUM(status='done'),COUNT(*) FROM tasks WHERE segment>=?", (first,)).fetchone()
    for r in b.con.execute("SELECT payload FROM tasks WHERE kind='board' AND status<>'done' AND segment>=?", (first,)):
        n += 4 * json.loads(r["payload"]).get("panels", 0) + 1
    return round((done or 0) / (n or 1), 3)


def build(projects: Path = HOME / "projects", voice_dir: Path | None = None) -> FastAPI:
    app, prof, lock, binding = FastAPI(docs_url=None, redoc_url=None, openapi_url=None), probe(), threading.Lock(), threading.Lock()
    now: dict[str, Any] = {"name": None, "swarm": None, "thread": None, "error": "", "setup": None, "setup_error": ""}
    voices, presets = Registry(voice_dir) if voice_dir else Registry(), builtin_voices()
    boards: dict[str, Blackboard] = {}
    lores: dict[str, Lore] = {}

    def folder(name: str) -> Path:
        if not ID.fullmatch(name):
            raise HTTPException(400, "project name: small letters, numbers, - and _")
        return projects / name

    def saved(name: str) -> dict:
        """What a series keeps between runs: title, picture size, and who speaks with which voice."""
        d = folder(name)
        out: dict[str, Any] = {"cast": {}, "units": []}
        for f in ("project.json", "series.json"):  # the first belongs to the runner, the second to the studio
            if (d / f).is_file():
                x = json.loads((d / f).read_text(encoding="utf8"))
                x["cast"] = x.get("cast") or x.pop("clone", None) or ({"*": x["voice"]} if x.get("voice") else {})  # voice: written by an older version
                out |= x
        return out

    def keep(name: str, **new) -> None:
        d, old = folder(name), saved(name)
        tmp = d / "series.tmp"
        tmp.write_text(json.dumps({k: v for k, v in {**old, **new}.items() if k in ("title", "size", "cast")}), encoding="utf8")
        tmp.replace(d / "series.json")

    def board(name: str) -> Blackboard | None:
        f = folder(name) / "board.db"
        if not f.is_file():
            return None
        if name not in boards:
            boards[name] = Blackboard(f)
        return boards[name]

    @app.middleware("http")
    async def local_only(q: Request, go):
        """A website open in the same browser must not be able to drive Bear, or look at what it made."""
        host, h = q.headers.get("host", ""), q.headers
        if (host.split(":")[0] not in ("127.0.0.1", "localhost") or h.get("origin", f"http://{host}") != f"http://{host}"
                or (h.get("sec-fetch-site") in ("cross-site", "same-site") and q.url.path != "/") or (q.method != "GET" and h.get("x-bear") != "1")):
            return JSONResponse({"detail": "local use only"}, 403)
        a = await go(q)
        a.headers["X-Frame-Options"] = "DENY"
        return a

    def busy() -> bool:
        return bool(now["thread"] and now["thread"].is_alive())

    def launch(name: str, plan, size: list[int] | None = None, title: str = "") -> None:
        with lock:
            if busy():
                raise HTTPException(409, "Bear is already working. Pause it first.")
            d, old = folder(name), saved(name)
            # The first part fixes the size, because parts are joined without re-encoding.
            s = swarm(d, prof, tuple(old.get("size") or size or (prof.width, prof.height)), old["cast"], voices.root, say=lambda x: None)
            keep(name, size=[s.w, s.h], title=old.get("title") or title)
            plan(s)
            now.update(name=name, swarm=s, error="")

            def work():
                try:
                    s.run()
                    if s.manifests():
                        name_it = saved(name).get("title") or s.lore.about()["title"]  # without one, Bear names the story
                        keep(name, title=name_it)
                        with binding:
                            s.episode(name_it)
                except Exception as e:
                    now["error"] = f"{type(e).__name__}: {e}"
            now["thread"] = threading.Thread(target=work, daemon=True)
            now["thread"].start()

    # ---- making ----
    @app.post("/api/{name}/make")
    def make(name: str, o: Order):
        if len(o.story.strip()) < 3 and not board(name):
            raise HTTPException(400, "Write an idea to start a new story. Short or long, both work.")
        launch(name, lambda s: s.plan(o.mode, o.story.strip(), parts=o.parts), [720, 1280] if o.vertical else None, o.title.strip())
        return {"ok": True}

    @app.post("/api/{name}/resume")
    def resume(name: str):
        if not board(name):
            raise HTTPException(404, "There is nothing to resume yet")
        launch(name, lambda s: s.b.revive())
        return {"ok": True}

    @app.post("/api/stop")
    def stop():
        if busy():
            now["swarm"].stop.set()
        return {"ok": True}

    @app.post("/api/{name}/episode")
    def episode(name: str):
        if not any((folder(name) / "clips").glob("s*/manifest.json")):
            raise HTTPException(400, "No part is finished yet")
        if not binding.acquire(blocking=False):
            raise HTTPException(409, "Something is already being put together. Try again in a moment.")
        try:
            s = now["swarm"] if busy() and now["name"] == name else swarm(folder(name), prof, voices=voices.root, say=lambda x: None)
            return {"seconds": s.episode(saved(name).get("title") or s.lore.about()["title"])["seconds"]}
        except RuntimeError as e:
            raise HTTPException(500, str(e)) from e
        finally:
            binding.release()

    @app.post("/api/{name}/book")
    def bind(name: str, bleed: bool = False):
        from . import book
        d = folder(name)
        if not binding.acquire(blocking=False):
            raise HTTPException(409, "Something is already being put together. Try again in a moment.")
        try:
            r = book.make(d, bleed)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        finally:
            binding.release()
        return {k: r[k] for k in ("pages", "dpi", "dpi_low")}

    # ---- setup, for a computer that has only the program ----
    def missing() -> int:
        from .__main__ import downloads
        return sum(not to.is_file() for _, to in downloads(prof))

    def setup_state() -> dict:
        run = now["setup"]
        if run and run.poll() is not None:
            if run.returncode:
                lines = (MODELS / "setup.log").read_text(encoding="utf8", errors="replace").strip().splitlines()
                now["setup_error"] = lines[-1] if lines else "The download stopped"
            now["setup"] = run = None
        need = missing()
        have = sum(f.stat().st_size for f in MODELS.rglob("*") if f.is_file() and "listen" not in f.parts) if run else 0
        return {"missing": need, "running": bool(run), "got": min(99, round(have / 8.2e7)), "error": now["setup_error"], "ffmpeg": bool(shutil.which("ffmpeg"))}

    @app.post("/api/setup")
    def get_models():
        with lock:
            if not now["setup"] and missing():
                now["setup_error"] = ""
                MODELS.mkdir(parents=True, exist_ok=True)
                with open(MODELS / "setup.log", "w") as log:
                    now["setup"] = subprocess.Popen([sys.executable, "-m", "swarm", "setup", "--clone"], cwd=ROOT if (ROOT / "swarm").is_dir() else None, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env={**os.environ, "PYTHONUTF8": "1"})
        return {"ok": True}

    # ---- speaking instead of typing ----
    @app.post("/api/listen/get")
    def listen_get():
        listen.get_later(prof)
        return {"ok": True}

    @app.post("/api/listen/warm")
    def listen_warm():
        if listen.ready():
            listen.warm()
        return {"ok": True}

    @app.post("/api/listen")
    def hear(wav: UploadFile = File()):
        try:
            x, rate = sf.read(io.BytesIO(wav.file.read(4_000_000)), dtype="float32", always_2d=True)
        except sf.LibsndfileError as e:
            raise HTTPException(400, "This sound could not be read") from e
        if rate != listen.RATE:
            raise HTTPException(400, "The sound must have 16,000 samples a second")
        try:
            return {"text": listen.hear(x.mean(1))}
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        except ImportError as e:
            raise HTTPException(500, "The listening part of Bear is not installed. Run the installer again.") from e

    # ---- voices ----
    @app.post("/api/voices")
    def enroll(id: str = Form(), speaker: str = Form(), consent: bool = Form(False), wav: UploadFile = File()):
        if not consent:
            raise HTTPException(400, "Bear needs the speaker's permission")
        if id in presets:
            raise HTTPException(400, "A built-in voice already has this name")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "in.wav"
            f.write_bytes(wav.file.read(12_000_000))
            try:
                voices.enroll(id, str(f), speaker, "permission confirmed in the studio")
            except Exception as e:
                raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.delete("/api/voices/{vid}")
    def forget(vid: str):
        d = voices.root / vid
        if not VOICE.fullmatch(vid) or not (d / "voice.json").is_file():
            raise HTTPException(404, "No such voice")
        shutil.rmtree(d)
        return {"ok": True}

    @app.get("/voice/{vid}")
    def sample(vid: str):
        """A clone plays its own recording. A built-in voice says one line, made once and then kept."""
        if VOICE.fullmatch(vid) and (voices.root / vid / "voice.json").is_file():
            return FileResponse(voices.root / vid / "reference.wav", headers={"Cache-Control": "no-cache"})
        if vid not in presets:
            raise HTTPException(404, "No such voice")
        f = MODELS / f"samples/{vid}.wav"
        if not f.is_file():
            try:
                x, _ = speak(SAMPLE, voices.get(vid), 1)
            except FileNotFoundError as e:
                raise HTTPException(404, str(e)) from e
            f.parent.mkdir(parents=True, exist_ok=True)
            save(f, x)
        return FileResponse(f)

    @app.post("/api/{name}/cast")
    def cast(name: str, c: Casting):
        if not board(name):
            raise HTTPException(404, "This series has no cast yet")
        if c.voice and c.voice not in presets and not (voices.root / c.voice / "voice.json").is_file():
            raise HTTPException(404, "No such voice")
        with lock:
            who = {k: v for k, v in saved(name)["cast"].items() if k != c.who} | ({c.who: c.voice} if c.voice else {})
            keep(name, cast=who)
            if now["name"] == name and busy():
                now["swarm"].clone = who  # lines that are not spoken yet use it
        return {"ok": True}

    # ---- looking ----
    def snapshot(name: str) -> dict:
        d, cfg, b = folder(name), saved(name), board(name)
        live = busy() and now["name"] == name
        gpu = read_gpu() if prof.gpu_slots else ("none", 0.0, 0.0, "")
        out = {"busy": busy(), "project": now["name"], "error": now["error"] if now["name"] == name else "", "gpu": prof.gpu_name, "tier": prof.tier.value, "slow": not prof.gpu_slots,
               "vram": [round(gpu[1] - gpu[2], 1), round(gpu[1], 1)], "setup": setup_state(), "listen": listen.about(prof),
               "series": [{"id": n, "title": saved(n).get("title") or n.replace("-", " ").capitalize()} for n in sorted(p.parent.name for p in projects.glob("*/board.db")) if ID.fullmatch(n)],
               "size": cfg.get("size"), "voices": {"builtin": presets, "saved": sorted(p.parent.name for p in voices.root.glob("*/voice.json"))}, "casting": cfg["cast"],
               "workers": [{"name": w, "done": 0, "total": 0, "doing": ""} for w in WORKERS], "panels": [], "clips": [], "cast": [], "facts": [], "threads": [], "failed": [],
               "left": 0, "progress": 0, "panel_seconds": 0, "seconds_left": None, "last": 0, "episode": 0, "book": 0}
        if b is None:
            return out
        out["workers"], out["panels"] = workers(b, live), panels(b)
        n = b.counts()
        out["left"] = n.get("ready", 0) + n.get("leased", 0)
        out["progress"] = progress(b, cfg["units"][-1]["first"] if cfg["units"] else 1)
        out["last"] = b.con.execute("SELECT COALESCE(MAX(segment),0) FROM tasks").fetchone()[0]
        per, left = pace(b, prof)
        out["panel_seconds"], out["seconds_left"] = round(per, 1), round(left) if left is not None and live else None
        for x in b.dead():
            part, i = _place(x["key"])
            out["failed"].append({"what": f"Part {part}" + (f", panel {i}" if i else "") + ", " + STEP.get(x["key"].rsplit("/", 1)[-1], "a step"), "why": ((x["error"] or "").strip().splitlines() or [""])[-1][:300]})
        if name not in lores:
            lores[name] = Lore(b)
        lore = lores[name]
        cast = lore.characters()
        out["cast"] = [{"id": c.id, "name": c.name, "role": c.role, "traits": c.traits, "look": ", ".join(x for x in (c.look, c.outfit) if x), "voice": c.voice} for c in cast.values()]
        out["facts"] = [{"who": cast[f.subject].name if f.subject in cast else f.subject.title(), "what": f"{f.predicate} {f.object}", "since": f.since} for f in lore.facts(max(1, out["last"]))][:40]
        out["threads"] = lore.open_threads()
        start = 0.0
        for f in sorted((d / "clips").glob("s*/manifest.json")):
            seconds, count = _length(str(f), f.stat().st_mtime_ns)
            part = int(f.parent.name[1:])
            h, unit = lore.handoff(part), next((u["mode"] for u in cfg["units"] if u["first"] <= part <= u["last"]), "clip")
            strip = f.with_name("strip.jpg")
            out["clips"].append({"id": f.parent.name, "strip": _shape(str(strip), strip.stat().st_mtime_ns) if strip.is_file() else None, "part": part, "mode": unit, "summary": h.summary if h else "", "start": round(start, 2), "seconds": round(seconds, 1), "panels": count, "v": f.stat().st_mtime_ns // 10**6})
            start += seconds
        for k, made in (("episode", d / "episode.mp4"), ("book", d / "book/reader.html")):
            out[k] = int(made.stat().st_mtime) if made.is_file() else 0
        return out

    @app.get("/api/status")
    def status(name: str = "my-series"):
        return snapshot(name)

    @app.get("/api/events")
    async def events(q: Request, name: str = "my-series"):
        """The same picture of the board, sent again whenever something on it changed. So a page that reconnects misses nothing."""
        folder(name)

        async def feed():
            last, sent = "", 0.0
            yield "retry: 1000\n\n"
            while not await q.is_disconnected():
                s = json.dumps(await run_in_threadpool(snapshot, name), separators=(",", ":"))
                if s != last or time.monotonic() - sent > 10:
                    yield f"data: {s}\n\n" if s != last else ": still here\n\n"
                    last, sent = s, time.monotonic()
                await asyncio.sleep(.4)
        return StreamingResponse(feed(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @app.get("/", response_class=HTMLResponse)
    def page():
        return HTMLResponse(PAGE.read_text(encoding="utf8"), headers={"Cache-Control": "no-cache"})

    @app.get("/archivo.woff2")
    def font():
        return FileResponse(PAGE.parent / "fonts/Archivo.woff2", headers={"Cache-Control": "max-age=604800"})

    @app.get("/panel/{name}/{part}/{n}/{what}")
    def panel(name: str, part: int, n: int, what: Literal["art", "page", "voice", "clip"]):
        """One file of one panel, found through the board. After the part is joined, the finished panel stands in for both pictures."""
        d, b = folder(name).resolve(), board(name)
        kind, field = {"art": ("art", "picture"), "page": ("move", "still"), "voice": ("voice", "path"), "clip": ("move", "video")}[what]
        r = (b.result(f"s{part:04d}/p{n - 1:03d}/{kind}") if b else None) or {}
        f = Path(r[field]).resolve() if r.get(field) else d / "none"
        if not f.is_file() and what in ("art", "page"):
            f = d / f"clips/s{part:04d}/panels/{n - 1:03d}.jpg"
        if not f.is_relative_to(d) or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "max-age=3600"})

    @app.get("/book/{name}/{what:path}")
    def read(name: str, what: str):
        f = folder(name) / "book" / what
        if not re.fullmatch(r"reader\.html|book\.(pdf|epub)|pages/\d{3,5}\.jpg|video/s\d{4}\.mp4", what) or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "no-cache"})

    @app.get("/media/{name}/{what}")
    def media(name: str, what: str):
        m = re.fullmatch(r"(episode\.mp4)|(s\d{4})-(strip\.jpg|clip\.mp4)", what)
        f = folder(name) / (m[1] or f"clips/{m[2]}/{m[3]}") if m else None
        if not f or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f)
    return app
