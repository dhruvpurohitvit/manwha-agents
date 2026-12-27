"""Bubbles, captions, sound words and the scrolling strip. All are drawn from shapes and fonts, never by an image model."""
from __future__ import annotations
import functools, json, math, random, re
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from . import ROOT

FONTS = ROOT / "swarm/fonts"
INK, BAR = (20, 16, 25), "\ue000"  # BAR is a capital I without crossbars, added to our lettering font
K = 3  # drawn this many times larger, then reduced, for smooth edges
SMALL = {"a", "an", "the", "i", "to", "of", "and", "or", "but", "in", "on", "at", "my", "your", "is", "it's", "for"}


@functools.lru_cache(64)
def font(name: str, px: int):
    return ImageFont.truetype(str(FONTS / f"{name}.ttf"), px)


@functools.lru_cache(1)
def pairs() -> dict[str, int]:
    """Pillow on Windows cannot read this font's own kerning, so the pairs lie beside it, in thousandths of the size."""
    return json.loads((FONTS / "kerning.json").read_text(encoding="utf8"))


@functools.lru_cache(4096)
def letter(f, c: str) -> float:
    return f.getlength(c)


def steps(f, s: str) -> list[float]:
    """Where each letter starts, and where the text ends."""
    at = [0.]
    for i, c in enumerate(s):
        at.append(at[-1] + letter(f, c) + pairs().get(s[i:i + 2], 0) * f.size / 1000)
    return at


def length(f, s: str) -> float:
    return steps(f, s)[-1]


# ---- type ----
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


def caps(text: str) -> str:
    """Comic capitals. Only the word I keeps its crossbars: I'M, but not THIS, and not A.I."""
    t = re.sub(r"\.{3,}", "…", " ".join(text.split())).upper()
    t = re.sub(r'(^|[\s(\[—-])"', r"\1“", t).replace('"', "”")
    t = re.sub(r"(^|[\s(\[—“-])'", r"\1‘", t).replace("'", "’")
    return re.sub(r"I", lambda m: "I" if re.search(r"(?<![\w.])$", t[:m.start()]) and not re.match(r"\w|\.\w|-I\w", t[m.end():]) else BAR, t)


def split(words: list[str], n: int, f, flat: bool) -> tuple[float, list[str]]:
    """The best way to set the words in n lines: widest in the middle, or all alike in a box. Returns how uneven it is, too."""
    rim = [1 if flat else math.sqrt(1 - ((i - (n - 1) / 2) / (n / 2 + .3)) ** 2) for i in range(n)]
    unit = length(f, " ".join(words)) / sum(rim)
    best = {0: (0.0, [])}
    for i in range(n):
        new = {}
        for a, (c, lines) in best.items():
            for b in range(a + 1, len(words) - (n - i - 1) + 1):
                if i == n - 1 and b < len(words):
                    continue
                s, last = " ".join(words[a:b]), words[b - 1].replace(BAR, "I").lower()
                bad = c + (length(f, s) / unit - rim[i]) ** 2 + (b < len(words)) * (.12 * (last in SMALL) - .06 * (last[-1] in ".,!?…—"))
                if b not in new or bad < new[b][0]:
                    new[b] = (bad, lines + [s])
        best = new
    return best[len(words)]


def layout(text: str, px: int, flat: bool, shape: float, width: float) -> tuple:
    """Lines whose block comes closest to the wanted shape without passing the width. Returns font, lines, width, height, leading."""
    f, words, best = font("BearLettering", px), text.split(), None
    lead = px * 1.08
    for n in range(1, min(9, len(words)) + 1):
        bad, lines = split(words, n, f, flat)
        w, h = max(length(f, x) for x in lines), lead * (n - 1) + px * .72
        c = abs(math.log((w + px) / (h + px) / shape)) + 1.2 * bad / n + 9 * max(0, w / width - 1)
        if best is None or c < best[0]:
            best = (c, f, lines, w, h, lead)
    return best[1:]


