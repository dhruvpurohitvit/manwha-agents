"""Drawing engines behind one interface: a panel blueprint in, picture layers out."""
from __future__ import annotations
import atexit, contextlib, copy, json, os, subprocess, threading, time
from pathlib import Path
import httpx
from . import ROOT
from .schemas import PanelBlueprint

OVERSCAN = 1.18  # extra picture around the frame, so the camera can move


class Toon3D:
    """Poses 3D characters and inks them. No image model, and the face is the same by construction."""
    name, gpu, patience = "toon3d", False, 180

    def __init__(self, gpu: bool = False):
        self.lock, self.p, self.use_gpu = threading.Lock(), None, gpu

    def _start(self):
        self.p = subprocess.Popen(["node", str(ROOT / "renderer/server.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(ROOT / "renderer/service.log", "w"), text=True, encoding="utf8", env={**os.environ, "BEAR_GPU": "1" if self.use_gpu else "0"})
        atexit.register(self.close)
        if not self._answer().get("ready"):
            raise RuntimeError("the drawing service did not start, see renderer/service.log")

    def _answer(self) -> dict:
        """A frozen browser is stopped, and the retry starts a fresh one."""
        t = threading.Timer(self.patience, self.p.kill)
        t.start()
        try:
            return json.loads(self.p.stdout.readline() or '{"ok":false,"error":"the drawing service stopped or froze"}')
        finally:
            t.cancel()

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path) -> dict:
        q = p.model_dump(include={"framing", "angle", "location", "mood", "cast", "speaker", "seed"}) | {"w": round(w * OVERSCAN / 2) * 2, "h": round(h * OVERSCAN / 2) * 2, "out": str(out.resolve())}
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self._start()
            self.p.stdin.write(json.dumps(q) + "\n")
            self.p.stdin.flush()
            r = self._answer()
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
        with httpx.Client(base_url=self.url, timeout=60, trust_env=False) as c:
            r = c.post("/prompt", json={"prompt": g})
            if r.is_error:
                raise RuntimeError(f"ComfyUI refused the panel: {r.text[:400]}")
            pid, end = r.json()["prompt_id"], time.time() + 900
            while not (hist := c.get(f"/history/{pid}").json().get(pid)):
                if time.time() > end:
                    raise TimeoutError("ComfyUI took over 15 minutes")
                time.sleep(.5)
            img = next((i for o in hist.get("outputs", {}).values() for i in o.get("images", [])), None)
            if not img:
                raise RuntimeError(f"ComfyUI made no picture: {json.dumps(hist.get('status', {}))[:400]}")
            out.mkdir(parents=True, exist_ok=True)
            (out / "flat.png").write_bytes(c.get("/view", params=img).content)
        return {"layers": {"flat": str(out / "flat.png")}, "backend": self.name, "faces": [], "impact": None}

    def unload(self) -> None:
        """Called only when another stage needs the card, so the image model is not reloaded for every panel."""
        with contextlib.suppress(httpx.HTTPError):
            httpx.post(self.url + "/free", json={"unload_models": True, "free_memory": True}, timeout=30, trust_env=False)


def get(name: str, gpu: bool = False):
    return {"toon3d": lambda: Toon3D(gpu), "comfyui": lambda: ComfyUI(os.getenv("COMFY_URL", "http://127.0.0.1:8188"))}[name]()
