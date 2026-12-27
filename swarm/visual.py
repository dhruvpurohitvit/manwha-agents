"""The painter: every person, pose and place is drawn in 2D from the story's own words. No 3D, no body templates."""
from __future__ import annotations
from collections.abc import Sequence
import atexit, base64, os, re, socket, subprocess, threading, time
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
                raise FileNotFoundError(f"painting model missing ({', '.join(lost)}): run `bear setup`")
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

    def paint(self, prompt: str, w: int, h: int, seed: int, refs: Sequence[np.ndarray] = ()) -> np.ndarray:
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
        "over_shoulder": "Over-the-shoulder shot. In front, cut off by the edge of the frame, only the dark blurred shoulder and back of the head of {behind}. Behind that, one person faces us from the waist up",
        "close": "Close-up of the head and shoulders",
        "extreme_close": "Extreme close-up: only the eyes and the bridge of the nose fill the whole frame",
        "action": "Dynamic action shot with extreme foreshortening, limbs and fists rushing at the camera, motion blur streaks and flying debris"}
ANGLE = {"eye": "", "low": "Seen from a low angle, looking up.", "high": "Seen from a high angle, looking down.", "dutch": "Strongly tilted camera, the horizon runs diagonally."}


SAME = .78  # measured on seven 2D panels of four people: the same person 0.85 to 0.95, different people 0.73 at most. Faces under 60 pixels are not judged.