# ---- where ----
def saliency(picture: np.ndarray, faces: list, w: int, h: int) -> np.ndarray:
    """0 where nothing happens, high on detail, on colour that stands out, and on hair and shoulders."""
    im = cv2.GaussianBlur(cv2.cvtColor(picture, cv2.COLOR_BGR2LAB).astype(np.float32), (0, 0), 1.2)
    edge = cv2.GaussianBlur(np.hypot(cv2.Sobel(im[..., 0], cv2.CV_32F, 1, 0), cv2.Sobel(im[..., 0], cv2.CV_32F, 0, 1)), (0, 0), w / 50)
    odd = cv2.GaussianBlur(np.abs(im - im.mean((0, 1))).sum(2), (0, 0), w / 50)
    s: np.ndarray = sum(a * np.clip(m / (np.percentile(m, 96) + 6), 0, 1) for a, m in ((.6, edge), (.4, odd)))  # type: ignore[assignment]
    for x0, y0, x1, y1 in faces:
        fw, fh = x1 - x0, y1 - y0
        for v, box in ((.7, (x0 - fw, y1, x1 + fw, y1 + 3.5 * fh)), (1.5, (x0 - .35 * fw, y0 - .55 * fh, x1 + .35 * fw, y1 + .15 * fh))):
            a, b, c, d = (int(max(0, q) * m) for q, m in zip(box, (w, h, w, h)))
            s[b:d, a:c] = np.maximum(s[b:d, a:c], v)
    return s


def overlap(a, b) -> float:
    """How much of box b is covered by box a."""
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) / max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))


def mouth(face) -> tuple[float, float]:
    return (face[0] + face[2]) / 2, face[1] * .22 + face[3] * .78


def crosses(p, q, box) -> bool:
    return any(box[0] < p[0] + (q[0] - p[0]) * t < box[2] and box[1] < p[1] + (q[1] - p[1]) * t < box[3] for t in np.linspace(0, 1, 24))


def place(quiet: np.ndarray, bw: float, bh: float, faces: list, who: int, w: int, h: int, note: bool, room: float) -> tuple[float, float, bool]:
    """The top left corner, in pixels, of the calmest spot near the speaker, with room for a tail, and whether it leaves every face free."""
    sh, sw = quiet.shape
    s, m, best = np.pad(quiet, ((1, 0), (1, 0))).cumsum(0).cumsum(1), .03 * min(w, h), None
    px = [[x * n for x, n in zip(f, (w, h, w, h))] for f in faces]
    wide = [[a - .06 * (c - a), b - .12 * (d - b), c + .06 * (c - a), d + .06 * (d - b)] for a, b, c, d in px]
    me = mouth(px[who]) if who >= 0 else None
    for y in np.linspace(m, max(m, h - bh - m), 28):
        for x in np.linspace(m, max(m, w - bw - m), 40):
            box, c = (x, y, x + bw, y + bh), (x + bw / 2, y + bh / 2)
            a, b, d, e = int(x / w * sw), int(y / h * sh), min(sw, int((x + bw) / w * sw) + 1), min(sh, int((y + bh) / h * sh) + 1)
            bad = 2.2 * float(s[e, d] - s[b, d] - s[e, a] + s[b, a]) / ((d - a) * (e - b)) + .25 * y / h
            hit = max((overlap(box, f) for f in px), default=0)
            bad += 50 * (hit > 0) + 200 * hit + 8 * max((overlap(box, f) for f in wide), default=0)
            if note:  # a caption belongs to an edge, the top left one first
                bad += 2 * min(y - m, h - m - bh - y) / h + .8 * min(x - m, w - m - bw - x) / w + .15 * x / w
            elif me:
                near = px[who]
                bad += 1.5 * max(0, 1 - math.hypot(max(x - near[2], 0, near[0] - x - bw), max(y - near[3], 0, near[1] - y - bh)) / room)
                bad += 1.3 * math.hypot(max(x - me[0], 0, me[0] - x - bw), max(y - me[1], 0, me[1] - y - bh)) / min(w, h) + .3 * (c[1] > me[1])
                for i, f in enumerate(px):
                    if i != who:  # words stay on their speaker's side, and the tail must not run over the other person
                        o = mouth(f)
                        side = 1 if me[0] < o[0] else -1
                        bad += 6 * crosses(c, me, wide[i]) + 3 * max(0, side * (c[0] - (me[0] + o[0]) / 2)) / w + .6 * (side * (c[0] - o[0]) > 0)
            if best is None or bad < best[0]:
                best = (bad, x, y, not hit)
    return best[1:]


