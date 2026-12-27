"""Makes a drawn panel move: layered camera, blinking, talking, breathing, effects."""
from __future__ import annotations
import math, subprocess
from pathlib import Path
import cv2, numpy as np
from . import MODELS, read_image, write_image
from .lettering import bubble, sound_word
from .schemas import PanelBlueprint

DEPTH = {"bg": .35, "env": .62, "ch": 1.0, "fx": 1.25}


def bezier(t: float, p1: float = .22, p2: float = .92) -> float:
    t = min(1, max(0, t))
    return 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3


def camera(kind: str, t: float, sec: float) -> tuple[float, float, float, float]:
    """x, y (fraction of width), zoom, roll in degrees."""
    e, s = bezier(t), t * sec
    if kind == "dolly_in":
        return 0, 0, 1 + .085 * e, 0
    if kind == "dolly_out":
        return 0, 0, 1.085 - .085 * e, 0
    if kind in ("pan_left", "pan_right"):
        return (.045 - .09 * e) * (1 if kind == "pan_left" else -1), 0, 1.03, 0
    if kind == "whip_pan":
        k = math.exp(-s * 11)
        return -.075 * k * math.cos(s * 9), 0, 1.03 + .03 * e, 0
    if kind == "dutch_tilt":
        return 0, 0, 1.05 + .04 * e, -2.6 * e + .8
    k = math.exp(-s * 4.2)  # impact_shake: trauma that dies away
    return .02 * k * math.sin(s * 71), .016 * k * math.sin(s * 93 + 1), 1.03 + .075 * k, 1.5 * k * math.sin(s * 57)


def load(path) -> np.ndarray:
    im = read_image(path)
    if im.shape[2] == 3:
        im = np.dstack([im, np.full(im.shape[:2], 255, np.uint8)])
    im = im.astype(np.float32) / 255
    im[..., :3] *= im[..., 3:]  # premultiplied: no pale halos when layers move
    return im


