"""Drawing engines behind one interface: a panel blueprint in, picture layers out."""
from __future__ import annotations
import atexit, base64, contextlib, copy, json, os, re, socket, subprocess, threading, time
from pathlib import Path
import cv2, httpx, numpy as np, yaml
from . import MODELS, ROOT, read_image, write_image
from .schemas import PanelBlueprint
from .vram_mutex import remember_child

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

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict | None = None, world: str = "") -> dict:
        q = p.model_dump(include={"framing", "angle", "location", "mood", "cast", "speaker", "seed"}) | {"w": round(w * OVERSCAN / 2) * 2, "h": round(h * OVERSCAN / 2) * 2, "out": str(out.resolve())}
        for c in q["cast"]:
            if s := (sheets or {}).get(c["id"]):
                c.update(model=s.model, tint=s.tint)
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

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict | None = None, world: str = "") -> dict:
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


class Painter:
    """sd-server as a child process. Stopping it hands every byte of graphics memory back."""

    def __init__(self):
        self.p, self.url, self.lock = None, "", threading.Lock()

    @staticmethod
    def files() -> list[Path]:
        m = yaml.safe_load((ROOT / "config/models.yaml").read_text())["painter"]
        exe = next(iter(sorted((MODELS / "painter").rglob("sd-server.exe" if os.name == "nt" else "sd-server"))), MODELS / "painter/sd-server")
        return [exe] + [MODELS / "painter" / Path(f["file"]).name for f in m["files"].values()]

    def start(self) -> str:
        if u := os.getenv("SD_URL"):
            return u.rstrip("/")
        with self.lock:
            if self.p and self.p.poll() is None:
                return self.url
            exe, unet, text, vae = self.files()
            if lost := [f.name for f in (exe, unet, text, vae) if not f.is_file()]:
                raise FileNotFoundError(f"painting model missing ({', '.join(lost)}): run `bear setup --paint`")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            cmd = [str(exe), "--listen-ip", "127.0.0.1", "--listen-port", str(port), "--diffusion-model", str(unet), "--llm", str(text), "--vae", str(vae), "--diffusion-fa", "--offload-to-cpu"]
            if cap := os.getenv("BEAR_VRAM"):
                cmd += ["--max-vram", cap]
            with open(MODELS / "painter/server.log", "w") as log:
                self.p = subprocess.Popen(cmd, stdout=log, stderr=log, env={**os.environ, "LD_LIBRARY_PATH": str(exe.parent)})
            remember_child(MODELS / "gpu.db", self.p.pid)
            self.url, end = f"http://127.0.0.1:{port}", time.time() + 180
            while time.time() < end and self.p.poll() is None:
                try:
                    if httpx.get(self.url + "/sdcpp/v1/capabilities", timeout=2, trust_env=False).status_code == 200:
                        return self.url
                except httpx.HTTPError:
                    pass
                time.sleep(.3)
        self.stop()
        raise RuntimeError("the painter did not start, see models/painter/server.log")

    def edit(self, prompt: str, images: list[np.ndarray], seed: int) -> np.ndarray:
        """Repaint images[0]; the others are references. Sizes must be multiples of 16."""
        h, w = images[0].shape[:2]
        refs = [base64.b64encode(cv2.imencode(".png", i)[1]).decode() for i in images]
        with httpx.Client(base_url=self.start(), timeout=60, trust_env=False) as c:
            r = c.post("/sdcpp/v1/img_gen", json={"prompt": prompt, "width": w, "height": h, "seed": seed, "ref_images": refs, "sample_params": {"sample_steps": 4, "guidance": {"txt_cfg": 1.0}}})
            r.raise_for_status()
            job, end = r.json()["id"], time.time() + 1800
            while (d := c.get(f"/sdcpp/v1/jobs/{job}").json())["status"] in ("queued", "generating"):
                if time.time() > end:
                    c.post(f"/sdcpp/v1/jobs/{job}/cancel")
                    raise TimeoutError("painting one picture took over 30 minutes")
                time.sleep(.25)
        if d["status"] != "completed":
            raise RuntimeError(f"painting failed: {d.get('error')}")
        im = cv2.imdecode(np.frombuffer(base64.b64decode(d["result"]["images"][0]["b64_json"]), np.uint8), cv2.IMREAD_COLOR)
        if im.shape[:2] != (h, w):
            raise RuntimeError("the painter returned a picture of the wrong size")
        return im

    def stop(self) -> None:
        with self.lock:
            if self.p and self.p.poll() is None:
                self.p.terminate()
                try:
                    self.p.wait(10)
                except subprocess.TimeoutExpired:
                    self.p.kill()
            self.p = None


PAINTER = Painter()
atexit.register(PAINTER.stop)