# ---- shapes ----
def oval(a: float, b: float, n: int = 160, p: float = 2.35) -> np.ndarray:
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    return np.stack([a * np.sign(c) * np.abs(c) ** (2 / p), b * np.sign(s) * np.abs(s) ** (2 / p)], 1)


def around(lines: list[str], f, lead: float, w: float, h: float, pad: float) -> tuple[float, float]:
    """Half width and half height of the smallest oval that holds every corner of the text, and some air."""
    a, b, grow = w / 2, h / 2 * 1.12, 1.0
    for i, t in enumerate(lines):
        y = abs(i - (len(lines) - 1) / 2) * lead + f.size * .36
        grow = max(grow, ((length(f, t) / 2 / a) ** 2.35 + (y / b) ** 2.35) ** (1 / 2.35))
    return a * grow + pad, b * grow + pad * .85


def evenly(line: np.ndarray, n: int) -> np.ndarray:
    """n points at equal steps along a closed line."""
    line = np.vstack([line, line[:1]])
    at = np.r_[0, np.hypot(*np.diff(line, axis=0).T).cumsum()]
    t = np.linspace(0, at[-1], n, endpoint=False)
    return np.stack([np.interp(t, at, line[:, i]) for i in (0, 1)], 1)


def burst(a: float, b: float, size: float, r: random.Random) -> np.ndarray:
    """Spikes of uneven length with sides that curve in."""
    n = max(12, min(24, round((a + b) * 3.1 / size / 1.25)))
    low, out = evenly(oval(a, b), n * 2), []
    for i in range(n):
        p, tip, q = low[2 * i], low[2 * i + 1], low[(2 * i + 2) % (2 * n)]
        far = tip * (1 + size * (r.uniform(.8, 1.25) if i % 2 else r.uniform(.4, .7)) / np.hypot(*tip))
        for s, e in ((p, far), (far, q)):
            bend = (s + e) / 2 * .955 + (p + q) / 2 * .045
            out += [(1 - t) ** 2 * s + 2 * t * (1 - t) * bend + t * t * e for t in np.linspace(0, 1, 7)[:-1]]
    return np.array(out)


def tail(mid, a: float, b: float, face, others: list, size: float, loud: bool, gap: float) -> tuple[np.ndarray, float]:
    """The middle line of a tail that leaves the bubble towards the mouth and stops before the face, and half its width at the root."""
    mid, aim = np.array(mid), np.array(mouth(face))
    way = (aim - mid) / max(1e-6, np.hypot(*(aim - mid)))
    root = mid + way / (abs(way[0] / a) ** 2.35 + abs(way[1] / b) ** 2.35) ** (1 / 2.35)
    boxes = [(x0 - gap, y0 - gap, x1 + gap, y1 + gap) for x0, y0, x1, y1 in [face, *others]]
    full = float(np.hypot(*(aim - root)))
    long, side = min(full, size * (2.2 if loud else 1.5) + .3 * full), np.array([-way[1], way[0]]) * (1 if way[0] > 0 else -1)
    t, end = np.linspace(0, 1, 40)[:, None], root + way * long
    for bend in ((0,) if loud else (.2, .1, 0)):
        line = (1 - t) ** 2 * root + 2 * t * (1 - t) * ((root + end) / 2 - side * bend * long) + t * t * end
        free = [not any(x0 < x < x1 and y0 < y < y1 for x0, y0, x1, y1 in boxes) for x, y in line]
        if all(free):
            break
    return line if all(free) else line[:free.index(False)], size * (.62 if loud else .42)


def outline(mask: np.ndarray, px: float) -> np.ndarray:
    n = max(1, round(px)) * 2 + 1
    return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n)))


