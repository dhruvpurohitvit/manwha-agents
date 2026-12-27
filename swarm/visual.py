"""The painter: every person, pose and place is drawn in 2D from the story's own words. No 3D, no body templates."""
from __future__ import annotations
import atexit, base64, os, socket, subprocess, threading, time
from pathlib import Path
import cv2, httpx, numpy as np, yaml
from . import MODELS, ROOT, read_image, write_image
from .schemas import CharacterSheet, PanelBlueprint
from .vram_mutex import remember_child

OVERSCAN = 1.12  # extra picture around the frame, so the camera can move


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

    def paint(self, prompt: str, w: int, h: int, seed: int, refs: list[np.ndarray] = ()) -> np.ndarray:
        """Draw from words, or from words and reference pictures. Sizes must be multiples of 16."""
        body = {"prompt": prompt, "width": w, "height": h, "seed": seed, "sample_params": {"sample_steps": 4, "guidance": {"txt_cfg": 1.0}}}
        if len(refs):
            body["ref_images"] = [base64.b64encode(cv2.imencode(".png", i)[1]).decode() for i in refs]
        with httpx.Client(base_url=self.start(), timeout=60, trust_env=False) as c:
            r = c.post("/sdcpp/v1/img_gen", json=body)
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


SHOT = {"wide": "Wide establishing shot: full bodies, small in the frame, a lot of detailed surroundings",
        "medium": "Medium shot from the waist up",
        "over_shoulder": "Over-the-shoulder shot: the dark blurred shoulder and back of the head of one person fills one side in front, the other person faces us behind it",
        "close": "Close-up of the head and shoulders",
        "extreme_close": "Extreme close-up: only the eyes and the bridge of the nose fill the whole frame",
        "action": "Dynamic action shot with extreme foreshortening, limbs and fists rushing at the camera, motion blur streaks and flying debris"}
ANGLE = {"eye": "", "low": "Seen from a low angle, looking up.", "high": "Seen from a high angle, looking down.", "dutch": "Strongly tilted camera, the horizon runs diagonally."}


class Artist:
    """One reference drawing per character, made once per series. Every panel is painted from it, so the person stays the same."""
    name = "painted"

    def __init__(self, folder: Path, side: int = 1024):
        self.cards, self.side, self.lock = Path(folder), side, threading.Lock()

    def card(self, c: CharacterSheet) -> np.ndarray:
        f = self.cards / f"{c.id}.png"
        with self.lock:
            if not f.is_file():
                st = style()
                self.cards.mkdir(parents=True, exist_ok=True)
                seed = int.from_bytes(c.id.encode()[:4].ljust(4, b"x"), "big") % 10 ** 6
                write_image(f, PAINTER.paint(f"Character design of one person for a Korean action manhwa: {who(c)}. One single figure, standing, seen from the front from head to knees, face clearly visible, plain light grey background. {st['face']} {st['look']} {st['avoid']}", 768, 1024, seed))
        return read_image(f)[..., :3]

    def words(self, p: PanelBlueprint, sheets: dict[str, CharacterSheet], world: str) -> str:
        st, cast = style(), [c for c in p.cast if c.id in sheets]
        n = ["Nobody is visible.", "There is exactly one person.", "There are exactly two people."][len(cast)]
        people = " ".join(f"{'The person' if len(cast) == 1 else ['The first person', 'The second person'][i]} is the one from {'the reference image' if len(cast) == 1 else 'image ' + str(i + 1)}: {who(sheets[c.id])}; expression: {st['feel'].get(c.emotion, c.emotion)}. Same face, hair and clothes as in the reference, in a new pose." for i, c in enumerate(cast))
        return (f"One full-frame panel of a Korean action manhwa. {SHOT[p.framing]}. {ANGLE[p.angle]} {n} {people} What happens: {p.action or 'a tense silence'}. "
                f"Place: {p.place}, in {world}. Lighting: {st['light'].get(p.mood, p.mood)}. {st['face'] + ' ' if cast and p.framing not in ('wide', 'action') else ''}{st['look']} {st['avoid']}")

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict, world: str = "", seed: int | None = None) -> dict:
        out.mkdir(parents=True, exist_ok=True)
        k = self.side / max(w, h)
        refs = [self.card(sheets[c.id]) for c in p.cast if c.id in sheets]
        im = PAINTER.paint(self.words(p, sheets, world), round(w * k / 16) * 16, round(h * k / 16) * 16, p.seed if seed is None else seed, refs)
        g = style().get("grade")
        write_image(out / "panel.png", grade(im, g, p.seed) if g else im)
        return {"backend": self.name, "picture": str(out / "panel.png")}

    def close(self) -> None:
        PAINTER.stop()


def who(c: CharacterSheet) -> str:
    return ", ".join(x for x in (c.look, c.body, c.face, c.outfit and "wearing " + c.outfit) if x)