def style() -> dict:
    m = yaml.safe_load((ROOT / "config/style_presets.yaml").read_text(encoding="utf8"))
    return m[m["use"]]


def grade(im: np.ndarray, g: dict, seed: int) -> np.ndarray:
    """The same finish on every panel: crushed blacks, muted colour, dark corners and paper grain."""
    h, w = im.shape[:2]
    x = np.clip((im.astype(np.float32) / 255 - g["black"]) / (1 - g["black"]), 0, 1)
    x = np.clip((x - .45) * g["contrast"] + .45, 0, 1)
    y = x @ np.float32([.114, .587, .299])
    x = y[..., None] + (x - y[..., None]) * g["colour"]
    n = cv2.GaussianBlur(np.random.default_rng(seed).standard_normal((h, w)).astype(np.float32), (0, 0), max(.6, w / 1800))
    x += (n / n.std() * g["grain"] * (.35 + 1.3 * np.sqrt(np.clip(y * (1 - y), 0, 1))))[..., None]
    r = np.hypot(np.linspace(-1, 1, w)[None], np.linspace(-1, 1, h)[:, None]).astype(np.float32)
    x *= (1 - g["edge"] * np.clip(r - .55, 0, 1) ** 1.5)[..., None]
    return (np.clip(x, 0, 1) * 255).round().astype(np.uint8)


def elsewhere(world: str) -> bool:
    return bool(world) and not re.search(r"\b(modern|present|today|contemporary|city|20[0-4]\d)", world.lower())


def over_image(im: np.ndarray, layer: str) -> np.ndarray:
    x = read_image(layer).astype(np.float32)
    a = x[..., 3:] / 255
    return (im * (1 - a) + x[..., :3] * a).round().astype(np.uint8)


def flatten(layers: dict, *names: str) -> np.ndarray:
    im = read_image(layers["bg"])[..., :3]
    for n in names:
        if n in layers:
            im = over_image(im, layers[n])
    return im


