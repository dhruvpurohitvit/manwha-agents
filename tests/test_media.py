import subprocess, sys, time
import cv2, numpy as np, pytest, soundfile as sf
from swarm import ROOT
from swarm.blackboard import Blackboard
from swarm.chapter_stitcher import build_segment, ff, loudness, probe, stitch
from swarm.critic import inspect
from swarm.lettering import bubble
from swarm.schemas import PanelBlueprint


def P(i, **a):
    return PanelBlueprint(index=i, seconds=1, framing="wide", **a)


def test_thirty_minutes_without_drift(tmp_path):
    clip, wav = tmp_path / "p.mp4", tmp_path / "v.wav"
    ff("-f", "lavfi", "-i", "testsrc=s=160x90:r=24:d=45.2083", "-frames:v", 1085, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-bf", 0, "-g", 24, "-video_track_timescale", 90000, clip)
    sf.write(wav, .3 * np.sin(np.arange(24000 * 2) * .06), 24000)
    m = build_segment(1, "Part; one=#", [P(0, line="hello")], [clip], [str(wav)], [1085], 160, 90, 24, tmp_path / "c", [])
    assert abs(loudness(m.audio) + 14) < .6
    r = stitch([m] * 40, tmp_path / "ep.mp4", "Test")
    assert r["seconds"] > 1800 and r["frames"] == 1085 * 40 and r["chapters"] == 40
    assert abs(r["video"] - r["expected"]) < .05 and r["drift_ms"] < 50
    assert (tmp_path / "youtube_chapters.txt").read_text().startswith("0:00 Part")


def test_critic_finds_faults(tmp_path):
    v = tmp_path / "v.mp4"
    ff("-f", "lavfi", "-i", "color=black:s=160x90:r=24:d=1", "-pix_fmt", "yuv420p", v)
    sf.write(tmp_path / "a.wav", .3 * np.sin(np.arange(24000 * 3) * .06), 24000)
    cv2.imwrite(str(tmp_path / "ch.png"), np.zeros((90, 160, 4), np.uint8))
    p = P(0, line="Hi", cast=[{"id": "min"}], speaker="min")
    r = inspect(p, {"layers": {"ch": str(tmp_path / "ch.png")}, "backend": "comfyui"}, {"video": str(v), "frames": 24, "luma": 0}, {"path": str(tmp_path / "a.wav")}, 24, {"min"})
    t = " ".join(r["problems"])
    assert not r["ok"] and all(x in t for x in ("black", "missing", "longer", "continuity")) and r["identity"] == "not checked"


@pytest.mark.parametrize("w,h", [(1280, 720), (720, 1280)])
def test_bubble_avoids_the_face(w, h):
    a, face = np.zeros((h, w), np.float32), [.35, .2, .65, .6]
    a[int(h * .2):, int(w * .3):int(w * .7)] = 255
    _, i = bubble("I told you never to come back here, Jin.", "min", w, h, a, [face], 0, False, 1)
    x0, y0, x1, y1 = i["box"]
    cover = max(0, min(x1, face[2]) - max(x0, face[0])) * max(0, min(y1, face[3]) - max(y0, face[1])) / ((face[2] - face[0]) * (face[3] - face[1]))
    assert i["inside"] and cover < .1


RUN = """import sys,dataclasses
sys.path.insert(0,sys.argv[2])
import swarm.swarm_runner as r, numpy as np
from swarm.hardware_profiler import probe
r.speak=lambda t,v,s=0:(.3*np.sin(np.arange(24000)*.06).astype('f4'),'test')
p=dataclasses.replace(probe('TIER_CPU'),llm='none',fps=12)
s=r.Swarm(sys.argv[1],p,(320,180),say=lambda x:print(x,flush=True))
s.lore.load_bible(sys.argv[2]+'/config/series_bible.yaml')
s.b.ttl=2
s.request(1,'test',8)
print('OK' if s.run() else 'FAILED',s.episode('T')['seconds'])"""


def test_killed_half_way_then_resumed(tmp_path):
    a = [sys.executable, "-c", RUN, str(tmp_path / "s"), str(ROOT)]
    p, n = subprocess.Popen(a, stdout=subprocess.PIPE, text=True), 0
    for line in p.stdout:
        n += "Animator" in line
        if n == 2:
            p.kill()
            break
    p.wait()
    b = Blackboard(tmp_path / "s/board.db")
    done = {k: t for k, t in b.con.execute("SELECT key,started FROM tasks WHERE status='done'")}
    assert 5 < len(done) < 35 and b.counts().get("ready", 0) + b.counts().get("leased", 0) > 3
    r = subprocess.run(a, capture_output=True, text=True, timeout=240)
    assert "OK" in r.stdout, r.stdout + r.stderr
    after = dict(tuple(x) for x in b.con.execute("SELECT key,started FROM tasks"))
    assert all(after[k] == t for k, t in done.items())  # nothing finished was done again
    assert b.counts() == {"done": 35} and (tmp_path / "s/clips/s0001/strip.jpg").is_file()
