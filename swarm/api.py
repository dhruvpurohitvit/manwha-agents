"""The studio page and its small local API. Only this computer can reach it."""
from __future__ import annotations
import re, tempfile, threading
from collections import deque
from pathlib import Path
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from . import ROOT
from .hardware_profiler import probe
from .swarm_runner import ROLE, Swarm
from .voice_engine import Registry


class Order(BaseModel):
    story: str = Field(min_length=3, max_length=600)
    clips: int = Field(1, ge=1, le=60)
    panels: int = Field(12, ge=3, le=30)
    vertical: bool = False
    voice: str = Field("", pattern=r"^([a-z][a-z0-9_]{0,23})?$")


def build(projects: Path = ROOT / "projects") -> FastAPI:
    app, prof, lock = FastAPI(docs_url=None, redoc_url=None, openapi_url=None), probe(), threading.Lock()
    now: dict = {"name": None, "swarm": None, "thread": None, "log": deque(maxlen=60), "error": ""}

    def folder(name: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", name):
            raise HTTPException(400, "project name: small letters, numbers, - and _")
        return projects / name

    @app.middleware("http")
    async def local_only(q: Request, go):
        # A website open in the same browser must not be able to drive Bear.
        if q.headers.get("host", "").split(":")[0] not in ("127.0.0.1", "localhost") or (q.method != "GET" and q.headers.get("x-bear") != "1"):
            return JSONResponse({"detail": "local use only"}, 403)
        return await go(q)

    def busy() -> bool:
        return bool(now["thread"] and now["thread"].is_alive())

    def launch(name: str, size, clone, plan):
        with lock:
            if busy():
                raise HTTPException(409, "Bear is already working on something")
            now.update(name=name, error="")
            now["log"].clear()
            old = folder(name) / "size.txt"  # every clip of a series must share one size
            if old.is_file():
                size = tuple(map(int, old.read_text().split("x")))
            s = Swarm(folder(name), prof, size, None, clone, say=lambda x: now["log"].append(x.strip()))
            old.write_text(f"{s.w}x{s.h}")
            s.lore.load_bible(ROOT / "config/series_bible.yaml")
            plan(s)
            now["swarm"] = s

            def work():
                try:
                    s.run()
                    if s.manifests():
                        s.episode("Last Bell")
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
        launch(name, (720, 1280) if o.vertical else (prof.width, prof.height), {"*": o.voice} if o.voice else {}, plan)
        return {"ok": True}

    @app.post("/api/{name}/resume")
    def resume(name: str):
        launch(name, None, None, lambda s: s.b.revive())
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
                Registry().enroll(id, str(f), speaker, "permission confirmed in the studio")
            except Exception as e:
                raise HTTPException(400, str(e))
        return {"ok": True}

    @app.get("/api/status")
    def status(name: str = "my-series"):
        d, out = folder(name), {"busy": busy(), "project": now["name"], "error": now["error"], "log": list(now["log"])[-12:], "tier": prof.tier.value, "gpu": prof.gpu_name,
            "voices": sorted(p.name for p in (ROOT / "voices").glob("*") if (p / "voice.json").is_file()), "roles": {}, "clips": [], "facts": [], "threads": [], "failed": []}
        if not (d / "board.db").is_file():
            return out
        s = now["swarm"] if now["name"] == name else None
        from .blackboard import Blackboard
        from .lore import Lore
        b = s.b if s else Blackboard(d / "board.db")
        for r in b.con.execute("SELECT kind,status,COUNT(*) n FROM tasks GROUP BY kind,status"):
            out["roles"].setdefault(ROLE[r["kind"]], {})[r["status"]] = r["n"]
        lore = s.lore if s else Lore(b)
        n = b.con.execute("SELECT COALESCE(MAX(segment),1) FROM tasks").fetchone()[0]
        out["facts"] = [f"{f.subject.title()} {f.predicate} {f.object}" for f in lore.facts(n)][:20]
        out["threads"], out["failed"] = lore.open_threads(), [x["key"] for x in b.dead()]
        for p in sorted((d / "clips").glob("s*/manifest.json")):
            h = lore.handoff(int(p.parent.name[1:]))
            out["clips"].append({"id": p.parent.name, "summary": h.summary if h else ""})
        out["episode"] = int((d / "episode.mp4").stat().st_mtime) if (d / "episode.mp4").is_file() else 0
        return out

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
