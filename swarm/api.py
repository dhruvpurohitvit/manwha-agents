"""The studio page and its small local API. Only this computer can reach it."""
from __future__ import annotations
import json, re, shutil, tempfile, threading
from collections import deque
from pathlib import Path
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from . import ROOT, book
from .hardware_profiler import probe
from .swarm_runner import ROLE, Swarm
from .voice_engine import Registry


class Order(BaseModel):
    story: str = Field(min_length=3, max_length=600)
    clips: int = Field(1, ge=1, le=60)
    panels: int = Field(12, ge=3, le=30)
    vertical: bool = False
    title: str = Field("", max_length=60)
    voice: str = Field("", pattern=r"^([a-z][a-z0-9_]{0,23})?$")
ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


def build(projects: Path = ROOT / "projects", voice_dir: Path | None = None) -> FastAPI:
    app, prof, lock = FastAPI(docs_url=None, redoc_url=None, openapi_url=None), probe(), threading.Lock()
    now: dict = {"name": None, "swarm": None, "thread": None, "log": deque(maxlen=60), "error": ""}
    binding = threading.Lock()
    voices, boards = Registry(voice_dir) if voice_dir else Registry(), {}

    def saved(name: str) -> dict:
        """What a series must keep between runs: its title, picture size and voice."""
        f = folder(name) / "series.json"
        return json.loads(f.read_text(encoding="utf8")) if f.is_file() else {}

    def folder(name: str) -> Path:
        if not ID.fullmatch(name):
            raise HTTPException(400, "project name: small letters, numbers, - and _")
        return projects / name

    @app.middleware("http")
    async def local_only(q: Request, go):
        # A website open in the same browser must not be able to drive Bear.
        if q.headers.get("host", "").split(":")[0] not in ("127.0.0.1", "localhost") or (q.method != "GET" and q.headers.get("x-bear") != "1"):
            return JSONResponse({"detail": "local use only"}, 403)
        a = await go(q)
        a.headers["X-Frame-Options"] = "DENY"
        return a

    def busy() -> bool:
        return bool(now["thread"] and now["thread"].is_alive())

    def launch(name: str, plan, want: dict | None = None):
        with lock:
            if busy():
                raise HTTPException(409, "Bear is already working. Pause it first.")
            d, old = folder(name), saved(name)
            # The size is fixed by the first clip, because clips of one series are joined without re-encoding.
            cfg = {"size": [prof.width, prof.height], "voice": "", **(want or {}), **{k: old[k] for k in ("title", "size") if k in old}}
            if want is None:
                cfg |= old
            now.update(name=name, error="")
            now["log"].clear()
            s = Swarm(d, prof, tuple(cfg["size"]), None, {"*": cfg["voice"]} if cfg["voice"] else None if not old else {}, say=lambda x: now["log"].append(x.strip()))
            (d / "series.json").write_text(json.dumps(cfg), encoding="utf8")
            plan(s)
            now["swarm"] = s

            def work():
                try:
                    s.run()
                    if s.manifests():
                        s.episode(cfg.get("title") or s.lore.about()["title"])  # without one, Bear names the story
                except Exception as e:
                    now["error"] = f"{type(e).__name__}: {e}"
            now["thread"] = threading.Thread(target=work, daemon=True)
            now["thread"].start()

    @app.get("/", response_class=HTMLResponse)
    def page():
        return (ROOT / "swarm/studio.html").read_text(encoding="utf8")

    @app.post("/api/{name}/make")
    def make(name: str, o: Order):
        def plan(s):
            last = s.b.con.execute("SELECT COALESCE(MAX(segment),0) FROM tasks").fetchone()[0]
            for i in range(o.clips):
                s.request(last + 1 + i, o.story, o.panels)
        want = {"size": [720, 1280] if o.vertical else [prof.width, prof.height], "voice": o.voice}
        launch(name, plan, want | ({"title": o.title} if o.title else {}))
        return {"ok": True}

    @app.post("/api/{name}/resume")
    def resume(name: str):
        if not (folder(name) / "board.db").is_file():
            raise HTTPException(404, "There is nothing to resume yet")
        launch(name, lambda s: s.b.revive())
        return {"ok": True}

    @app.post("/api/stop")
    def stop():
        if busy():
            now["swarm"].stop.set()
        return {"ok": True}

    @app.post("/api/voices")
    async def voice(id: str = Form(), speaker: str = Form(), consent: bool = Form(False), wav: UploadFile = File()):
        if not consent:
            raise HTTPException(400, "Bear needs the speaker's permission")
        data = await wav.read(12_000_000)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "in.wav"
            f.write_bytes(data)
            try:
                voices.enroll(id, str(f), speaker, "permission confirmed in the studio")
            except Exception as e:
                raise HTTPException(400, str(e))
        return {"ok": True}

    @app.delete("/api/voices/{vid}")
    def forget(vid: str):
        d = voices.root / vid
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", vid) or not (d / "voice.json").is_file():
            raise HTTPException(404, "No such voice")
        shutil.rmtree(d)
        return {"ok": True}

    @app.get("/api/status")
    def status(name: str = "my-series"):
        d, cfg = folder(name), saved(name)
        names = sorted(p.parent.name for p in projects.glob("*/board.db") if ID.fullmatch(p.parent.name))
        out = {"busy": busy(), "project": now["name"], "error": now["error"], "log": list(now["log"])[-12:], "tier": prof.tier.value, "gpu": prof.gpu_name,
               "series": [{"id": n, "title": saved(n).get("title") or n.replace("-", " ").title()} for n in names], "size": cfg.get("size"), "voice": cfg.get("voice", ""),
               "voices": sorted(p.parent.name for p in voices.root.glob("*/voice.json")), "roles": [{"role": r, "done": 0, "total": 0, "doing": []} for r in ROLE.values()],
               "clips": [], "cast": [], "facts": [], "threads": [], "failed": [], "left": 0, "episode": 0, "book": 0}
        if name not in names:
            return out
        from .blackboard import Blackboard
        from .lore import Lore
        b = now["swarm"].b if now["swarm"] and now["name"] == name else boards.setdefault(name, Blackboard(d / "board.db"))
        at = {k: i for i, k in enumerate(ROLE)}
        for r in b.con.execute("SELECT kind,status,COUNT(*) n FROM tasks GROUP BY kind,status"):
            x = out["roles"][at[r["kind"]]]
            x["total"] += r["n"]
            x["done"] += r["n"] * (r["status"] == "done")
            out["left"] += r["n"] * (r["status"] in ("ready", "leased"))
        if out["busy"] and now["name"] == name:
            for r in b.con.execute("SELECT kind,segment,key FROM tasks WHERE status='leased' ORDER BY started"):
                p = re.search(r"/p(\d+)/", r["key"])
                out["roles"][at[r["kind"]]]["doing"].append({"part": r["segment"], "panel": int(p[1]) + 1 if p else 0})
        lore = Lore(b)
        n = b.con.execute("SELECT COALESCE(MAX(segment),1) FROM tasks").fetchone()[0]
        cast = lore.characters()
        out["cast"] = [{"id": c.id, "name": c.name, "role": c.role, "traits": c.traits, "outfit": c.outfit} for c in cast.values()]
        out["facts"] = [{"who": cast[f.subject].name if f.subject in cast else f.subject.title(), "what": f"{f.predicate} {f.object}", "since": f.since} for f in lore.facts(n)][:40]
        out["threads"], out["failed"] = lore.open_threads(), [{"key": x["key"], "why": (x["error"] or "").strip().splitlines()[-1:]} for x in b.dead()]
        start = 0.0
        for p in sorted((d / "clips").glob("s*/manifest.json")):
            m, h = json.loads(p.read_text()), lore.handoff(int(p.parent.name[1:]))
            out["clips"].append({"id": p.parent.name, "summary": h.summary if h else "", "start": round(start, 2), "seconds": round(m["frames"] / m["fps"], 1)})
            start += m["frames"] / m["fps"]
        out["episode"] = int((d / "episode.mp4").stat().st_mtime) if (d / "episode.mp4").is_file() else 0
        out["book"] = int((d / "book/reader.html").stat().st_mtime) if (d / "book/reader.html").is_file() else 0
        return out

    @app.post("/api/{name}/book")
    def bind(name: str, bleed: bool = False):
        d = folder(name)
        if not binding.acquire(blocking=False):
            raise HTTPException(409, "A book is already being made")
        try:
            r = book.make(d, bleed)
        except ValueError as e:
            raise HTTPException(400, str(e))
        finally:
            binding.release()
        return {k: r[k] for k in ("pages", "dpi", "dpi_low")}

    @app.get("/book/{name}/{what:path}")
    def read(name: str, what: str):
        f = folder(name) / "book" / what
        if not re.fullmatch(r"reader\.html|book\.(pdf|epub)|pages/\d{3,5}\.jpg|video/s\d{4}\.mp4", what) or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "no-cache"})

    @app.get("/media/{name}/{what}")
    def media(name: str, what: str):
        m = re.fullmatch(r"(episode\.mp4)|(s\d{4})-(strip\.jpg|clip\.mp4)", what)
        if not m:
            raise HTTPException(404)
        f = folder(name) / (m[1] or f"clips/{m[2]}/{m[3]}")
        if not f.is_file():
            raise HTTPException(404)
        return FileResponse(f)
    return app
