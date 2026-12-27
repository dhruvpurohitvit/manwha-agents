"""A series as a book: a 6x9 inch print PDF, a fixed-layout EPUB 3, and an offline reader. Both screen books also play each chapter's video."""
from __future__ import annotations
import html, io, itertools, json, math, os, random, shutil, statistics, subprocess, time, uuid, zipfile
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from PIL import Image, ImageDraw
from .chapter_stitcher import _list, ff
from .lettering import font, scroll, wrap
from .schemas import PanelBlueprint, SegmentManifest

DPI, BLEED = 300, 38  # every page is drawn with 1/8 inch (37.5 px) around it that a printer may cut off
W, H = 6 * DPI, 9 * DPI  # the page after cutting
FW, FH = W + 2 * BLEED, H + 2 * BLEED
SIDE, TOP, FOOT = BLEED + 112, BLEED + 120, BLEED + 165  # margins
IW, IH, GX, GY = FW - 2 * SIDE, FH - TOP - FOOT, 30, 44  # the grid and its gutters
EDGE = BLEED + 45  # faces and bubbles stay this far from an edge that will be cut
VIEW = (1200, 1800)  # page size on screens
STRIP, SLICE, ARC = 800, 2400, 6  # width and piece height of the scrolling version, and how many parts of an arc make a chapter
INK, PAPER, HOT = "#141019", "#ffffff", "#ff5a1f"


@dataclass
class Pic:
    p: PanelBlueprint
    file: Path
    a: float  # width / height
    safe: tuple | None  # the part that holds faces and bubbles, in fractions. None: nothing to protect
    alt: str
    loud: bool = False
    faces: tuple = ()
    words: tuple = ()  # the bubble, with its spikes
    view: tuple | None = None  # use only this part of the file

    @property
    def lo(self) -> float:
        """The narrowest cell this picture may fill, and hi the widest: it keeps the safe part and at least 60% of the picture."""
        return max(self.a * .6, self.a * (self.safe[2] - self.safe[0]) if self.safe else 0)

    @property
    def hi(self) -> float:
        return min(self.a / .6, self.a / max(.01, self.safe[3] - self.safe[1]) if self.safe else 9)


def clean(t) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(t)).split())


# ---- what is in the book ----
def frames(clip: Path, results: list[dict]) -> None:
    """Clips made before Bear kept its stills: take the same frames back out of the video."""
    at, want = 0, []
    for r in results:
        want.append(at + max(0, min(r["frames"] - 8, int(r["frames"] * .6))))
        at += r["frames"]
    tmp = clip / "panels.part"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    pick = "+".join(rf"eq(n\,{n})" for n in want)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip / "clip.mp4"), "-vf", f"select={pick}", "-fps_mode", "passthrough", "-q:v", "2", "-start_number", "0", str(tmp / "%03d.jpg")], check=True)
    shutil.rmtree(clip / "panels", ignore_errors=True)
    tmp.replace(clip / "panels")


def groups(units: list[dict], parts: list[int]) -> list[list[int]]:
    """Which parts make up each chapter. A chapter unit is one, page units in a row are one, an arc gives one for each 6 parts."""
    out, left, page = [], set(parts), False
    for u in sorted(units, key=lambda u: u["first"]):
        ns = [n for n in range(u["first"], u["last"] + 1) if n in left]
        left -= set(ns)
        step = {"arc": ARC, "clip": 1}.get(u["mode"], len(ns) or 1)
        new = [ns[i:i + step] for i in range(0, len(ns), step)]
        if u["mode"] == "page" and page and new and out[-1][-1] + 1 == ns[0]:
            out[-1] += new.pop()
        out, page = out + new, u["mode"] == "page"
    return sorted(out + [[n] for n in left])  # parts from before units existed


def load(project: Path) -> tuple[str, list[dict]]:
    files = sorted((project / "clips").glob("s*/manifest.json"))
    if not files:
        raise ValueError("this series has no finished clip yet")
    title, names, board = project.resolve().name.replace("-", " ").title(), {}, None
    if (project / "board.db").is_file():
        from .blackboard import Blackboard
        from .lore import Lore
        board = Blackboard(project / "board.db")
        lore = Lore(board)
        names, known = {k: clean(c.name) for k, c in lore.characters().items()}, lore.about()["title"]
        title = title if known == "Untitled" else known
    if (project / "series.json").is_file():
        title = json.loads((project / "series.json").read_text(encoding="utf8")).get("title") or title
    parts = {}
    for f in files:
        d, m = f.parent, SegmentManifest.model_validate_json(f.read_text(encoding="utf8"))
        res = [board.result(f"{d.name}/p{p.index:03d}/move") if board else None for p in m.panels]
        stills = [d / "panels" / f"{i:03d}.jpg" for i in range(len(m.panels))]
        if not all(x.is_file() for x in stills):
            if not all(res) or sum(r["frames"] for r in res) != m.frames:
                raise ValueError(f"{d.name} has no saved pictures and its board is missing, so its pages cannot be made")
            frames(d, res)
        pics = [picture(p, f, r, names) for p, f, r in zip(m.panels, stills, res)]
        parts[m.segment] = {"m": m, "id": d.name, "pics": pics, "clip": d / "clip.mp4", "sub": "" if clean(m.title) == f"Part {m.segment}" else clean(m.title)}
    saved = project / "project.json"
    units = json.loads(saved.read_text(encoding="utf8")).get("units") or [] if saved.is_file() else []
    out = []
    for i, g in enumerate(groups(units, list(parts))):
        ps = [parts[n] for n in g]
        pics, first = [x for p in ps for x in p["pics"]], ps[0]
        if not any(x.loud for x in pics):
            n = len(pics)  # an impact panel becomes the splash, unless that would leave one panel alone on a page
            for x in sorted((x for i, x in enumerate(pics) if (x.p.framing == "action" or x.p.sfx == "impact") and i != 1 and i != n - 2), key=lambda x: x.p.framing != "action")[:1]:
                x.loud = True
        n = i + 1 if units else g[0]
        out.append({"id": first["id"], "n": n, "name": f"Chapter {n}" + (f": {first['sub']}" if first["sub"] else ""), "sub": first["sub"], "pics": pics, "parts": ps, "shape": (first["m"].width, first["m"].height)})
    return clean(title) or "Untitled", out


