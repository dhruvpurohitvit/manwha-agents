"""Bubbles and captions are drawn as shapes and fonts, never by an image model."""
from __future__ import annotations
import math, random
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from . import ROOT

FONTS = ROOT / "renderer/fonts"


def wrap(d, text, font, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if cur and d.textlength(t, font=font) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + [cur]


def cost_map(alpha: np.ndarray, faces: list, w: int, h: int) -> np.ndarray:
    """High where the picture matters: the figure, and above all the face, with room above it for hair and the tail."""
    m = (alpha > 40).astype(np.float32)
    for x0, y0, x1, y1 in faces:
        px, py = (x1 - x0) * .12, (y1 - y0) * .1
        m[max(0, int((y0 - 4.5 * py) * h)):max(0, int((y1 + py) * h)), max(0, int((x0 - px) * w)):max(0, int((x1 + px) * w))] = 9
    return m


def place(cost: np.ndarray, bw: int, bh: int, face, w: int, h: int) -> tuple[int, int, float]:
    s = np.pad(cost, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    best = None
    fx, fy = ((face[0] + face[2]) / 2 * w, (face[1] + face[3]) / 2 * h) if face else (w / 2, h * .4)
    m = int(h * .04)
    for y in range(m, h - bh - m + 1, max(4, h // 36)):
        for x in range(m, w - bw - m + 1, max(4, w // 48)):
            hit = float(s[y + bh, x + bw] - s[y, x + bw] - s[y + bh, x] + s[y, x]) / (bw * bh)
            c = hit * 10 + math.hypot(x + bw / 2 - fx, y + bh / 2 - fy) / w + .35 * y / h
            if best is None or c < best[2]:
                best = (x, y, c)
    return best or (m, m, 99.0)


def bubble(text: str, speaker: str, w: int, h: int, alpha: np.ndarray, faces: list, who: int, loud: bool, seed: int) -> tuple[Image.Image, dict]:
    k = 2
    im = Image.new("RGBA", (w * k, h * k))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONTS / "ComicNeue.ttf"), int(min(w, h) * .056) * k)
    size, narr = f.size, speaker == "narrator"
    lines = wrap(d, text, f, w * k * (.5 if narr else .3) if w > h else w * k * .55)
    tw, th = max(d.textlength(l, font=f) for l in lines), len(lines) * size * 1.12
    bw, bh = (int(tw + size * 1.3), int(th + size * .9)) if narr else (int(tw * 1.22 + size * 1.7), int(th * 1.3 + size * 1.35))
    face = faces[who] if 0 <= who < len(faces) else None
    if narr:
        x, y = (w * k - bw) // 2, int(h * k * .95) - bh
        d.rectangle([x, y, x + bw, y + bh], fill="#0d0b18", outline="#fffdf6", width=max(2, size // 14))
    else:
        x, y, _ = place(cost_map(alpha, faces, w, h), min(bw // k, w - 2), min(bh // k, h - 2), face, w, h)
        x, y = x * k, y * k
        cx, cy, rx, ry = x + bw / 2, y + bh / 2, bw / 2, bh / 2
        tx, ty = ((face[0] + face[2]) / 2 * w * k, (face[1] * .3 + face[3] * .7) * h * k) if face else (cx, cy + ry * 1.5)
        a = math.atan2(ty - cy, tx - cx)
        reach = min(.42 * math.hypot(tx - cx, ty - cy) + .58 * math.hypot(rx * math.cos(a), ry * math.sin(a)), math.hypot(rx * math.cos(a), ry * math.sin(a)) + size * 1.6)
        if face:  # the tail points at the speaker but never covers the face
            hw, hh = (face[2] - face[0]) * .62 * w * k, (face[3] - face[1]) * .62 * h * k
            ox, oy = abs(cx - (face[0] + face[2]) / 2 * w * k), abs(cy - (face[1] + face[3]) / 2 * h * k)
            ux, uy = abs(math.cos(a)) + 1e-6, abs(math.sin(a)) + 1e-6
            reach = min(reach, max((ox - hw) / ux, (oy - hh) / uy))
        edge = 1 / math.hypot(math.cos(a) / rx, math.sin(a) / ry)  # where this direction leaves the bubble
        reach = max(reach, edge * 1.1)
        r, n, pts = random.Random(seed), 46 if loud else 120, []
        for i in range(n + 1):
            b = a + .13 + i / n * (2 * math.pi - .26)
            z = (.9 if i % 2 else 1.06 + r.random() * .15) if loud else 1
            pts.append((cx + math.cos(b) * rx * z, cy + math.sin(b) * ry * z))
        pts.append((cx + math.cos(a) * reach, cy + math.sin(a) * reach))
        d.polygon(pts, fill="white")
        d.line(pts + pts[:2], fill="#0d0b18", width=max(3, size // 9), joint="curve")
    for i, l in enumerate(lines):
        d.text((x + bw / 2, y + bh / 2 + (i - (len(lines) - 1) / 2) * size * 1.12), l, font=f, fill="#ffffff" if narr else "#14111c", anchor="mm")
    box = [x / k / w, y / k / h, (x + bw) / k / w, (y + bh) / k / h]
    return im.resize((w, h), Image.LANCZOS), {"box": box, "inside": box[0] >= -.01 and box[1] >= -.01 and box[2] <= 1.01 and box[3] <= 1.01}


def strip(frames: list, kinds: list[str], out, width: int = 900) -> None:
    """The same panels as a scrolling webtoon: full-bleed wide shots, inset and tilted close-ups that overlap."""
    ims, y = [], 60
    for i, (im, k) in enumerate(zip(frames, kinds)):
        w = width if k in ("wide", "clash") else int(width * (.8 if k == "medium" else .66))
        im = im.convert("RGB").resize((w, round(im.height * w / im.width)), Image.LANCZOS)
        h = im.height
        t = 0 if k in ("wide",) else [18, -22, 14, -16][i % 4]  # slanted edges
        m = Image.new("L", (w * 2, h * 2))
        q = [(0, max(0, t) * 2), (w * 2, max(0, -t) * 2), (w * 2, (h - max(0, t)) * 2), (0, (h - max(0, -t)) * 2)]
        ImageDraw.Draw(m).polygon(q, fill=255)
        x = 0 if w == width else 26 if i % 2 else width - w - 26
        ims.append((im, m.resize((w, h), Image.LANCZOS), x, y, [(a / 2 + x, b / 2 + y) for a, b in q], w == width))
        y += h + (-34 if k == "close" and i + 1 < len(kinds) and kinds[i + 1] == "close" else 34)
    if y > 60000 and width > 200:  # a JPEG cannot be taller than 65,535 pixels
        return strip(frames, kinds, out, int(width * 60000 / y))
    page = Image.new("RGB", (width, y + 40), "#fffdf8")
    d = ImageDraw.Draw(page)
    for im, m, x, top, q, full in ims:
        page.paste(im, (x, top), m)
        if not full:
            d.line(q + q[:2], fill="#0d0b18", width=6, joint="curve")
    page.save(out, quality=92)


def sound_word(word: str, w: int, h: int, at: tuple[float, float], seed: int) -> Image.Image:
    im = Image.new("RGBA", (w, h))
    s = int(h * .24)
    f = ImageFont.truetype(str(FONTS / "Bangers.ttf"), s)
    t = Image.new("RGBA", (int(f.getlength(word) + s), int(s * 1.7)))
    d = ImageDraw.Draw(t)
    c = (t.width / 2, t.height / 2)
    d.text(c, word, font=f, fill="#ff5a1f", anchor="mm", stroke_width=s // 7, stroke_fill="#ff5a1f")
    d.text(c, word, font=f, fill="white", anchor="mm", stroke_width=s // 13, stroke_fill="#120a18")
    t = t.rotate(random.Random(seed).choice([-11, 9, 13]), expand=True, resample=Image.BICUBIC)
    x = int(min(max(at[0] * w - t.width / 2, 0), w - t.width))
    im.alpha_composite(t, (max(0, x), max(0, int(min(max(at[1] * h - t.height / 2, 0), h - t.height)))))
    return im
