"""Builds a real episode of 30 minutes or more, kills it on the way, continues, joins it and measures the result.

    python tests/long_run.py --pictures FOLDER --out FOLDER [--minutes 30] [--fps 30] [--size 1280x720] [--workers 3]

FOLDER holds painted panels (*.png), and may hold faces.json: {"name": [[x0,y0,x1,y1], ...]}.
Every shot is drawn, voiced and encoded for real. The pictures repeat, with another camera, line and seed each time.
"""
from __future__ import annotations
import argparse, hashlib, json, os, signal, subprocess, sys, threading, time
from concurrent.futures import ProcessPoolExecutor
from itertools import count
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np, psutil, soundfile as sf
from swarm.chapter_stitcher import build_segment, probe, stitch
from swarm.parallax_animator import TICKS, animate
from swarm.schemas import PanelBlueprint, SegmentManifest
from swarm.voice_engine import Registry, save, speak

PARTS, PANELS = 33, 13
CAMERAS = ["dolly_in", "pan_left", "dutch_tilt", "dolly_out", "whip_pan", "pan_right", "impact_shake"]
LINES = [("deep_lead", "You had one chance to walk away from this, and you threw it in the river."), ("soft_female", "I kept every letter you never sent me."), ("narrator", "The rain did not stop for eleven days."),
         ("deep_lead", "Nobody opens that door. Not even for me."), ("soft_female", "Then why is your name written on the other side?"), ("narrator", "Two streets away, a phone began to ring."),
         ("deep_lead", "Run. When the lights go out, do not look back."), ("soft_female", "He was here an hour ago. The cup is still warm."), ("narrator", "By morning, only one of them would remember.")]


def voices(out: Path) -> list[tuple[str, str, str]]:
    """Real speech, made once."""
    (out / "voice").mkdir(parents=True, exist_ok=True)
    got = []
    for i, (who, line) in enumerate(LINES):
        f = out / f"voice/{i}.wav"
        if not f.is_file():
            save(f.with_suffix(".tmp.wav"), speak(line, Registry().get(who), i)[0])
            f.with_suffix(".tmp.wav").replace(f)
        got.append((who, line, str(f)))
    return got


def shot(a: tuple) -> dict:
    """One panel. A finished one is never drawn again."""
    out, pics, k, w, h, fps, shader = a
    cv2.setNumThreads(1)
    part, i = divmod(k, PANELS)
    f = out / f"work/{part + 1:04d}/{i:02d}.mp4"
    pic, (who, line, wav), rng = Path(pics[k % len(pics)]), voices(out)[(k * 5) % len(LINES)], np.random.default_rng(k)
    faces = json.loads((pic.parent / "faces.json").read_text()).get(pic.stem, []) if (pic.parent / "faces.json").is_file() else []
    spoken, cast = k % 4 != 3, [{"id": n, "emotion": "determined"} for n in "ab"[:len(faces)]]
    x = np.pad(sf.read(wav, dtype="float32")[0], (2880, 0)) if spoken else None
    frames = round(max(4.4 + rng.uniform(0, .6), len(x) / 24000 + .4 if spoken else 0) * fps)
    p = PanelBlueprint(index=i, seconds=4.4, framing="close" if len(faces) == 1 and faces[0][2] - faces[0][0] > .15 else "wide", camera=CAMERAS[k % len(CAMERAS)], cast=cast, line=line if spoken else "",
                       speaker=("narrator" if who == "narrator" or not cast else "a") if spoken else None, delivery="narration" if who == "narrator" or not cast else "speech",
                       sfx=["none", "whoosh", "none", "heartbeat", "none", "impact"][k % 6], noise="" if k % 6 != 5 else "THUD", seed=k)
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        os.environ["BEAR_DRAW"] = "shader" if shader and k % shader == 0 else ""
        animate(p, {"picture": str(pic), "faces": faces, "talk": None, "blink": None}, f, w, h, fps, frames, x, fade="in" if i == 0 else "out" if i == PANELS - 1 else "")
    return {"panel": p.model_dump(), "video": str(f), "voice": wav if spoken else None, "frames": frames}