def picture(p: PanelBlueprint, file: Path, r: dict | None, names: dict) -> Pic:
    with Image.open(file) as im:
        a = im.width / im.height
    faces: tuple = ()
    words: tuple = ()
    safe: tuple
    if r is None or p.noise or getattr(p, "sfx", "") == "impact" and p.framing == "action":  # unknown contents, or a big sound word: show all of it
        safe = (.03, .03, .97, .97)
    else:  # a face box has no hair in it, an angry bubble has spikes, and the camera has moved a little since they were measured
        grow = lambda b, x, up, down: (b[0] - (b[2] - b[0]) * x, b[1] - (b[3] - b[1]) * up, b[2] + (b[2] - b[0]) * x, b[3] + (b[3] - b[1]) * down)
        faces, spike = tuple(r.get("faces") or []), .1 * (p.delivery == "speech" and any(c.id == p.speaker and c.emotion in ("angry", "shocked") for c in p.cast))  # clips from before shouts had their own bubble
        words = (grow(r["bubble"]["box"], spike, spike, spike),) if r.get("bubble") else ()
        keep = [grow(b, .15, .4, .1) for b in faces] + list(words)
        lo, hi = zip(*[(b[:2], b[2:]) for b in keep]) if keep else ((), ())
        safe = (*(max(0, min(x) - .02) for x in zip(*lo)), *(min(1, max(x) + .02) for x in zip(*hi))) if lo else None
    who = lambda i: names.get(i) or i.replace("_", " ").title()
    alt = f"{' and '.join(who(c.id) for c in p.cast) or 'The scene'}, {p.framing.replace('_', ' ')} shot."
    alt += f" {clean(p.action).rstrip('.')}." if clean(p.action) else ""
    alt += f" At {clean(p.place).rstrip('.')}." if clean(p.place) else ""
    alt += f" {'Caption' if p.speaker in (None, 'narrator') else who(p.speaker) + ' says'}: “{clean(p.line)}”" if clean(p.line) else ""
    return Pic(p, file, a, safe, alt, bool(getattr(p, "peak", False)), faces, words)


def portrait(q: Pic, a: float, low: float) -> Pic | None:
    """The part of a picture with this shape that shows a whole face and no speech, for covers. Its face stays above `low`."""
    f = a / q.a
    if f > 1 or not q.faces:
        return None
    best, everyone = None, (min(b[0] for b in q.faces), 0, max(b[2] for b in q.faces), 0)
    for t in (everyone, *q.faces):
        for i in range(61):
            x = i / 60 * (1 - f)
            whole = lambda b, x=x: b[0] >= x + f * .06 and b[2] <= x + f * .94
            clear = lambda b, x=x: b[2] <= x or b[0] >= x + f
            off = abs((t[0] + t[2]) / 2 - x - f / 2) + (t is not everyone) * .5
            off -= 3 * min([.05] + [max(b[0] - x - f, x - b[2]) for b in q.words])  # away from the bubble and its tail
            if whole(t) and all(whole(b) or clear(b) for b in q.faces) and all(map(clear, q.words)) and max(b[3] for b in q.faces if whole(b)) < low and (best is None or off < best[0]):
                best = (off, x)
    return best and replace(q, a=a, safe=None, view=(best[1], 0, best[1] + f, 1))


# ---- page layout ----
SHAPES = [s for n in (1, 2, 3) for s in itertools.product((1, 2, 3), repeat=n) if sum(s) <= 5]


def side(q: Pic) -> bool:
    """May this picture run off the left and right of the page?"""
    return not q.safe or q.safe[0] > .05 and q.safe[2] < .95


def arrange(pics: list[Pic], shape: tuple) -> tuple[float, list] | None:
    """Rows of the given lengths, stretched to fill the page within what each picture allows. Returns how bad it looks, and the cells."""
    it = iter(pics)
    rows = [[next(it) for _ in range(n)] for n in shape]
    if len(rows) > 1 and any(len(r) == 3 and r[0].a > 1 for r in rows):
        return None  # three wide pictures side by side are too small to read
    top = len(rows[0]) == 1 and side(rows[0][0]) and (not rows[0][0].safe or rows[0][0].safe[1] > .12) and (rows[0][0].p.framing in ("wide", "action") or rows[0][0].p.index % 3 == 0)  # opens at the very edge of the page
    wide = [len(r) == 1 and side(r[0]) and (r[0].p.framing in ("wide", "action") or top and i == 0) for i, r in enumerate(rows)]
    ws = [(FW if b else IW) - GX * (len(r) - 1) for r, b in zip(rows, wide)]
    high = lambda f: [w / sum(f(x) for x in r) for w, r in zip(ws, rows)]
    mid, tall, flat = high(lambda x: x.a), [min(t, w / (r[0].a * (r[0].safe[2] - r[0].safe[0]) * FW / (FW - 2 * EDGE))) if b and r[0].safe else t for t, w, r, b in zip(high(lambda x: x.lo), ws, rows, wide)], high(lambda x: x.hi)
    room = IH + (TOP if top else 0) - GY * (len(rows) - 1)
    end = tall if sum(mid) < room else flat
    t = min(1, (room - sum(mid)) / (sum(end) - sum(mid) or 1))
    hs = [a + (b - a) * max(0, t) for a, b in zip(mid, end)]
    k = min(1, room / sum(hs))  # still too tall: make every row a little narrower
    if k < .8:
        return None
    spare = room - sum(hs) * k
    bad = 2 * (1 - k) + 2 * max(0, spare / room - .04) + .08 * len(shape) * (len(set(shape)) == 1 and len(shape) > 1)
    y, cells, gap = float(0 if top else TOP), [], GY + min(spare / len(rows), 40)
    y += 0.0 if top else max(0, spare - (gap - GY) * (len(rows) - 1)) / 2
    for i, (r, w, h) in enumerate(zip(rows, ws, hs)):
        asp = [x.a for x in r]
        want, lim = w / h, [w / h] if len(r) == 1 else [x.lo if w / h < sum(asp) else x.hi for x in r]
        u = (want - sum(asp)) / (sum(lim) - sum(asp) or 1)
        cw = [(a + (b - a) * u) * h * k for a, b in zip(asp, lim)]
        full = sum(cw) + GX * (len(r) - 1)
        x = (FW - full) / 2 if k == 1 or wide[i] else SIDE if i % 2 else FW - SIDE - full
        for c, q in zip(cw, r):
            cells.append((q, x, y, c, h * k))
            crop = min(c / (h * k), q.a) / max(c / (h * k), q.a)
            words = .055 * min(1, q.a) * max(h * k, c / q.a) * 72 / DPI  # letter size in points
            bad += ((1 - crop) + (max(0, 8 - words) ** 2 / 3 if q.p.line else 0)) / len(pics)
            x += c + GX
        y += h * k + gap
    return bad, cells


