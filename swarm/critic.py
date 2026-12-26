"""Plain measurements, not opinions. Only a faulty panel is redone."""
from __future__ import annotations
import numpy as np, soundfile as sf
from . import read_image
from .chapter_stitcher import probe
from .schemas import PanelBlueprint


def inspect(p: PanelBlueprint, art: dict, anim: dict, voice: dict, fps: int, absent: set[str]) -> dict:
    bad, info = [], {}
    v = probe(anim["video"])
    if v["frames"] != anim["frames"] or abs(v["fps"] - fps) > .01:
        bad.append(f"timing: {v['frames']} frames, expected {anim['frames']}")
    if anim["luma"] < 12:
        bad.append(f"nearly black ({anim['luma']})")
    if anim["luma"] > 243:
        bad.append(f"nearly white ({anim['luma']})")
    ch = art["layers"].get("ch")
    if ch and p.cast:
        a = read_image(ch)[..., 3]
        info["figure"] = round(float((a > 128).mean()), 3)
        if info["figure"] < .015:
            bad.append("the character is missing from the frame")
        for f in art.get("faces", []):
            cx, cy = (f[0] + f[2]) / 2, (f[1] + f[3]) / 2
            if not (.04 < cx < .96 and .03 < cy < .97):
                bad.append("a face is outside the frame")
    b = anim.get("bubble") or {}
    if b and not b["inside"]:
        bad.append("speech bubble leaves the frame")
    if voice.get("path"):
        x, r = sf.read(voice["path"], dtype="float32")
        info["voice_seconds"] = round(len(x) / r, 2)
        if len(x) / r + .12 > anim["frames"] / fps + .02:
            bad.append("the voice is longer than its panel")
        if np.sqrt((x ** 2).mean()) < .01:
            bad.append("silent voice")
        if len(x) / r > 1.2 + .75 * max(1, len(p.line.split())):
            bad.append("the voice is far too long for its line")
    if gone := {c.id for c in p.cast} & absent:
        bad.append(f"continuity: {', '.join(gone)} cannot be here")
    # Faces from toon3d are the same 3D model every time. For image models no identity check is built yet, so say so.
    info["identity"] = {"toon3d": "same model file", "painted": "painted over the same 3D model"}.get(art.get("backend"), "not checked")
    return {"panel": p.index, "ok": not bad, "problems": bad, **info}