def build(a) -> None:
    """Can be stopped at any moment and started again."""
    pics, (w, h), voice = sorted(str(f) for f in Path(a.pictures).glob("*.png") if "open" not in f.stem), a.size, voices(a.out)
    assert pics and voice, "no pictures"
    with ProcessPoolExecutor(a.workers) as pool:
        frames = 0
        for part in count():
            if part >= PARTS and frames >= a.minutes * 60 * a.fps:
                break
            f = a.out / f"clips/s{part + 1:04d}/manifest.json"
            if f.is_file():
                m = SegmentManifest.model_validate_json(f.read_text(encoding="utf8"))
            else:
                s = list(pool.map(shot, [(a.out, pics, part * PANELS + i, w, h, a.fps, a.shader) for i in range(PANELS)]))
                m = build_segment(part + 1, f"Part {part + 1}", [PanelBlueprint(**x["panel"]) for x in s], [x["video"] for x in s], [x["voice"] for x in s], [x["frames"] for x in s], w, h, a.fps, f.parent, [])
                (f.parent / "clip.mp4").unlink()  # disk space: the episode is joined from picture.mp4 and mix.wav
                for x in (a.out / f"work/{part + 1:04d}").iterdir():
                    x.unlink()
            frames += m.frames
            print(f"part {part + 1} {frames / a.fps / 60:.1f} min", flush=True)


class Memory(threading.Thread):
    """Highest memory of a program and everything it started."""

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.p, self.peak, self.on = psutil.Process(pid), 0, True
        self.start()

    def run(self):
        while self.on:
            total = 0
            try:
                for q in [self.p, *self.p.children(recursive=True)]:
                    try:
                        total += q.memory_info().rss
                    except psutil.Error:
                        pass
            except psutil.Error:
                return
            self.peak = max(self.peak, total)
            time.sleep(.2)

    def stop(self) -> int:
        self.on = False
        return self.peak >> 20


def killed(cmd: list[str], when) -> None:
    """Start a program of our own, then end it and its children as hard as a power cut."""
    p = subprocess.Popen(cmd, start_new_session=True)
    while p.poll() is None and not when():
        time.sleep(.1)
    assert p.poll() is None, "it finished before it could be killed"
    if hasattr(os, "killpg"):
        os.killpg(p.pid, signal.SIGKILL)
    else:
        [q.kill() for q in [*psutil.Process(p.pid).children(recursive=True), p]]
    p.wait()