def pages(pics: list[Pic]) -> list[list]:
    """Splits a chapter at its big moments, then finds the best run of 2 to 5 panel pages between them."""
    out, run = [], []
    for x in [*pics, None]:
        if x is not None and not x.loud:
            run.append(x)
            continue
        best: list[dict] = [{(): (0, [])}] + [{} for _ in run]
        for i in range(len(run)):
            for s in SHAPES:
                n = sum(s)
                if i + n > len(run) or not best[i]:
                    continue
                r = (6, [(run[i], 0, 0, FW, FH)]) if n == 1 else arrange(run[i:i + n], s)
                if r:
                    for before, (cost, done) in best[i].items():
                        c = cost + r[0] * n + .5 * (before == s)
                        if s not in best[i + n] or c < best[i + n][s][0]:
                            best[i + n][s] = (c, done + [r[1]])
        out += min(best[-1].values(), key=lambda v: v[0])[1]
        out += [[(x, 0, 0, FW, FH)]] if x else []
        run = []
    return out


# ---- drawing ----
def fit(d, text: str, name: str, px: int, w: int, h: int):
    """The largest size at which the text fits the box."""
    while True:
        f = font(name, px)
        lines = wrap(d, text, f, w)
        if px <= 24 or len(lines) * px * 1.1 <= h and max(d.textlength(x, font=f) for x in lines) <= w:
            return f, lines
        px = int(px * .92)