def lines_up(im: np.ndarray, a: np.ndarray) -> bool:
    """Did the painter keep the figure where the 3D scene put it? Its outline must meet more ink there than beside it."""
    k = 480 / max(a.shape)
    a = cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    grey = cv2.cvtColor(cv2.resize(im, a.shape[::-1], interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    ink = cv2.dilate((cv2.Canny(cv2.GaussianBlur(grey, (0, 0), 1), 60, 150) > 0).astype(np.float32), np.ones((3, 3)))
    line = cv2.morphologyEx((a > 128).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    ys, xs = np.nonzero(line[2:-2, 2:-2])
    if len(xs) < 20:
        return True

    def hit(dx: float, dy: float) -> float:
        x, y = xs + 2 + round(dx), ys + 2 + round(dy)
        ok = (x >= 0) & (x < a.shape[1]) & (y >= 0) & (y < a.shape[0])
        return float(ink[y[ok], x[ok]].mean()) if ok.any() else 0
    beside = np.mean([hit(r * np.cos(t), r * np.sin(t)) for r in (14, 24) for t in np.arange(8) * np.pi / 4])
    return hit(0, 0) > 1.05 * beside


PEOPLE = ["There are no people in it.", "There is exactly one person in it, no other head or face.", "There are exactly two people in it, no other head or face."]


class Painted:
    """Toon3D decides who, where and which camera; a small local image model only repaints that picture.
    The figure's outline is already known, so the painted panel still splits into layers that can move."""
    name, gpu = "painted", True
    SIDE = 1024

    def __init__(self, gpu: bool = True):
        self.toon = Toon3D(gpu)

    def words(self, p: PanelBlueprint, sheets: dict, world: str = "") -> str:
        st = style()
        who = " and ".join(", ".join(x for x in (getattr(sheets.get(c.id), "look", ""), getattr(sheets.get(c.id), "outfit", ""), st["feel"].get(c.emotion, c.emotion)) if x) for c in p.cast)
        return (f"Repaint this image as a finished panel of a Korean action manhwa. {'It shows ' + who + '. ' if who else ''}{PEOPLE[len(p.cast)]} "
                "Do not zoom or crop: every person stays exactly the same size, in the same place and pose, seen from the same camera angle. Keep the hairstyle and hair colour; paint the clothes as described. "
                f"{'Replace the blurred background with a detailed ' + p.location + ' that belongs in ' + world + '. ' if elsewhere(world) else ''}"
                f"{st['face'] + ' ' if p.framing in ('close', 'medium') and p.cast else ''}{st['look']} Lighting: {st['light'].get(p.mood, p.mood)}. {st['avoid']}")

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict | None = None, world: str = "") -> dict:
        art = self.toon.draw(p, w, h, out, sheets)
        L = art["layers"]
        src = flatten(L, "env", "ch")
        if elsewhere(world):  # the 3D places are modern; keep only their light and let the painter build the real one
            soft = flatten(L, "env")
            soft = cv2.GaussianBlur(soft, (0, 0), max(soft.shape) / 60)
            src = over_image(soft, L["ch"]) if "ch" in L else soft
        H, W = src.shape[:2]
        k = self.SIDE / max(W, H)
        size = (round(W * k / 16) * 16, round(H * k / 16) * 16)
        a = read_image(L["ch"])[..., 3] if "ch" in L else None
        for again in range(2):
            im = PAINTER.edit(self.words(p, sheets or {}, world), [cv2.resize(src, size, interpolation=cv2.INTER_AREA)], p.seed + again)
            if fits := a is None or lines_up(im, a):
                break
        big = cv2.resize(im, (W, H), interpolation=cv2.INTER_LANCZOS4)
        new = {"bg": str(out / "paint_bg.png")}
        if "fx" in L:
            new["fx"] = L["fx"]
        back, g = big, style().get("grade")
        done = lambda x: grade(x, g, p.seed) if g else x  # after all painting, so every layer gets the same finish
        if "ch" in L and fits:  # otherwise the 3D outline is of no use
            cut = cv2.GaussianBlur(cv2.dilate(a, np.ones((3, 3), np.uint8)), (0, 0), 1)
            new["ch"] = str(out / "paint_ch.png")
            write_image(new["ch"], np.dstack([done(big), cut]))
            hole = (cv2.dilate(a, np.ones((5, 5), np.uint8)) > 8).astype(np.uint8)
            q = 384 / max(W, H)  # only a thin edge of this is ever seen, when the camera moves
            fill = cv2.inpaint(cv2.resize(big, None, fx=q, fy=q, interpolation=cv2.INTER_AREA), cv2.resize(hole, None, fx=q, fy=q, interpolation=cv2.INTER_NEAREST), 4, cv2.INPAINT_TELEA)
            m = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 1.5)[..., None]
            back = (big * (1 - m) + cv2.resize(fill, (W, H), interpolation=cv2.INTER_CUBIC) * m).round().astype(np.uint8)
            for n, say in (("ch_open", "the mouth is open, speaking"), ("ch_blink", "the eyes are closed")):
                if n in L and (n != "ch_open" or p.line):
                    new[n] = self._face(big, cut, L["ch"], L[n], say, p.seed, out / f"paint_{n}.png", done)
            new = {n: f for n, f in new.items() if f}
        write_image(new["bg"], done(back))
        if not fits and (MODELS / "depth/model_quantized.onnx").is_file():
            new = {"flat": new["bg"]}  # the animator finds the figure from depth instead
        return {**art, "layers": new, "backend": self.name, "whole": not fits, **({} if fits else {"faces": [], "impact": None})}

    @staticmethod
    def _face(big, cut, plain, other, say, seed, to, done) -> str | None:
        """Repaint just the face with the mouth open or the eyes shut, and keep only the part that changed in 3D."""
        d = cv2.absdiff(read_image(plain), read_image(other)).max(axis=2)
        ys, xs = np.where(d > 24)
        H, W = d.shape
        if len(xs) < 40 or np.ptp(xs) < W * .012:  # too small to see
            return None
        s = min(H, W, int(max(np.ptp(xs), np.ptp(ys)) * 4))
        x, y = (int(np.clip(c - s / 2, 0, n - s)) for c, n in ((xs.mean(), W), (ys.mean(), H)))
        crop = big[y:y + s, x:x + s]
        im = PAINTER.edit(f"Same picture, same person, same drawing style, but {say}. Change nothing else.", [cv2.resize(crop, (384, 384), interpolation=cv2.INTER_AREA)], seed)
        im = cv2.resize(im, (s, s), interpolation=cv2.INTER_LANCZOS4)
        r = max(3, s // 24)
        m = cv2.dilate((d[y:y + s, x:x + s] > 24).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        m = cv2.GaussianBlur(m.astype(np.float32), (0, 0), r / 2)[..., None]
        full = big.copy()
        full[y:y + s, x:x + s] = (crop * (1 - m) + im * m).round().astype(np.uint8)
        write_image(str(to), np.dstack([done(full), cut]))
        return str(to)

    def close(self):
        self.toon.close()
        PAINTER.stop()


def best(default: str, gpu: bool) -> str:
    """Painted art when there is a graphics card and its model is installed, otherwise the 3D look."""
    return "painted" if gpu and all(f.is_file() for f in Painter.files()) else default


def get(name: str, gpu: bool = False):
    return {"toon3d": lambda: Toon3D(gpu), "painted": lambda: Painted(gpu), "comfyui": lambda: ComfyUI(os.getenv("COMFY_URL", "http://127.0.0.1:8188"))}[name]()
