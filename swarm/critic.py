"""Plain measurements, not opinions. Each fault names the task that has to be redone, so only that is redone."""
from __future__ import annotations
import cv2, numpy as np, soundfile as sf
from . import read_image
from .chapter_stitcher import probe
from .schemas import PanelBlueprint


def blank(im: np.ndarray) -> str:
    """A failed painting is one flat colour, or almost nothing but flat areas. Night panels keep far more ink than that."""
    g = cv2.resize(cv2.cvtColor(im[..., :3], cv2.COLOR_BGR2GRAY), (256, 144), interpolation=cv2.INTER_AREA).astype(np.float32)
    flat = (g.reshape(9, 16, 16, 16).swapaxes(1, 2).std(axis=(2, 3)) < 1.2).mean()
    if g.mean() < 6 or g.mean() > 248 or g.std() < 5 or flat > .9:
        return f"the picture is blank: nearly {'black' if g.mean() < 128 else 'white'}, {flat:.0%} of it is flat"
    return ""


def covered(box, face) -> float:
    """The part of a face that lies under the bubble."""
    x = max(0, min(box[2], face[2]) - max(box[0], face[0])) * max(0, min(box[3], face[3]) - max(box[1], face[1]))
    return x / max(1e-6, (face[2] - face[0]) * (face[3] - face[1]))


def inspect(p: PanelBlueprint, art: dict, anim: dict, voice: dict, fps: int, absent: set[str]) -> dict:
    bad: list = []
    info: dict = {}  # (what to redo, what is wrong)
    try:
        v = probe(anim["video"])
        if v["frames"] != anim["frames"] or abs(v["fps"] - fps) > .01:
            bad.append(("move", f"timing: {v['frames']} frames at {v['fps']:g}, expected {anim['frames']} at {fps}"))
    except Exception:
        bad.append(("move", "the clip cannot be opened"))
    try:
        if fault := blank(read_image(anim.get("clean") or art["picture"])):
            bad.append(("art", fault))
    except (OSError, ValueError):
        bad.append(("art", "the picture is broken (black)"))
    faces = anim.get("faces") or []
    seen = [f for f in faces if 0 < (f[0] + f[2]) / 2 < 1 and 0 < (f[1] + f[3]) / 2 < 1]
    if art.get("faces") is None:
        info["faces"] = "not checked"
    else:
        info["faces"], n = len(seen), len(p.cast)
        least = {"medium": n, "close": min(1, n), "over_shoulder": min(1, n)}.get(p.framing, 0)
        if len(seen) < least or len(seen) > n:
            bad.append(("art", f"{len(seen)} faces are visible, the story has {n} here"))
    if b := anim.get("bubble"):
        if not b["inside"]:
            bad.append(("move", "the speech bubble leaves the frame"))
        if any(covered(b["box"], f) > .2 for f in seen):
            bad.append(("move", "the speech bubble hides somebody"))
    if voice.get("path"):
        x, r = sf.read(voice["path"], dtype="float32")
        sec = info["voice_seconds"] = round(len(x) / r, 2)
        if len(x) / r + .12 > anim["frames"] / fps + .02:
            bad.append(("move", "the sound is longer than its panel"))
        if not len(x) or np.sqrt((x ** 2).mean()) < .01:
            bad.append(("voice", "silent voice"))
        if sec > 1.2 + .75 * max(1, len(p.line.split())):
            bad.append(("voice", "the voice is far too long for its line"))
    elif p.line:
        bad.append(("voice", "the line has no voice"))
    if gone := {c.id for c in p.cast} & absent:
        bad.append(("", f"continuity: {', '.join(sorted(gone))} cannot be here"))
    return {"panel": p.index, "ok": not bad, "problems": [t for _, t in bad], "redo": sorted({k for k, _ in bad if k}), **info}