def dashes(mask: np.ndarray, px: float, size: float) -> np.ndarray:
    out = np.zeros_like(mask)
    for c in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        n = max(4, round(cv2.arcLength(c, True) / size / .8))
        for i in range(n):
            cv2.polylines(out, [c[int(len(c) * i / n):int(len(c) * (i + .56) / n)]], False, 255, max(2, round(px * 1.15)), cv2.LINE_AA)
    return out


def bubble(text: str, w: int, h: int, picture: np.ndarray, faces: list, who: int, delivery: str, seed: int) -> tuple[Image.Image, dict]:
    """One line of the story as a clear layer the size of the panel. No tail when the speaker's face is not in the picture."""
    note, loud, soft = delivery == "narration", delivery == "shout", delivery == "whisper"
    who = who if 0 <= who < len(faces) and not note else -1
    sw = 240 if w > h else 150
    sh = max(2, round(sw * h / w))
    quiet = saliency(cv2.resize(picture, (sw, sh), interpolation=cv2.INTER_AREA), faces, sw, sh)
    text = caps(text)
    for shrink in (1, .9, .8, .7, .6, .5):  # smaller letters only when the words would not fit beside the faces
        size = max(6, round(min(w, h) * (.06 if w > h else .054) * (1.15 if loud else .92 if soft else 1) * shrink))
        f, lines, tw, th, lead = layout(text, size, note, (3.4 if note else 1.7) * (1 if w > h or note else .85), w * ((.6 if note else .4) if w > h else .68))
        a, b = (tw / 2 + size * .6, th / 2 + size * .5) if note else around(lines, f, lead, tw, th, size * (.55 if loud else .8 if soft else .66))
        out = size * (1.25 if loud else .75 if delivery == "thought" else 0) + size * .1  # how far spikes, puffs and ink reach past the oval
        bw, bh = 2 * (a + out), 2 * (b + out)
        x, y, free = place(quiet, bw, bh, faces, who, w, h, note, size * 1.3)
        if free and bw < w * .94 and bh < h * (.5 if faces else .8):
            break
    r, mid = random.Random(seed), np.array([x + bw / 2, y + bh / 2])
    mask = np.zeros((h * K, w * K), np.uint8)
    dot = lambda c, rad: cv2.circle(mask, [round(v * K) for v in c], round(rad * K), 255, -1)
    poly = lambda pts: cv2.fillPoly(mask, [np.round(np.asarray(pts) * K).astype(np.int32)], 255)
    if note:
        poly([(mid[0] - a, mid[1] - b), (mid[0] + a, mid[1] - b), (mid[0] + a, mid[1] + b), (mid[0] - a, mid[1] + b)])
    else:
        poly(mid + (burst(a, b, size, r) if loud else oval(a, b)))
    if delivery == "thought":
        n = max(9, round((a + b) * 3.1 / size / 1.35))
        for i, p in enumerate(evenly(oval(a, b), n)):
            dot(mid + p * .95, (a + b) * 3.1 / n * (r.uniform(.52, .64) if i % 2 else .6))
    if who >= 0:
        px = [[v * n for v, n in zip(q, (w, h, w, h))] for q in faces]
        line, wide = tail(mid, a, b, px[who], px[:who] + px[who + 1:], size, loud, size * (.65 if delivery == "thought" else .22))
        if delivery == "thought":
            step = np.r_[0, np.hypot(*np.diff(line, axis=0).T).cumsum()] if len(line) > 1 else [0]
            for at, rad in ((.95, .34), (1.75, .23), (2.35, .14)):
                if step[-1] > (at + rad) * size:
                    dot(line[int(np.searchsorted(step, at * size))], rad * size)
        elif len(line) > 2:
            end = line[-1] - line[0]
            across = np.array([-end[1], end[0]]) / max(1e-6, np.hypot(*end)) * wide
            thin, root = np.linspace(1, 0, len(line))[:, None], mid + (line[0] - mid) * .75
            poly(np.vstack([[root + across], line + across * thin, (line - across * thin)[::-1], [root - across]]))
    pen = max(1.2, size * (.1 if loud else .075)) * K
    im = np.zeros((h * K, w * K, 4), np.uint8)
    im[..., :3] = (250, 246, 236) if note else INK
    inner = cv2.erode(mask, np.ones((3, 3), np.uint8), iterations=max(1, round(pen * 1.1))) if soft else mask  # white on both sides, so the dashes also show on a dark picture
    rim = dashes(inner, pen, size * K) if soft else outline(mask, pen * (.6 if note else 1))
    im[mask > 0, :3] = INK if note else 255
    if soft:
        im[(mask > 0) & (rim > 127), :3] = INK
    im[..., 3] = np.maximum(mask, rim)
    layer = Image.fromarray(im)
    d, big = ImageDraw.Draw(layer), font("BearLettering", size * K)
    for i, t in enumerate(lines):  # placed by the capitals' height, so accents and commas do not move the block
        spots = steps(big, t)
        for c, x0 in zip(t, spots, strict=False):
            d.text((mid[0] * K + x0 - spots[-1] / 2, (mid[1] + (i - (len(lines) - 1) / 2) * lead + size * .35) * K), c, font=big, fill=(250, 246, 236) if note else (62, 56, 72) if soft else INK, anchor="ls")
    box = [float(v) for v in (x / w, y / h, (x + bw) / w, (y + bh) / h)]
    return layer.resize((w, h), Image.BOX), {"box": box, "inside": min(box) >= -.005 and max(box) <= 1.005}