class Artist:
    def __init__(self):
        self.dpi: list[float] = []

    def cut(self, q: Pic, w: int, h: int, left: int = 0, right: int = 0, top: int = 0, force: bool = False) -> Image.Image | None:
        """The picture filling w x h, with its safe part clear of the slanted edges. None when that is impossible."""
        with Image.open(q.file) as im:
            im = im.convert("RGB")
        if q.view:
            im = im.crop(tuple(round(v * n) for v, n in zip(q.view, im.size * 2)))
        k = max(w / im.width, h / im.height)
        s, bw, bh = q.safe or (.5, .4, .5, .4), im.width * k, im.height * k
        x = max(0, min((s[0] + s[2]) / 2 * bw - (left + w - right) / 2, bw - w))
        y = max(0, min((s[1] + s[3]) / 2 * bh - h / 2, bh - h))
        if not force and q.safe and (s[0] * bw - x < left - 2 or s[2] * bw - x > w - right + 2 or s[1] * bh - y < top - 2 or s[3] * bh - y > h + 2):
            return None
        self.dpi.append(DPI / k)
        return im.resize((round(w), round(h)), Image.LANCZOS, (x / k, y / k, min(im.width, (x + w) / k), min(im.height, (y + h) / k)))

    def splash(self, q: Pic) -> Image.Image:
        """One picture for the whole page. A wide one that cannot lose its sides gets speed lines above and below."""
        im = self.cut(q, FW, FH, EDGE, EDGE, EDGE)
        if im:
            return im
        page = Image.new("RGB", (FW, FH), INK)
        a = min(q.a, max(q.a * (q.safe[2] - q.safe[0]) * FW / (FW - 2 * EDGE), FW / FH))
        h = min(FH, round(FW / a))
        y, r, d = round((FH - h) * .46), random.Random(q.p.seed), ImageDraw.Draw(page)
        with Image.open(q.file) as im:  # the lines take the strongest colour of the picture
            glow = max(im.convert("RGB").resize((16, 9)).get_flattened_data(), key=lambda c: max(c) - min(c))
        for i in range(260):
            t, z = r.random() * math.tau, r.uniform(.004, .016)
            far, near = FH, r.uniform(.34, .8) * FW
            d.polygon([(FW / 2 + math.cos(t) * near, y + h / 2 + math.sin(t) * near)] + [(FW / 2 + math.cos(t + j) * far, y + h / 2 + math.sin(t + j) * far) for j in (-z, z)], fill="white" if i % 3 == 0 else glow)
        if side(q) or q.p.framing == "action":
            page.paste(self.cut(q, FW, h, EDGE, EDGE) or self.cut(q, FW, h, force=True), (0, y))
            d.rectangle([-20, y - 9, FW + 20, y + h + 9], outline=INK, width=20)
        else:
            w, h = FW - 2 * EDGE, round((FW - 2 * EDGE) / max(q.lo, FW / FH))
            page.paste(self.cut(q, w, h) or self.cut(q, w, h, force=True), (EDGE, y))
            d.rectangle([EDGE - 12, y - 12, EDGE + w + 12, y + h + 12], outline="white", width=14)
        return page

    def grid(self, cells: list, number: int) -> Image.Image:
        if len(cells) == 1:
            return self.splash(cells[0][0])
        page = Image.new("RGB", (FW, FH), PAPER)
        d = ImageDraw.Draw(page)
        for i, (q, x, y, w, h) in enumerate(cells):
            mate = lambda j, y=y: 0 <= j < len(cells) and abs(cells[j][2] - y) < 1
            # A leaning gutter between neighbours, but only when both pictures can spare the corner.
            pair, s = [cells[j] for j in (i - 1, i, i + 1) if mate(j)], 0
            if len(pair) == 2:
                s = 26 * (1 if pair[0][0].p.index % 4 < 2 else -1)
                n = len(self.dpi)
                if not all(self.cut(c[0], c[3] + 26, c[4], *((0, 52) if c is pair[0] else (52, 0))) for c in pair):
                    s = 0
                del self.dpi[n:]
            ext = abs(s)
            first = len(pair) == 2 and pair[0] is cells[i]
            bx = x if first or not s else x - ext
            im = self.cut(q, w + ext, h, *((0, 2 * ext) if first else (2 * ext, 0)) if s else (0, 0)) or self.cut(q, w + ext, h, force=True)
            q4 = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            if s:
                j, k = (1, 2) if first else (0, 3)
                q4[j], q4[k] = (q4[j][0] + s, y), (q4[k][0] - s, y + h)
            m = Image.new("L", im.size)
            ImageDraw.Draw(m).polygon([(a - bx, b - y) for a, b in q4], fill=255)
            page.paste(im, (round(bx), round(y)), m)
            d.line(q4 + q4[:2], fill=INK, width=9, joint="curve")
        left = number % 2 == 0
        d.text((SIDE if left else FW - SIDE, FH - BLEED - 75), str(number), font=font("ComicNeue", 46), fill=INK, anchor="lm" if left else "rm")
        return page

    def cover(self, title: str, q: Pic) -> Image.Image:
        page = self.splash(q)
        shade = Image.linear_gradient("L").resize((FW, FH // 2)).point(lambda v: min(255, int(v * 1.5)))
        page.paste(Image.new("RGB", shade.size, "#0d0914"), (0, FH - FH // 2), shade)
        d = ImageDraw.Draw(page)
        f, lines = fit(d, title.upper(), "Bangers", 400, W - 260, 560)
        y = FH - BLEED - 190 - len(lines) * f.size
        d.rectangle([SIDE + 20, y - 60, SIDE + 260, y - 40], fill=HOT)
        for i, x in enumerate(lines):
            d.text((SIDE + 20, y + i * f.size), x, font=f, fill="white", stroke_width=f.size // 22, stroke_fill="#0d0914")
        return page

    def opener(self, c: dict, q: Pic) -> Image.Image:
        page, h = Image.new("RGB", (FW, FH), INK), round(FW / (q.a if q.view else max(1.05, q.lo)))
        d = ImageDraw.Draw(page)
        im = self.cut(q, FW, h) or self.cut(q, FW, h, force=True)
        page.paste(im, (0, 0))
        h = min(h, round(FH * .76))
        d.polygon([(0, h - 10), (FW, h - 130 if not q.safe or q.safe[3] < .9 else h - 10), (FW, FH), (0, FH)], fill=INK)
        d.text((SIDE + 20, h + 40), "CHAPTER", font=font("Anton", 110), fill="white")
        f, x = fit(d, str(c["n"]), "Bangers", min(760, round((FH - h - 330) / .95)), W // 2, 900)
        d.text((SIDE + 10, h + 170), x[0], font=f, fill=HOT)
        if c["sub"]:
            f, x = fit(d, c["sub"], "ComicNeue", 110, W - 800, FH - h - 400)
            for i, t in enumerate(x):
                d.text((FW - SIDE, FH - 330 - (len(x) - 1 - i) * f.size * 1.1), t, font=f, fill="white", anchor="rs")
        return page

    def contents(self, rows: list) -> Image.Image:
        page = Image.new("RGB", (FW, FH), PAPER)
        d = ImageDraw.Draw(page)
        d.text((SIDE, TOP + 60), "CONTENTS", font=font("Bangers", 220), fill=INK)
        for i, (name, n) in enumerate(rows):
            y = TOP + 430 + i * 78
            f, t = font("ComicNeue", 54), name
            while d.textlength(t, font=f) > IW - 200:
                t = t[:-2].rstrip() + "…"
            d.text((SIDE, y), t, font=f, fill=INK)
            d.text((FW - SIDE, y), str(n), font=f, fill=INK, anchor="ra")
        return page


# ---- files ----
def pdf(out: Path, jpgs: list[Path], title: str, bleed: bool) -> None:
    """Printers want bleed on the three outer edges only, never at the spine. Page 1 is a right-hand page."""
    b, s, at = 9 if bleed else 0, 72 / DPI, []
    esc = lambda t: "<" + ("\ufeff" + t).encode("utf-16-be").hex() + ">"
    with open(out, "wb") as f:
        def obj(head: str, data: bytes | None = None):
            at.append(f.tell())
            f.write(f"{len(at)} 0 obj\n{head}\n".encode() + (b"" if data is None else b"stream\n" + data + b"\nendstream\n") + b"endobj\n")
        f.write(b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n")
        obj("<< /Type /Catalog /Pages 2 0 R /Lang (en) /ViewerPreferences << /DisplayDocTitle true >> /PageLayout /TwoPageRight >>")
        obj(f"<< /Type /Pages /Count {len(jpgs)} /Kids [{' '.join(f'{4 + 3 * i} 0 R' for i in range(len(jpgs)))}] >>")
        obj(f"<< /Title {esc(title)} /Subject {esc('AI-generated story and pictures')} /Producer (Bear) >>")
        for i, j in enumerate(jpgs):
            x = 0 if i % 2 == 0 else b  # where the finished page starts: the spine is on the left of odd pages
            box = f"/MediaBox [0 0 {432 + b} {648 + 2 * b}] /BleedBox [0 0 {432 + b} {648 + 2 * b}] /TrimBox [{x} {b} {x + 432} {b + 648}]"
            obj(f"<< /Type /Page /Parent 2 0 R {box} /Contents {5 + 3 * i} 0 R /Resources << /XObject << /P {6 + 3 * i} 0 R >> >> >>")
            draw = f"q {FW * s:.3f} 0 0 {FH * s:.3f} {x - BLEED * s:.3f} {b - BLEED * s:.3f} cm /P Do Q".encode()
            obj(f"<< /Length {len(draw)} >>", draw)
            data = j.read_bytes()
            obj(f"<< /Type /XObject /Subtype /Image /Width {FW} /Height {FH} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>", data)
        x = f.tell()
        f.write(f"xref\n0 {len(at) + 1}\n0000000000 65535 f \n".encode() + b"".join(b"%010d 00000 n \n" % a for a in at) + f"trailer << /Size {len(at) + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{x}\n%%EOF\n".encode())


def epub(out: Path, book: dict, folder: Path, key: str, film: bool = True) -> None:
    """With film, each chapter's first page carries its video. The poster is that page's own picture, so nothing else moves."""
    e, n = lambda t: html.escape(t, quote=True), len(book["pages"])
    doc = lambda head, body: f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en"><head><meta charset="utf-8"/>{head}</head><body>{body}</body></html>'
    size = f"width={VIEW[0]}, height={VIEW[1]}"
    films = {c["page"]: (c, i) for i, c in enumerate(book["chapters"])} if film else {}
    items = "".join(f'<item id="v{i}" href="{c["video"]}" media-type="video/mp4"/><item id="s{i}" href="pages/poster{i + 1}.jpg" media-type="image/jpeg"/>' for c, i in films.values())
    items += "".join(f'<item id="i{i}" href="{p["src"]}" media-type="image/jpeg"{" properties=" + chr(34) + "cover-image" + chr(34) if i == 0 else ""}/><item id="p{i}" href="p{i + 1:03d}.xhtml" media-type="application/xhtml+xml"/>' for i, p in enumerate(book["pages"]))
    spine = "".join(f'<itemref idref="p{i}" properties="page-spread-{"left" if i % 2 else "right"}"/>' for i in range(n))
    meta = {"accessMode": ["visual", "textual"], "accessModeSufficient": ["visual", "textual"], "accessibilityFeature": ["alternativeText", "tableOfContents"], "accessibilityHazard": ["unknown" if film else "none"], "accessibilitySummary": ["Every page is a picture. Its text alternative names who is shown and gives all spoken lines." + film * " Each chapter also has a video that tells the same story with voices, and may flash."]}
    if film:
        meta["accessMode"].append("auditory")
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id" xml:lang="en"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="id">urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, "bear:" + key)}</dc:identifier><dc:title>{e(book["title"])}</dc:title><dc:language>en</dc:language><dc:description>AI-generated story and pictures, made with Bear.</dc:description>
<meta property="dcterms:modified">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</meta><meta property="rendition:layout">pre-paginated</meta><meta property="rendition:orientation">auto</meta><meta property="rendition:spread">landscape</meta><meta name="cover" content="i0"/>
{"".join(f'<meta property="schema:{k}">{v}</meta>' for k, vs in meta.items() for v in vs)}</metadata>
<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{items}</manifest><spine page-progression-direction="ltr">{spine}</spine></package>"""
    link = lambda i, t: f'<li><a href="p{i + 1:03d}.xhtml">{e(t)}</a></li>'
    nav = f'<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>{link(0, "Cover")}{"".join(link(c["page"], c["name"]) for c in book["chapters"])}</ol></nav><nav epub:type="page-list" hidden=""><ol>{"".join(link(i, str(i + 1)) for i in range(n))}</ol></nav>'
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/book.opf", opf)
        z.writestr("OEBPS/nav.xhtml", doc(f"<title>{e(book['title'])}</title>", nav))
        css = f"html,body{{margin:0;padding:0}}img{{display:block;width:{VIEW[0]}px;height:{VIEW[1]}px}}video{{position:absolute;left:0;top:0;width:{VIEW[0]}px;background:#000}}"

        def video(i: int) -> str:
            if i not in films:
                return ""
            c, k = films[i]
            high = min(1000, round(VIEW[0] * c["h"] / c["w"]))
            with Image.open(folder / book["pages"][i]["src"]) as im:
                im.crop((0, 0, VIEW[0], high)).save(b := io.BytesIO(), "JPEG", quality=88)
            z.writestr(f"OEBPS/pages/poster{k + 1}.jpg", b.getvalue(), zipfile.ZIP_STORED)
            z.write(folder / c["video"], "OEBPS/" + c["video"], zipfile.ZIP_STORED)
            return f'<video controls="controls" preload="none" poster="pages/poster{k + 1}.jpg" style="height:{high}px" aria-label="{e("Video of " + c["name"])}"><source src="{c["video"]}" type="video/mp4"/><p>This reader cannot play video. The next pages tell the whole chapter.</p></video>'
        for i, p in enumerate(book["pages"]):
            z.writestr(f"OEBPS/p{i + 1:03d}.xhtml", doc(f'<title>{e(book["title"])}, page {i + 1}</title><meta name="viewport" content="{size}"/><style>{css}</style>', f'<div><img src="{p["src"]}" alt="{e(p["alt"])}"/>{video(i)}</div>'))
            z.write(folder / p["src"], "OEBPS/" + p["src"], zipfile.ZIP_STORED)


def film(c: dict, to: Path) -> None:
    """The chapter's video: its only clip, or its clips one after another with the pictures untouched."""
    clips = [p["clip"] for p in c["parts"]]
    if len(clips) > 1:
        names = _list(clips, to.with_suffix(".txt"))
        ff("-f", "concat", "-safe", 0, "-i", names, "-c:v", "copy", "-af", "aresample=async=1", "-c:a", "aac", "-b:a", "192k", "-metadata", "comment=AI-generated story and voices", "-movflags", "+faststart", to)
        return names.unlink()
    try:
        os.link(clips[0], to)  # the same file twice costs no disk
    except OSError:
        shutil.copyfile(clips[0], to)


def long(c: dict, folder: Path, start: int) -> list[dict]:
    """The chapter as a scrolling strip, in pieces that a phone can load one by one."""
    out, before = [], None
    for part in c["parts"]:
        page = scroll([Image.open(q.file) for q in part["pics"]], [q.p for q in part["pics"]], STRIP, before)
        for y in range(0, page.height, SLICE):
            im, src = page.crop((0, y, page.width, min(page.height, y + SLICE))), f"pages/{start + len(out)}.jpg"
            im.save(folder / src, quality=82)
            out.append({"src": src, "w": im.width, "h": im.height, "alt": " ".join(q.alt for q in part["pics"]) if y == 0 else ""})
        before = part["pics"][-1].p
    return out


def make(project: Path, bleed: bool = False, video: bool = True) -> dict:
    """Builds everything beside the old book, then swaps it in, so a failure never leaves half a book.
    video=False leaves the video out of the EPUB, for stores that refuse it. The reader always has it."""
    project = Path(project)
    title, chapters = load(project)
    art, sheets = Artist(), []  # sheets: (what draws the page, its text alternative, its chapter)
    pics = [x for c in chapters for x in c["pics"]]
    crops = [(portrait(q, FW / FH, .76), q) for q in pics]
    best, star = max(((c or q, q) for c, q in crops), key=lambda v: (v[0] is not v[1], not v[1].p.line, v[1].p.framing != "wide", -v[1].p.index))
    sheets.append((lambda n: art.cover(title, best), f"Cover: {title}", 0))
    toc = range(0, len(chapters), 26) if len(chapters) > 2 else ()
    at = 1 + len(toc)
    for c in chapters:
        c["cells"], c["page"] = pages(c["pics"]), at
        at += 1 + len(c["cells"])
    for k in toc:
        rows = [(c["name"], c["page"] + 1) for c in chapters[k:k + 26]]
        sheets.append((partial(lambda rows, n: art.contents(rows), rows), "Contents. " + "; ".join(f"{a}, page {b}" for a, b in rows), 0))
    for i, c in enumerate(chapters):
        face = max(((portrait(q, 1.05, .9) or portrait(q, FW / FH, .76) or q, q) for q in c["pics"]), key=lambda v: (v[0] is not v[1], v[1] is not star, not v[1].p.line, v[1].p.framing == "wide"))[0]
        sheets.append((partial(lambda c, q, n: art.opener(c, q), c, face), c["name"], i))
        sheets += [(partial(art.grid, x), " ".join(f"Panel {k + 1}: {q[0].alt}" for k, q in enumerate(x)), i) for x in c["cells"]]
    out, tmp, old = project / "book", project / "book.part", project / "book.old"
    if old.exists() and not out.exists():  # the last run stopped between the two renames
        old.replace(out)
    for d in (tmp, old):
        shutil.rmtree(d, ignore_errors=True)
    for part in ("pages", "video", "print"):
        (tmp / part).mkdir(parents=True)
    book: dict = {"title": title, "pages": [], "chapters": [{"name": c["name"], "page": c["page"], "video": f"video/{c['id']}.mp4", "w": c["shape"][0], "h": c["shape"][1], "strip": []} for c in chapters]}
    for i, (draw, alt, ch) in enumerate(sheets):
        page, src = draw(i + 1), f"pages/{i + 1:03d}.jpg"
        page.save(tmp / "print" / f"{i:04d}.jpg", quality=92, subsampling=0, dpi=(DPI, DPI))
        page.crop((BLEED, BLEED, BLEED + W, BLEED + H)).resize(VIEW, Image.LANCZOS).save(tmp / src, quality=88)
        book["pages"].append({"src": src, "alt": alt, "ch": ch})
    pdf(tmp / "book.pdf", sorted((tmp / "print").iterdir()), title, bleed)
    shutil.rmtree(tmp / "print")
    n = 10001  # numbered apart from the pages
    for c, b in zip(chapters, book["chapters"]):
        film(c, tmp / b["video"])
        b["strip"] = long(c, tmp, n)
        n += len(b["strip"])
    epub(tmp / "book.epub", book, tmp, f"{project.resolve().name}/{title}", video)
    data = json.dumps(book).replace("<", "\\u003c")
    (tmp / "reader.html").write_text(READER.replace("%BOOK%", data, 1).replace("%TITLE%", html.escape(title), 1), encoding="utf8")
    if out.exists():
        try:
            out.replace(old)
        except PermissionError:  # Windows keeps files that are open in another program
            shutil.rmtree(tmp, ignore_errors=True)
            raise ValueError("the old book is open in another program: close it and try again") from None
    tmp.replace(out)
    shutil.rmtree(old, ignore_errors=True)
    return {"folder": str(out), "pages": len(sheets), "dpi": round(statistics.median(art.dpi)), "dpi_low": round(min(art.dpi)), "bleed": bleed, "video": video}


READER = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%TITLE%</title><style>
:root{--ink:#141019;--hot:#ff5a1f;--night:#1c1233;--soft:#cfc1e6}*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;min-height:100dvh;background:var(--night);color:#fff;font:16px/1.4 system-ui,"Segoe UI",sans-serif;display:flex;flex-direction:column}
header,footer{display:flex;align-items:center;gap:12px;padding:10px clamp(12px,3vw,36px)}h1{font:italic 900 22px/1.1 Impact,"Arial Narrow",sans-serif;margin:0;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button,select{font:inherit;font-weight:700;min-height:44px;padding:0 16px;border:2px solid var(--soft);border-radius:3px;background:var(--night);color:#fff;cursor:pointer}select{max-width:46vw;font-weight:400}button:disabled{opacity:.35;cursor:default}
#long{width:min(100%,800px);margin:auto;background:#0c0a10}#long section{padding-bottom:40px}#long h2{display:flex;align-items:center;gap:12px;margin:0;padding:22px 12px 14px;font:900 24px/1.15 Impact,"Arial Narrow",sans-serif;scroll-margin-top:66px}#long h2 span{flex:1}#long h2 button{font:700 16px system-ui,sans-serif}#long img{display:block;width:100%;height:auto}#long #stage{padding:0 0 14px}
body.long header{position:sticky;top:0;z-index:2;background:var(--night)}button[aria-pressed=true]{background:var(--hot);border-color:var(--hot);color:#1d0900}
.mode{display:flex}.mode button+button{border-left:0;border-radius:0 3px 3px 0}.mode button:first-child{border-radius:3px 0 0 3px}
:focus-visible{outline:3px solid #7fa6ff;outline-offset:2px}
#stage{padding:0 12px 14px}video{display:block;margin:auto;max-width:100%;max-height:68dvh;background:#000}
main{flex:1;display:grid;place-items:center;padding:0 8px;overflow:hidden}
#book{--h:min(calc(100dvh - 140px),calc((100vw - 32px)*.75));position:relative;height:var(--h);width:calc(var(--h)*4/3);perspective:2400px;touch-action:pan-y pinch-zoom;user-select:none;cursor:pointer}
#book.one{--h:min(calc(100dvh - 132px),calc((100vw - 16px)*1.5));width:calc(var(--h)*2/3)}
#book img{position:absolute;top:0;height:100%;width:50%;background:#fff}#book img.l{left:0}#book img.r{left:50%}#book.one img{left:0;width:100%}#book img:not([src]){visibility:hidden}
#book:not(.one)>img.l{box-shadow:inset -20px 0 20px #0003}#fold{position:absolute;left:50%;top:0;bottom:0;width:7%;transform:translateX(-50%);background:linear-gradient(90deg,#0000,#0005 48%,#0005 52%,#0000);pointer-events:none}.one #fold,.edge #fold{display:none}
.leaf{position:absolute;top:0;left:50%;width:50%;height:100%;transform-origin:left;transform-style:preserve-3d;pointer-events:none}.one .leaf{left:0;width:100%}#book .leaf img{left:0;width:100%;backface-visibility:hidden}.leaf img+img{transform:rotateY(180deg)}
footer{justify-content:center}#where{min-width:9.5em;text-align:center;font-variant-numeric:tabular-nums}
body.long #watch{display:none}
@media(max-width:640px){header{flex-wrap:wrap;gap:8px}h1{flex:1 1 40%;font-size:19px}select{flex:1 1 40%;max-width:none;min-width:0}.mode,.mode button{flex:1}.long h1{display:none}.long .mode{flex:none}#book.one{--h:min(calc(100dvh - 176px),calc((100vw - 16px)*1.5))}}
</style></head><body><header><h1></h1><select aria-label="Chapter"></select><div class="mode" role="group" aria-label="How to read"><button id="paged" aria-pressed="true">Pages</button><button id="flow" aria-pressed="false">Scroll</button></div><button id="watch" aria-pressed="false">Watch</button></header>
<section id="stage" hidden><video controls playsinline preload="metadata"></video></section>
<main><div id="book"><img class="l" alt=""><img class="r" alt=""><div id="fold"></div></div></main><div id="long" hidden></div>
<footer><button id="back" aria-label="Previous page">Back</button><span id="where" role="status"></span><button id="next" aria-label="Next page">Next</button></footer>
<script>
const B=%BOOK%,$=q=>document.querySelector(q),N=B.pages.length,book=$('#book'),v=$('video'),list=$('select'),still=matchMedia('(prefers-reduced-motion:reduce)'),narrow=matchMedia('(max-width:820px) and (orientation:portrait),(max-width:560px)');
let at=0,leaf=null,flow=false,here=0;const stage=$('#stage'),strip=$('#long');$('h1').textContent=B.title;B.chapters.forEach((c,i)=>list.add(new Option(c.name,i)));
const one=()=>narrow.matches,pair=p=>one()?[-1,p]:[p%2?p:p-1,p%2?p+1:p],chapter=()=>{if(flow)return here;const s=pair(at);return B.pages[s[1]<N?s[1]:s[0]].ch};
const put=(e,i)=>{const p=B.pages[i];if(p){e.src=p.src;e.alt=p.alt}else{e.removeAttribute('src');e.alt=''}};
function film(play){const c=B.chapters[chapter()];if(v.dataset.src!==c.video){v.dataset.src=c.video;v.src=c.video;v.setAttribute('aria-label','Video of '+c.name)}if(play)v.play().catch(()=>{})}
function show(){const[l,r]=pair(at),L=book.querySelector(':scope>.l'),R=book.querySelector(':scope>.r');L.hidden=one();put(L,l);put(R,r);book.className=(one()?'one':'')+(l<0||r>=N?' edge':'');
const a=[l,r].filter(i=>i>=0&&i<N).map(i=>i+1);$('#where').textContent=(a[1]?`Pages ${a[0]} and ${a[1]}`:`Page ${a[0]}`)+` of ${N}`;$('#back').disabled=a[0]===1;$('#next').disabled=a.at(-1)===N;list.value=chapter();
if(!stage.hidden&&(v.paused||v.ended))film();for(const i of[r+1,r+2])if(B.pages[i])new Image().src=B.pages[i].src;mark(flow?'s'+(here+1):at+1)}
const mark=h=>{try{history.replaceState(null,'','#'+h)}catch{}};
function go(to){to=Math.max(0,Math.min(N-1,to));if(leaf)leaf.finish();const old=pair(at),now=pair(to),fwd=to>at;at=to;if(old[1]===now[1])return show();
if(still.matches||!book.animate)return show();
const e=document.createElement('div'),f=new Image,b=new Image;e.className='leaf';e.setAttribute('aria-hidden','true');put(f,fwd?old[1]:now[1]);put(b,one()?-1:fwd?now[0]:old[0]);e.append(f,b);show();
/* until the leaf has passed, the page it will land on must stay */
if(!one())put(book.querySelector(fwd?':scope>.l':':scope>.r'),fwd?old[0]:old[1]);else if(!fwd)put(book.querySelector(':scope>.r'),old[1]);
book.append(e);const t=[{transform:'rotateY(0)'},{transform:`rotateY(${one()?-100:-180}deg)`}];leaf=e.animate(fwd?t:t.reverse(),{duration:520,easing:'cubic-bezier(.45,.05,.3,1)'});leaf.onfinish=()=>{e.remove();leaf=null;show()}}
const next=()=>go(one()?at+1:pair(at)[1]+1),back=()=>go(one()?at-1:pair(at)[0]-1);
$('#next').onclick=next;$('#back').onclick=back;list.onchange=()=>{const i=+list.value;if(flow)return jump(i);go(B.chapters[i].page);if(!stage.hidden){v.pause();film(1)}};
const watch=(on,i=chapter())=>{if(flow)strip.children[i].querySelector('h2').after(stage);else $('main').before(stage);stage.hidden=!on;if(on){if(flow)jump(i);film(1);if(!flow)scrollTo(0,0)}else v.pause();
$('#watch').setAttribute('aria-pressed',on);[...strip.children].forEach((s,k)=>s.querySelector('button').setAttribute('aria-pressed',on&&flow&&k===i))};
B.chapters.forEach((c,i)=>{const s=document.createElement('section'),h=document.createElement('h2'),t=document.createElement('span'),b=document.createElement('button');t.textContent=c.name;b.textContent='Watch';b.setAttribute('aria-label','Watch '+c.name);b.setAttribute('aria-pressed',false);b.onclick=()=>watch(b.getAttribute('aria-pressed')!=='true',i);h.append(t,b);s.append(h);
for(const p of c.strip){const m=new Image(p.w,p.h);m.loading='lazy';m.alt=p.alt;m.src=p.src;s.append(m)}strip.append(s)});
const jump=(i,part=0)=>{const s=strip.children[i];scrollTo({top:part?s.offsetTop+part*s.offsetHeight-innerHeight/2:s.offsetTop-$('header').offsetHeight});here=i;list.value=i;mark('s'+(i+1))};
/* the same place in the story, in the other way of reading */
function lay(f,first){if(f===flow)return;const i=chapter(),n=(B.chapters[i+1]?.page??N)-B.chapters[i].page,s=strip.children[i];let part=f?(at-B.chapters[i].page)/n:(scrollY+innerHeight/2-s.offsetTop)/s.offsetHeight;watch(false);if(leaf)leaf.finish();flow=f;here=i;document.body.classList.toggle('long',f);strip.hidden=!f;$('main').hidden=$('footer').hidden=f;$('#flow').setAttribute('aria-pressed',f);$('#paged').setAttribute('aria-pressed',!f);
if(f)jump(i,first||part<=0?0:part);else{at=B.chapters[i].page+Math.max(0,Math.min(n-1,Math.floor(part*n)));scrollTo(0,0);show()}}
$('#flow').onclick=()=>lay(true);$('#paged').onclick=()=>lay(false);$('#watch').onclick=()=>watch(stage.hidden);
addEventListener('scroll',()=>{if(!flow)return;let i=0;[...strip.children].forEach((s,k)=>{if(s.getBoundingClientRect().top<innerHeight/2)i=k});if(i!==here){here=i;list.value=i;mark('s'+(i+1))}},{passive:true});
addEventListener('keydown',e=>{if(flow||e.target.closest('select,video')||e.ctrlKey||e.metaKey||e.altKey)return;const k={ArrowRight:next,PageDown:next,ArrowLeft:back,PageUp:back,Home:()=>go(0),End:()=>go(N-1)}[e.key];if(k){e.preventDefault();k()}});
let x0=null,y0,slid=0;book.addEventListener('touchstart',e=>{x0=e.touches.length===1?e.touches[0].clientX:null;y0=e.touches[0].clientY},{passive:true});
book.addEventListener('touchend',e=>{if(x0===null)return;const t=e.changedTouches[0],d=t.clientX-x0;x0=null;if(Math.abs(d)>40&&Math.abs(d)>1.5*Math.abs(t.clientY-y0)){slid=Date.now();d<0?next():back()}});
book.onclick=e=>{if(Date.now()-slid<500)return;const r=book.getBoundingClientRect();e.clientX>r.left+r.width/2?next():back()};
narrow.addEventListener('change',()=>{if(leaf)leaf.finish();show()});history.scrollRestoration='manual';const h=location.hash.slice(1),to=/^s\d+$/.test(h)?Math.min(B.chapters.length,+h.slice(1)||1)-1:-1;at=to>=0?B.chapters[to].page:Math.max(0,Math.min(N-1,(parseInt(h)||1)-1));show();if(to>=0||!h&&narrow.matches)lay(true,1);
</script></body></html>
"""