def packets(path) -> list[str]:
    """A fingerprint of every coded picture. The settings in front of them (SPS, PPS, SEI) are left out: joining repeats those."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-c", "copy", "-bsf:v", "filter_units=remove_types=6-9", "-f", "framehash", "-hash", "md5", "-"], capture_output=True, text=True, check=True)
    return [x.rsplit(",", 1)[1].strip() for x in r.stdout.splitlines() if x and x[0] != "#"]


def lag_ms(film: Path, wav: str, at: float, inside: float) -> float:
    """How late the film's sound is against the part's own sound, measured on the waveform."""
    a, b = (np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.6f}", "-i", str(f), "-t", "6", "-map", "0:a", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32) for f, t in ((film, at + inside), (wav, inside)))
    n = min(len(a), len(b))
    x = np.fft.irfft(np.fft.rfft(a[:n], 2 * n) * np.conj(np.fft.rfft(b[:n], 2 * n)))
    i = int(np.argmax(x))
    return round((i if i < n else i - 2 * n) / 48, 3)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pictures", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--fps", type=int, default=30, choices=(30, 60))
    ap.add_argument("--size", type=lambda s: tuple(map(int, s.split("x"))), default=(1280, 720))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--shader", type=int, default=0, help="force the shader for every n-th shot, also without a graphics card")
    ap.add_argument("--stage", choices=("build", "join"))
    a = ap.parse_args()
    a.out = a.out.resolve()
    film = a.out / "episode.mp4"
    load = lambda: [SegmentManifest.model_validate_json(f.read_text(encoding="utf8")) for f in sorted((a.out / "clips").glob("s*/manifest.json"))]
    if a.stage == "build":
        return build(a)
    if a.stage == "join":
        print(json.dumps(stitch(load(), film, "Long run", every=6)))
        return
    a.out.mkdir(parents=True, exist_ok=True)
    me, t = [sys.executable, __file__, *sys.argv[1:], "--stage"], time.time()
    parts = lambda: {f: f.stat().st_mtime_ns for f in (a.out / "clips").glob("s*/*") if (f.parent / "manifest.json").is_file()}
    start = len(load())
    killed([*me, "build"], lambda: len(load()) >= start + 2 and any((a.out / f"work/{len(load()) + 1:04d}").glob("*.jpg")))
    before = parts()
    p = subprocess.Popen([*me, "build"])
    mem = Memory(p.pid)
    assert p.wait() == 0
    build_mb, now = mem.stop(), parts()
    assert all(now[f] == x for f, x in before.items()), "finished parts were built again"
    built, ms = time.time() - t, load()
    frames, fps = sum(m.frames for m in ms), a.fps

    killed([*me, "join"], lambda: film.with_suffix(".tmp.mp4").is_file() and film.with_suffix(".tmp.mp4").stat().st_size > 2 ** 20)
    assert not film.exists(), "a half-joined film looks finished"
    t = time.time()
    p = subprocess.Popen([*me, "join"], stdout=subprocess.PIPE, text=True)
    mem = Memory(p.pid)
    r = json.loads(p.communicate()[0])
    join_mb, joined = mem.stop(), time.time() - t

    want = sum((packets(m.video) for m in ms), [])
    same = packets(film) == want
    q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts,flags", "-of", "csv=p=0", str(film)], capture_output=True, text=True, check=True).stdout.split()
    pts, keys = [int(x.split(",")[0]) for x in q], [i for i, x in enumerate(q) if "K" in x.split(",")[1]]
    late = max(abs(x - i * TICKS // fps) for i, x in enumerate(pts)) / TICKS * 1000
    ch = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(film)], capture_output=True, text=True, check=True).stdout)["chapters"]
    starts = np.cumsum([0] + [m.frames for m in ms]) / fps
    marks = max(abs(float(c["start_time"]) - starts[i * 6]) for i, c in enumerate(ch)) * 1000
    sound = {name: lag_ms(film, ms[i].audio, starts[i], 10) for name, i in (("start", 0), ("middle", len(ms) // 2), ("end", len(ms) - 1))}
    d = subprocess.run(["ffmpeg", "-v", "error", "-stats", "-i", str(film), "-f", "null", "-"], capture_output=True, text=True)
    lines = [x.strip() for x in d.stderr.replace("\r", "\n").splitlines() if x.strip()]
    decoded, faults = int(next(x for x in reversed(lines) if x.startswith("frame="))[6:].split()[0]), [x for x in lines if not x.startswith("frame=")]
    out = {"minutes": round(r["seconds"] / 60, 2), "parts": len(ms), "shots": len(ms) * PANELS, "size": "%dx%d" % a.size, "fps": fps, "gigabytes": round(film.stat().st_size / 2 ** 30, 2),
           "frames": {"expected": frames, "in file": r["frames"], "decoded": decoded}, "decode_errors": faults[:5], "picture_copied_bit_for_bit": same, "latest_frame_ms": round(late, 3),
           "sound_late_ms": sound, "stream_length_difference_ms": r["drift_ms"], "chapter_marks": len(ch), "chapter_mark_error_ms": round(marks, 3), "longest_gop": max(np.diff([*keys, len(pts)]).tolist()),
           "resumed_after_kill": {"build": f"{len(before) and len({f.parent for f in before})} finished parts kept", "join": "no half film left"},
           "peak_memory_mb": {"build": build_mb, "join": join_mb}, "seconds": {"build": round(built), "join": round(joined, 1)}, "note": "pictures repeat"}
    good = r["seconds"] >= a.minutes * 60 and frames == r["frames"] == decoded and not faults and same and late < 1 and all(abs(x) < 20 for x in sound.values()) and r["drift_ms"] < 50 and len(ch) == -(-len(ms) // 6) and marks < 2 and out["longest_gop"] <= fps
    out["passed"] = bool(good)
    print(json.dumps(out, indent=1))
    (a.out / "report.json").write_text(json.dumps(out, indent=1), encoding="utf8")
    sys.exit(not good)


if __name__ == "__main__":
    main()