# ---- sound words ----
COLOURS = [((255, 214, 64), (240, 74, 28)), ((255, 255, 255), (240, 74, 28)), ((255, 92, 52), (150, 14, 34)), ((214, 240, 255), (52, 104, 226))]


def spot(faces: list, box: list | None) -> tuple[float, float]:
    """A place for a sound word away from the faces and the bubble."""
    busy = [*faces, *([box] if box else [])]
    return min(((x, y) for y in (.8, .5, .2) for x in (.3, .7, .5)), key=lambda p: sum(overlap((p[0] - .27, p[1] - .14, p[0] + .27, p[1] + .14), b) for b in busy))


def sound_word(word: str, w: int, h: int, at: tuple[float, float], seed: int) -> Image.Image:
    """The noise as a drawing: letters that grow along a curve, a dark and a pale outline, and printed dots in the lower half."""
    r, word, s = random.Random(seed), " ".join(word.upper().split()).replace("...", "…"), max(12, int(min(w, h) * .3))
    if not word:
        return Image.new("RGBA", (w, h))
    top, low = r.choice(COLOURS)
    f = font("Bangers", s * 2)
    widths = [f.getlength(c) * .97 for c in word]
    room = int(s * 1.4)
    flat = Image.new("L", (int(sum(widths)) + 2 * room, 2 * s + 2 * room))
    d, x = ImageDraw.Draw(flat), float(room)
    for c, n in zip(word, widths):
        d.text((x, flat.height / 2 + r.uniform(-.05, .05) * s), c, font=f, fill=255, anchor="lm")
        x += n
    # Every column moves along an arc and is stretched, more at one end than at the other.
    m, W, H = np.asarray(flat), flat.width, flat.height
    grow, bow = r.choice([-1, 1]), r.choice([-1, 1]) * min(.6 * s, .1 * W)
    X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    t = X / W * 2 - 1
    m = cv2.remap(m, X, (Y - H / 2 - bow * (t * t - .4) + .08 * W * grow * t) / (1 + .24 * grow * t) + H / 2, cv2.INTER_LINEAR, borderValue=0)
    ink, pale = outline(m, s * .13), outline(m, s * .24)
    x0, y0, bw, bh = cv2.boundingRect(pale)
    m, ink, pale = (v[y0:y0 + bh, x0:x0 + bw] for v in (m, ink, pale))
    yy, xx = np.mgrid[0:bh, 0:bw].astype(np.float32)
    dot, slope = s * .13, np.clip((yy / bh - .38) * 1.7, 0, 1)
    u, v = (xx + yy) / dot, (xx - yy) / dot  # a grid of dots at 45 degrees that grow towards the bottom
    tone = np.clip((np.sqrt(slope) * .72 - np.hypot(u - np.round(u), v - np.round(v))) * dot * .8 + .5, 0, 1)[..., None]
    rgb = np.array(top) * (1 - tone) + np.array(low) * tone
    a, b = m[..., None] / 255, ink[..., None] / 255
    rgb = (rgb * a + np.array(INK) * (1 - a)) * b + np.array((255, 250, 240)) * (1 - b)
    art = Image.fromarray(np.dstack([rgb, pale]).astype(np.uint8))
    k = min(.62 * w / bw, .3 * h / bh, .75)
    art = art.resize((max(1, round(bw * k)), max(1, round(bh * k))), Image.LANCZOS)
    im, edge = Image.new("RGBA", (w, h)), round(.02 * min(w, h))
    im.alpha_composite(art, tuple(round(min(max(c * n - e / 2, edge), max(edge, n - e - edge))) for c, n, e in zip(at, (w, h), art.size)))
    return im