class Eyes:
    """Two small models on the processor: one finds drawn faces, one tells how alike two drawn people are."""

    def __init__(self):
        self.s, self.lock = {}, threading.Lock()

    def run(self, name: str, x: np.ndarray) -> np.ndarray:
        import onnxruntime as ort
        with self.lock:
            if name not in self.s:
                f = MODELS / "face" / f"{name}.onnx"
                if not f.is_file():
                    raise FileNotFoundError("the face models are missing: run `bear setup`")
                self.s[name] = ort.InferenceSession(str(f), providers=["CPUExecutionProvider"])
        return self.s[name].run(None, {self.s[name].get_inputs()[0].name: x})[0][0]

    def faces(self, im: np.ndarray, sure: float = .4) -> list[list[float]]:
        h, w = im.shape[:2]
        W, H = (max(32, round(n * 640 / max(h, w) / 32) * 32) for n in (w, h))
        o = self.run("face_detect", cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA)[..., ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255).T
        o = o[o[:, 4] > sure]
        b = [[float(x - bw / 2), float(y - bh / 2), float(bw), float(bh)] for x, y, bw, bh in o[:, :4]]
        keep = [b[i] for i in cv2.dnn.NMSBoxes(b, o[:, 4].tolist(), sure, .6)]
        return sorted([[round(float(np.clip(v, 0, 1)), 4) for v in (x / W, y / H, (x + bw) / W, (y + bh) / H)] for x, y, bw, bh in keep], key=lambda f: (f[0] - f[2]) * (f[3] - f[1]))

    def person(self, im: np.ndarray, box: list[float]) -> np.ndarray:
        h, w = im.shape[:2]
        d = max((box[2] - box[0]) * w, (box[3] - box[1]) * h) * .9
        cx, cy = (box[0] + box[2]) / 2 * w, (box[1] + box[3]) / 2 * h
        c = im[max(0, int(cy - d)):int(cy + d), max(0, int(cx - d)):int(cx + d)]
        v = self.run("likeness", (cv2.resize(c, (384, 384), interpolation=cv2.INTER_AREA)[..., ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255 - .5) / .5)
        return v / (np.linalg.norm(v) or 1)

    def match(self, im: np.ndarray, cards: list[np.ndarray]) -> tuple[list, list]:
        """Which face belongs to which character, in the order of the cast, and how alike each one is."""
        found = self.faces(im)[:4]
        want = [self.person(c, f[0]) if (f := self.faces(c)) else None for c in cards]
        seen = [self.person(im, b) for b in found]
        boxes: list = [None] * len(cards)
        like: list = [None] * len(cards)
        pairs = sorted(((float(a @ b) if a is not None else 0., i, k) for i, a in enumerate(want) for k, b in enumerate(seen)), reverse=True)
        for x, i, k in pairs:
            if boxes[i] is None and found[k] not in boxes:
                boxes[i], like[i] = found[k], round(x, 3)
        return boxes, like


def relight(new: np.ndarray, old: np.ndarray) -> np.ndarray:
    """Keep the new lines but the old light and colour: the painter likes to bleach a face when it sees only a crop."""
    a, b = new.astype(np.float32), old.astype(np.float32)
    soft = lambda x: cv2.GaussianBlur(x, (0, 0), max(new.shape[:2]) / 14)
    return np.clip(a + soft(b) - soft(a), 0, 255).round().astype(np.uint8)


class Artist:
    """One reference drawing per character, made once per series. Every panel is painted from it, so the person stays the same."""
    name = "painted"

    def __init__(self, folder: Path, side: int = 1024):
        self.cards, self.side, self.lock, self.eyes = Path(folder), side, threading.Lock(), Eyes()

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
        st, cast, behind = style(), self.facing(p, sheets), self.behind(p, sheets)
        n = ["Nobody is visible.", "There is exactly one person." if not behind else "Exactly one face is visible.", "There are exactly two people."][len(cast)]
        people = " ".join(f"{'The person' if len(cast) == 1 else ['The first person', 'The second person'][i]}{' facing us' if behind else ''} is {sheets[c.id].name}, the one from {'the reference image' if len(cast) == 1 else 'image ' + str(i + 1)}: {who(sheets[c.id], p.framing == 'extreme_close')}; expression: {st['feel'].get(c.emotion, c.emotion)}. Same face, hair and clothes as in the reference, in a new pose." for i, c in enumerate(cast))
        shot = SHOT["medium" if p.framing == "over_shoulder" and not behind else p.framing].replace("{behind}", behind and f"{sheets[behind].name}, {sheets[behind].look}")
        return (f"One full-frame panel of a Korean action manhwa. {shot}. {ANGLE[p.angle]} {n} {people} What happens: {p.action or 'a tense silence'}. "
                f"Place: {p.place}, in {world}. Lighting: {st['light'].get(p.mood, p.mood)}. {st['face'] + ' ' if cast and p.framing not in ('wide', 'action') else ''}{st['look']} {st['avoid']}")

    @staticmethod
    def behind(p: PanelBlueprint, sheets: dict) -> str:
        """In an over-the-shoulder shot, the listener is seen from behind. With a reference drawing the painter would show that face as well."""
        two = [c.id for c in p.cast if c.id in sheets]
        return next((i for i in reversed(two) if i != p.speaker), "") if p.framing == "over_shoulder" and len(two) == 2 else ""

    def facing(self, p: PanelBlueprint, sheets: dict) -> list:
        return [c for c in p.cast if c.id in sheets and c.id != self.behind(p, sheets)]

    def draw(self, p: PanelBlueprint, w: int, h: int, out: Path, sheets: dict, world: str = "") -> dict:
        """Paint, then measure: the right number of faces, and each one is the right person. A miss is painted once more, and the better one kept."""
        out.mkdir(parents=True, exist_ok=True)
        k, cast = self.side / max(w, h), [c.id for c in self.facing(p, sheets)]
        cards = [self.card(sheets[i]) for i in cast]
        need = {"close": 1, "medium": len(cast), "over_shoulder": 1}.get(p.framing, 0) if cast else 0
        best = None
        for again in range(2):
            im = PAINTER.paint(self.words(p, sheets, world), round(w * k / 16) * 16, round(h * k / 16) * 16, p.seed + 7919 * again, cards)
            boxes, like = self.eyes.match(im, cards)
            wrong = 2 * max(0, need - sum(b is not None for b in boxes)) + sum(x < SAME for x, b in zip(like, boxes, strict=True) if x is not None and (b[2] - b[0]) * im.shape[1] >= 60) * bool(need)
            if best is None or wrong < best[0]:
                best = (wrong, im, boxes, like)
            if not wrong:
                break
        wrong, im, boxes, like = best
        H, W = im.shape[:2]
        if p.framing == "extreme_close" and (b := next((b for b in boxes if b), None)):
            # The painter likes to show the whole head, so the eyes are cut out and drawn again at full size.
            cw = min(1, (b[2] - b[0]) * 1.05) * W
            ch = cw * H / W
            x, y = int(np.clip((b[0] + b[2]) / 2 * W - cw / 2, 0, W - cw)), int(np.clip((b[1] + .42 * (b[3] - b[1])) * H - ch / 2, 0, H - ch))
            crop = cv2.resize(im[y:y + int(ch), x:x + int(cw)], (W, H), interpolation=cv2.INTER_CUBIC)
            im = relight(PAINTER.paint(f"Redraw this same extreme close-up of the eyes with very fine ink lines and detailed irises. {irises(sheets[cast[0]])} Same person, same expression, same light, same framing. {style()['face']} {style()['avoid']}", W, H, p.seed, [crop]), crop)
            boxes = [None] * len(boxes)
        g, art = style().get("grade"), {"backend": self.name, "faces": boxes, "likeness": like, "picture": str(out / "panel.png")}
        save = lambda name, x: write_image(out / f"{name}.png", grade(x, g, p.seed) if g else x)
        save("panel", im)
        who_speaks = cast.index(p.speaker) if p.line and p.delivery != "thought" and p.speaker in cast else None
        for name, n, part, change in (("talk", who_speaks, (.78, .34, .24), "the mouth is open, in the middle of a word"), ("blink", 0 if cast and p.framing in ("close", "medium") else None, (.46, .5, .2), "both eyes are closed")):
            if n is not None and boxes[n] and (boxes[n][2] - boxes[n][0]) * W > 60:
                save(name, self.redraw(im, boxes[n], f"Same picture, same person, same drawing style, but {change}. Change nothing else.", 384, p.seed, part))
                art[name] = str(out / f"{name}.png")
        every = [c.id for c in p.cast if c.id in sheets]  # boxes in the order of the whole cast
        art["faces"], art["likeness"] = ([dict(zip(cast, x, strict=True)).get(i) for i in every] for x in (boxes, like))
        return {"talk": None, "blink": None} | art

    @staticmethod
    def redraw(im: np.ndarray, box: list, prompt: str, size: int, seed: int, part: tuple[float, float, float]) -> np.ndarray:
        """Paint one face again from its own crop, but take only the mouth or the eyes: a full new face loses scars and expression.
        part: how far down the face it lies, then half its width and half its height, all as shares of the face box."""
        H, W = im.shape[:2]
        s = min(H, W, int(max((box[2] - box[0]) * W, (box[3] - box[1]) * H) * 1.6))
        x, y = (int(np.clip((box[i] + box[i + 2]) / 2 * n - s / 2, 0, n - s)) for i, n in ((0, W), (1, H)))
        crop = im[y:y + s, x:x + s]
        new = cv2.resize(PAINTER.paint(prompt, size, size, seed, [cv2.resize(crop, (size, size), interpolation=cv2.INTER_CUBIC)]), (s, s), interpolation=cv2.INTER_AREA)
        bw, bh = (box[2] - box[0]) * W, (box[3] - box[1]) * H
        gx, gy = np.meshgrid(np.arange(s) + x, np.arange(s) + y)
        r = np.hypot((gx - (box[0] * W + bw / 2)) / (part[1] * bw), (gy - (box[1] * H + part[0] * bh)) / (part[2] * bh))
        new = relight(new, crop)
        m = np.clip((1 - r) / .3, 0, 1).astype(np.float32)[..., None]
        out = im.copy()
        out[y:y + s, x:x + s] = (crop * (1 - m) + new * m).round().astype(np.uint8)
        return out

    def close(self) -> None:
        PAINTER.stop()


def irises(c: CharacterSheet) -> str:
    """Said on its own, because the painter turns eyes brown when the colour is only one word in a list."""
    m = re.search(r"([\w-]+) eyes|eyes (?:are )?([\w-]+)", c.face)
    colour = next((x for x in (m.groups() if m else ()) if x and re.search("blue|green|grey|gray|brown|amber|hazel|black|dark|gold|violet|red|silver", x)), "")
    return f"Both irises are {colour}, exactly the same colour in the left and the right eye." if colour else ""


def who(c: CharacterSheet, eyes_only: bool = False) -> str:
    if eyes_only:  # clothes and tools cannot be seen, and end up drawn on the face
        return f"{c.look}, {c.face}. {irises(c)}"
    return ", ".join(x for x in (c.look, c.body, c.face, c.outfit and "wearing " + c.outfit) if x)