def split_flat(path, out: Path) -> dict[str, np.ndarray]:
    """For ordinary pictures: estimate depth, lift out the near part, and fill the hole behind it."""
    import onnxruntime as ort
    im = read_image(path)[..., :3]
    h, w = im.shape[:2]
    m = MODELS / "depth/model_quantized.onnx"
    if not m.is_file():
        raise FileNotFoundError("depth model missing: run `bear setup --depth`")
    x = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2RGB), (518, 518), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    x = ((x - [.485, .456, .406]) / [.229, .224, .225]).transpose(2, 0, 1)[None].astype(np.float32)
    s = ort.InferenceSession(str(m), providers=["CPUExecutionProvider"])
    d = s.run(None, {s.get_inputs()[0].name: x})[0].squeeze()
    d = cv2.resize((d - d.min()) / (np.ptp(d) + 1e-6), (w, h))
    t, _ = cv2.threshold((d * 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    a = cv2.GaussianBlur((d * 255 > t).astype(np.float32), (0, 0), 1.2)  # no colour step: black ink and heavy shadow confuse it
    hole = cv2.dilate((a > .05).astype(np.uint8), np.ones((9, 9)))
    small = cv2.inpaint(cv2.resize(im, None, fx=.5, fy=.5), cv2.resize(hole, None, fx=.5, fy=.5, interpolation=cv2.INTER_NEAREST), 5, cv2.INPAINT_TELEA)
    back = np.where(hole[..., None] > 0, cv2.resize(small, (w, h)), im)
    write_image(out / "depth.png", (d * 255).astype(np.uint8))
    o = np.ones((h, w, 1), np.float32)
    return {"bg": np.dstack([back.astype(np.float32) / 255, o]), "ch": np.dstack([im.astype(np.float32) / 255 * a[..., None], a[..., None]])}


def over(dst: np.ndarray, src: np.ndarray) -> None:
    dst *= 1 - src[..., 3:]
    dst += src[..., :3]


def on_paper(frame: np.ndarray, i: int, seed: int) -> None:
    """Drawn pictures: a faint grain that changes 8 times a second, like ink filmed on paper, in place of glowing dust."""
    h, w = frame.shape[:2]
    n = np.random.default_rng(seed * 997 + i // 3).standard_normal((h // 2, w // 2)).astype(np.float32)
    frame += cv2.resize(n, (w, h))[..., None] * .012


def motes(frame, t, sec, seed, color, n=26):
    r = np.random.default_rng(seed)
    h, w = frame.shape[:2]
    glow = np.zeros((h // 2, w // 2, 3), np.float32)
    for a, b, v, s, p in r.random((n, 5)):
        y = (b - t * sec * (.05 + v * .12)) % 1
        x = (a + .02 * math.sin(t * sec * 2 + p * 9)) % 1
        cv2.circle(glow, (int(x * w / 2), int(y * h / 2)), max(1, int(h * .0012 + s * h * .0028)), tuple(c * (.35 + .6 * p) for c in color), -1, cv2.LINE_AA)
    frame += cv2.resize(glow + 1.5 * cv2.GaussianBlur(glow, (0, 0), h / 220), (w, h))


def animate(p: PanelBlueprint, art: dict, out: Path, w: int, h: int, fps: int, frames: int, voice: np.ndarray | None = None, rate: int = 24000, fade: str = "") -> dict:
    L = art["layers"]
    lay = split_flat(L["flat"], out.parent) if "flat" in L else {k: load(v) for k, v in L.items()}
    H, W = lay["bg"].shape[:2]
    base = max(w / W, h / H)
    face_n = [[(x - .5) * W * base / w + .5 if i % 2 == 0 else (x - .5) * H * base / h + .5 for i, x in enumerate(f)] for f in art.get("faces", [])]
    al = cv2.warpAffine(lay["ch"][..., 3], np.float32([[base, 0, (w - W * base) / 2], [0, base, (h - H * base) / 2]]), (w, h)) if "ch" in lay else np.zeros((h, w), np.float32)
    bub, info = None, {}
    if p.line:
        who = next((i for i, c in enumerate(p.cast) if c.id == p.speaker), -1)
        im, info = bubble(p.line, p.speaker or "narrator", w, h, al * 255, face_n, who, any(c.id == p.speaker and c.emotion in ("angry", "shocked") for c in p.cast), p.seed)
        bub = np.asarray(im).astype(np.float32)[..., [2, 1, 0, 3]] / 255
        bub[..., :3] *= bub[..., 3:]
    word = None
    if p.framing == "clash":
        ix, iy = art.get("impact") or (.5, .5)
        word = np.asarray(sound_word(["KRAK!", "BAM!", "THOOM!"][p.seed % 3], w, h, (.24 if ix > .5 else .76, .2), p.seed)).astype(np.float32)[..., [2, 1, 0, 3]] / 255
        word[..., :3] *= word[..., 3:]
    env = np.zeros(frames)
    if voice is not None and len(voice):
        for i in range(frames):
            a = voice[int(i / fps * rate):int((i + 1) / fps * rate)]
            env[i] = np.sqrt((a ** 2).mean()) if len(a) else 0
        env /= env.max() or 1
    sec, rng = frames / fps, np.random.default_rng(p.seed)
    blink = rng.uniform(.35, .8) * sec
    col = {"night": (1., .85, .5), "dusk": (.4, .7, 1.), "day": (1., 1., 1.), "menace": (.25, .3, 1.)}[p.mood]
    tmp = out.with_suffix(".tmp.mp4")
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-g", str(fps), "-bf", "0", "-video_track_timescale", "90000", "-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
    luma, still = [], max(0, min(frames - 8, int(frames * .6)))  # bubble and impact are in, any fade is not
    try:
        for i in range(frames):
            t = i / max(1, frames - 1)
            x, y, z, roll = camera(p.camera, t, sec)
            f = np.zeros((h, w, 3), np.float32)
            for name in ("bg", "env", "ch", "fx"):
                if name not in lay:
                    continue
                im = lay[name]
                if name == "ch":
                    if "ch_blink" in lay and 0 <= i / fps - blink < .13:
                        im = lay["ch_blink"]
                    elif "ch_open" in lay and env[i] > .22 and (i // 2) % 3 != 2:
                        im = lay["ch_open"]
                d = DEPTH[name]
                k = base * (1 + (z - 1) * (d if name != "bg" else .5))
                r = math.radians(roll)
                c, s = k * math.cos(r), k * math.sin(r)
                by = (1 + .0035 * math.sin(i / fps * 2.4)) if name == "ch" and p.framing != "clash" else 1
                M = np.float32([[c, -s, 0], [s, c * by, 0]])
                M[:, 2] = [w / 2 + x * w * d - M[0, 0] * W / 2 - M[0, 1] * H / 2, h / 2 + y * w * d - M[1, 0] * W / 2 - M[1, 1] * H / 2 - (by - 1) * h / 2 * k]
                over(f, cv2.warpAffine(im, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE if name in ("bg", "env") else cv2.BORDER_CONSTANT))
            if art.get("backend") == "painted":
                on_paper(f, i, p.seed)
            elif p.framing != "clash":
                motes(f, t, sec, p.seed, col)
            if p.camera == "whip_pan" and i / fps < .2:
                n = max(3, int(w * .09 * (1 - i / fps / .2))) | 1
                f = cv2.blur(f, (n, 1))
            if word is not None and i / fps > .04:
                k = 1 + .5 * math.exp(-i / fps * 14)
                M = np.float32([[k, 0, w / 2 * (1 - k)], [0, k, h / 2 * (1 - k)]])
                over(f, cv2.warpAffine(word, M, (w, h)))
            if p.framing == "clash" and i < 2:
                f = 1 - f if i == 0 else f * .4 + .6  # impact frames
            if bub is not None:
                over(f, bub * min(1, (i + 1) / 4))
            if fade == "in" and i < 6:
                f *= (i + 1) / 7
            if fade == "out" and i >= frames - 6:
                f *= (frames - i) / 7
            f = (np.clip(f, 0, 1) * 255).astype(np.uint8)
            if i == still:
                write_image(out.with_suffix(".jpg"), f)
            luma.append(float(f[::8, ::8].mean()))
            ff.stdin.write(f.tobytes())
    finally:
        ff.stdin.close()
        code = ff.wait()
    if code:
        raise RuntimeError("ffmpeg could not write the panel")
    tmp.replace(out)
    return {"video": str(out), "still": str(out.with_suffix(".jpg")), "frames": frames, "luma": round(float(np.mean(luma)), 1), "bubble": info, "faces": face_n}
