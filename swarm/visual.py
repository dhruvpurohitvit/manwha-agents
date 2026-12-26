"""Drawing engines behind one interface: a panel blueprint in, picture layers out."""
from __future__ import annotations
import atexit, copy, hashlib, json, os, random, subprocess, threading, time
from pathlib import Path
import httpx
from . import ROOT
from .schemas import PanelBlueprint

OVERSCAN = 1.18  # extra picture around the frame, so the camera can move


class Toon3D:
    """Poses 3D characters and inks them. No image model, and the face is the same by construction."""
    name, gpu = "toon3d", False

    def __init__(self, gpu: bool = False):
        self.lock, self.p, self.use_gpu = threading.Lock(), None, gpu

    def _start(self):
        self.p = subprocess.Popen(["node", str(ROOT / "renderer/server.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(ROOT / "renderer/service.log", "w"), text=True, encoding="utf8", env={**os.environ, "BEAR_GPU": "1" if self.use_gpu else "0"})
        atexit.register(self.close)
        if not json.loads(self.p.stdout.readline() or "{}").get("ready"):
            raise RuntimeError("the drawing service did not start, see renderer/service.log")

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict | None = None) -> dict:
        q = p.model_dump(include={"framing", "angle", "location", "mood", "cast", "speaker", "seed"}) | {"w": round(w * OVERSCAN / 2) * 2, "h": round(h * OVERSCAN / 2) * 2, "out": str(out.resolve())}
        for c in q["cast"]:
            if s := (sheets or {}).get(c["id"]):
                c.update(model=s.model, tint=s.tint)
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self._start()
            self.p.stdin.write(json.dumps(q) + "\n")
            self.p.stdin.flush()
            r = json.loads(self.p.stdout.readline() or '{"ok":false,"error":"the drawing service stopped"}')
        if not r["ok"]:
            raise RuntimeError(r["error"])
        return {"layers": r["layers"], **r["meta"]}

    def close(self):
        if self.p and self.p.poll() is None:
            self.p.stdin.close()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()


LOOK = "original korean webtoon illustration, sharp ink linework, dramatic rim lighting, two-tone shadow, emissive glow, cinematic composition"
AVOID = "text, speech bubble, watermark, signature, extra fingers, bad hands, blurry, lowres"


class ComfyUI:
    """Optional. Sends workflows/comfy_panel_sdxl.json to a ComfyUI already running on this computer."""
    name, gpu = "comfyui", True

    def __init__(self, url: str = "http://127.0.0.1:8188"):
        self.url, self.flow = url, json.loads((ROOT / "workflows/comfy_panel_sdxl.json").read_text())

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict | None = None) -> dict:
        g = copy.deepcopy(self.flow)
        who = "; ".join(f"{(sheets or {})[c.id].name if sheets and c.id in sheets else c.id}, {(sheets or {})[c.id].outfit if sheets and c.id in sheets else ''}, {c.emotion}, {c.pose}" for c in p.cast)
        g["6"]["inputs"]["text"] = f"{LOOK}, {p.framing} shot, {p.angle} angle, {p.location}, {p.mood} light, {who}, {p.action}"
        g["7"]["inputs"]["text"] = AVOID
        k = (1024 * 1024 / (w * h)) ** .5
        g["5"]["inputs"].update(width=round(w * k / 64) * 64, height=round(h * k / 64) * 64)
        g["3"]["inputs"]["seed"] = p.seed
        with httpx.Client(base_url=self.url, timeout=60) as c:
            r = c.post("/prompt", json={"prompt": g})
            r.raise_for_status()
            pid, end = r.json()["prompt_id"], time.time() + 900
            while not (hist := c.get(f"/history/{pid}").json().get(pid)):
                if time.time() > end:
                    raise TimeoutError("ComfyUI took over 15 minutes")
                time.sleep(.5)
            img = next(i for o in hist["outputs"].values() for i in o.get("images", []))
            out.mkdir(parents=True, exist_ok=True)
            (out / "flat.png").write_bytes(c.get("/view", params=img).content)
            c.post("/free", json={"unload_models": True, "free_memory": True})
        return {"layers": {"flat": str(out / "flat.png")}, "backend": self.name, "faces": [], "impact": None}


def get(name: str, gpu: bool = False):
    return {"toon3d": lambda: Toon3D(gpu), "comfyui": lambda: ComfyUI(os.getenv("COMFY_URL", "http://127.0.0.1:8188"))}[name]()