# ---- the scrolling strip ----
PAGE = {"day": (255, 253, 248), "dusk": (255, 253, 248), "night": (12, 10, 16), "menace": (12, 10, 16)}
GAPS = {"start": .12, "fast": .022, "talk": .13, "move": .36, "hold": .85}  # parts of the page width


def pause(old, new) -> str:
    """What the space before a panel says: a blow follows, talk goes on, we are somewhere else, or hold your breath."""
    fast = lambda p: p.framing == "action" or p.sfx in ("impact", "whoosh") or bool(p.noise)
    dread = lambda p: p.mood == "menace" or p.sfx == "heartbeat" or p.framing in ("close", "extreme_close") and any(c.emotion in ("afraid", "shocked") for c in p.cast)
    if old is None:
        return "start"
    if new.peak or dread(new) and not dread(old):
        return "hold"
    if fast(new) and fast(old):
        return "fast"
    return "move" if new.place != old.place or new.mood != old.mood else "talk"


def scroll(frames: list, panels: list, width: int = 900, before=None) -> Image.Image:
    """The panels as one tall page for a phone. The empty space between them sets the speed of the story.
    before is the panel that came last on the page above, if this one goes on from it."""
    items, y, old = [], 0, before
    for i, (im, p) in enumerate(zip(frames, panels)):
        flat = im.width >= im.height
        why, full = pause(old, p), p.peak or p.framing in ("wide", "action", "extreme_close") or flat and bool(p.line)
        gap, w = round(GAPS[why] * width), width if full else round(width * (.94 if flat else .84))
        x = 0 if full else (width - w) // 2 if p.framing == "medium" else 0 if i % 2 else width - w  # the others touch one side of the page
        size = (w, round(im.height * w / im.width))
        items.append((im, p, why, gap, x, y + gap, size))
        y, old = y + gap + size[1], p
    y += round(width * GAPS["start"])
    if y > 60000 and width > 200:  # a JPEG cannot be taller than 65,535 pixels
        return scroll(frames, panels, int(width * 60000 / y), before)
    page, top, tone = Image.new("RGB", (width, y)), 0, before and PAGE["menace" if before.peak else before.mood]
    for i, (im, p, why, gap, x, at, size) in enumerate(items):
        new, end = PAGE["menace" if why == "hold" else p.mood], items[i + 1][5] - items[i + 1][3] if i + 1 < len(items) else y
        page.paste(new, (0, top, width, end))
        if tone and tone != new and gap > 40:  # the page itself turns dark or light
            t = np.clip(np.linspace(0, 1.7 if why == "hold" else 1, gap), 0, 1)[:, None, None]
            t = t * t * (3 - 2 * t)
            page.paste(Image.fromarray(np.broadcast_to(np.array(tone) * (1 - t) + np.array(new) * t, (gap, width, 3)).astype(np.uint8)), (0, top))
        page.paste(im.convert("RGB").resize(size, Image.LANCZOS), (x, at))
        if new == PAGE["day"]:
            ImageDraw.Draw(page).rectangle([x - 4 * (x == 0), at, x + size[0] - 1 + 4 * (x + size[0] == width), at + size[1] - 1], outline=INK, width=4)
        top, tone = end, new
    return page


def strip(frames: list, panels: list, out, width: int = 900) -> None:
    scroll(frames, panels, width).save(out, quality=92)
