"""Panels -> one clip -> any number of clips joined without re-encoding the picture."""
from __future__ import annotations
from collections.abc import Sequence
import json, os, re, subprocess, time
from fractions import Fraction
from pathlib import Path
import numpy as np, soundfile as sf
from .parallax_animator import TICKS
from .schemas import PanelBlueprint, SegmentManifest
from .voice_engine import RATE, effect, music


def ff(*a) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-y", *map(str, a)], capture_output=True, text=True, encoding="utf8", errors="replace")
    if r.returncode:
        raise RuntimeError("ffmpeg: " + r.stderr[-900:])
    return r.stderr


def probe(path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", str(path)], capture_output=True, text=True, encoding="utf8", errors="replace", check=True)
    d = json.loads(r.stdout)
    o = {"seconds": float(d["format"]["duration"]), "chapters": len(d.get("chapters", []))}
    for s in d["streams"]:
        if s["codec_type"] == "video":
            o |= dict(video=float(s.get("duration", o["seconds"])), frames=int(s.get("nb_frames", 0)), width=s["width"], height=s["height"], fps=float(Fraction(s["r_frame_rate"])), time_base=s["time_base"])
        elif s["codec_type"] == "audio":
            o["audio"] = float(s.get("duration", o["seconds"]))
    return o


def _list(files, path: Path) -> Path:
    path.write_text("".join("file '{}'\n".format(str(Path(f).resolve()).replace("'", r"'\''")) for f in files), encoding="utf8")
    return path


def _swap(tmp: Path, out: Path):
    for i in range(40):  # Windows refuses while the old video is being watched
        try:
            return os.replace(tmp, out)
        except PermissionError:
            if i == 39:
                raise RuntimeError(f"close the program that is using {out.name}, then run `bear resume`") from None
            time.sleep(.5)


COPY = ["-c:v", "copy", "-video_track_timescale", TICKS]
SOUND = ["-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2]
TARGET = -14.0


def loudness(path) -> float:
    """Integrated loudness, EBU R128."""
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", ff("-i", path, "-af", "ebur128", "-f", "null", "-"))[-1])


def mix(panels: list[PanelBlueprint], voices: list[str | None], frames: list[int], fps: int, out: Path, seed: int) -> None:
    """Dialogue in front, music ducks under it, then -14 LUFS."""
    n = round(sum(frames) / fps * 48000)
    dia, fx = np.zeros(n // 2 + RATE * 3, np.float32), np.zeros(n // 2 + RATE * 3, np.float32)
    at = 0
    for p, v, k in zip(panels, voices, frames):
        i = round(at / fps * RATE)
        if v:
            x = sf.read(v, dtype="float32")[0]
            dia[i + int(.12 * RATE):][:len(x)] += x
        e = effect(p.sfx, p.seed)
        fx[i:i + len(e)] += e * .8
        at += k
    d = out.parent
    bgm = music(n / 48000, panels[0].mood, seed)
    for name, x in (("dia", dia), ("fx", fx), ("bgm", bgm)):
        sf.write(d / f"_{name}.wav", x, RATE)
    chain = ("[0]aresample=48000,asplit=2[d][k];[1]aresample=48000[f];[2]aresample=48000,volume=0.55[b];"
             "[b][k]sidechaincompress=threshold=0.03:ratio=9:attack=15:release=350[bd];[d][f][bd]amix=inputs=3:normalize=0,")
    ins = [a for x in ("dia", "fx", "bgm") for a in ("-i", d / f"_{x}.wav")]
    # Mix, measure, then move the level twice with a peak limiter. No compression, so no pumping.
    tmp, raw, gain = out.with_suffix(".tmp.wav"), d / "_raw.wav", 0.0
    ff(*ins, "-filter_complex", chain + f"apad,atrim=end_sample={n},afade=t=in:d=0.03,afade=t=out:st={max(0, n / 48000 - .15):.3f}:d=0.15", "-ac", 2, "-c:a", "pcm_f32le", raw)
    gain = TARGET - loudness(raw)
    for _ in range(2):
        ff("-i", raw, "-af", f"volume={gain:.2f}dB,aresample=192000,alimiter=limit=0.8:level=0:latency=1,aresample=48000,atrim=end_sample={n}", "-c:a", "pcm_s16le", tmp)
        gain += TARGET - loudness(tmp)
    raw.unlink()
    _swap(tmp, out)
    for x in ("dia", "fx", "bgm"):
        (d / f"_{x}.wav").unlink()


def build_segment(segment: int, title: str, panels, videos, voices, frames, w, h, fps, out: Path, checks) -> SegmentManifest:
    out.mkdir(parents=True, exist_ok=True)
    wav, silent, clip = out / "mix.wav", out / "picture.mp4", out / "clip.mp4"
    mix(panels, voices, frames, fps, wav, segment)
    tmp = out / "tmp.mp4"
    ff("-f", "concat", "-safe", 0, "-i", _list(videos, out / "panels.txt"), *COPY, tmp)
    _swap(tmp, silent)
    ff("-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", *COPY, *SOUND, "-metadata", "comment=AI-generated story and voices", "-movflags", "+faststart", tmp)
    _swap(tmp, clip)
    m = SegmentManifest(segment=segment, title=title, video=str(silent), audio=str(wav), frames=sum(frames), fps=fps, width=w, height=h, panels=panels, checks=checks)
    (out / "manifest.json").write_text(m.model_dump_json(indent=1), encoding="utf8")
    return m


def stamp(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _same_clock(video: str) -> None:
    """Clips made by an older Bear count time in other units; joined as they are, they would play at the wrong speed."""
    f = Path(video)
    if probe(f)["time_base"] != f"1/{TICKS}":
        ff("-i", f, *COPY, f.with_suffix(".tmp.mp4"))
        _swap(f.with_suffix(".tmp.mp4"), f)


def stitch(ms: list[SegmentManifest], out: Path, title: str, every: int = 1, units: Sequence[dict] = ()) -> dict:
    """The picture is copied bit for bit. Sound comes from the lossless masters and is encoded once, so it cannot drift.
    One chapter mark for every part, or for every group of up to 6 parts. A new unit (its "first" part) always gets its own mark."""
    every = min(6, max(1, every))
    if not ms:
        raise ValueError("nothing to join")
    if len({(m.width, m.height, m.fps) for m in ms}) > 1:
        raise ValueError("clips have different sizes or speeds and cannot be joined losslessly")
    for m in ms:
        _same_clock(m.video)
    out.parent.mkdir(parents=True, exist_ok=True)
    d = out.parent
    meta, yt, at = [";FFMETADATA1", f"title={title}", "comment=AI-generated story and voices"], [], 0
    marks = []
    begin, since = {u["first"] for u in units}, 0
    for m in ms:
        since = 0 if m.segment in begin else since
        if since % every == 0:
            marks.append((at, m.title))
        since += 1
        at += m.frames
    fps = ms[0].fps
    for i, (a, t) in enumerate(marks):
        b = marks[i + 1][0] if i + 1 < len(marks) else at
        t = t.replace("\\", " ").replace("=", " ").replace(";", " ").replace("#", " ").replace("\n", " ")
        meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(a / fps * 1000)}", f"END={round(b / fps * 1000)}", f"title={t}"]
        yt.append(f"{stamp(a / fps)} {t}")
    (d / "chapters.ffmeta").write_text("\n".join(meta), encoding="utf8")
    (d / "youtube_chapters.txt").write_text("\n".join(yt) + "\n", encoding="utf8")
    tmp = out.with_suffix(".tmp.mp4")
    ff("-f", "concat", "-safe", 0, "-i", _list([m.video for m in ms], d / "clips.txt"), "-f", "concat", "-safe", 0, "-i", _list([m.audio for m in ms], d / "sound.txt"), "-i", d / "chapters.ffmeta",
       "-map", "0:v", "-map", "1:a", "-map_metadata", 2, "-map_chapters", 2, *COPY, *SOUND, "-movflags", "+faststart", tmp)
    _swap(tmp, out)
    p = probe(out)
    return {"file": str(out), "expected": at / fps, "drift_ms": round(abs(p["video"] - p["audio"]) * 1000, 1), **p}
