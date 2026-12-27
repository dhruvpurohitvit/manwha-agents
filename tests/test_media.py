import subprocess, sys
import cv2, numpy as np, pytest, soundfile as sf
from PIL import Image, ImageDraw
from swarm import ROOT, parallax_animator as A, write_image
from swarm.blackboard import Blackboard
from swarm.chapter_stitcher import build_segment, ff, loudness, probe, stitch
from swarm.critic import inspect
from swarm.schemas import PanelBlueprint, SegmentManifest


def P(i=0, framing="medium", seconds=1, **a):
    return PanelBlueprint(index=i, seconds=seconds, framing=framing, **a)


def fake_bubble(text, w, h, picture, faces, who, delivery, seed):
    """Stand-in for swarm/lettering.py, which has its own tests: a white box, top left."""
    assert picture.shape == (h, w, 3) and all(len(f) == 4 for f in faces)
    im = Image.new("RGBA", (w, h))
    ImageDraw.Draw(im).rectangle([w * .05, h * .05, w * .4, h * .2], fill="white")
    return im, {"box": [.05, .05, .4, .2], "inside": True}


@pytest.fixture(autouse=True)
def letters(monkeypatch):
    monkeypatch.setattr(A, "bubble", fake_bubble)
    monkeypatch.setattr(A, "sound_word", lambda word, w, h, at, seed: Image.new("RGBA", (w, h)))


@pytest.fixture
def art(tmp_path):
    """A drawn person in front of a striped wall, in a folder with a non-English name."""
    d = tmp_path / "flåt"
    d.mkdir()
    im = np.full((360, 640, 3), (120, 90, 60), np.uint8)
    im[:, ::40] = im[250:] = (40, 60, 50)
    cv2.ellipse(im, (320, 330), (90, 150), 0, 0, 360, (40, 40, 190), -1)
    cv2.circle(im, (320, 130), 60, (160, 190, 230), -1)
    write_image(d / "panel.png", im)
    cv2.circle(im, (320, 155), 12, (0, 0, 60), -1)
    write_image(d / "talk.png", im)
    return {"picture": str(d / "panel.png"), "faces": [[.4, .2, .6, .55]], "talk": str(d / "talk.png"), "blink": None}


def has_gl() -> bool:
    try:
        import moderngl
        moderngl.create_context(standalone=True, require=330, **({"backend": "egl"} if sys.platform.startswith("linux") else {})).release()
        return True
    except Exception:
        return False


@pytest.mark.parametrize("draw", ["shader", "opencv"])
def test_a_shot_moves_talks_and_is_lettered(art, tmp_path, monkeypatch, draw):
    if draw == "shader" and not has_gl():
        pytest.skip("no OpenGL 3.3 here")
    monkeypatch.setenv("BEAR_DRAW", draw)
    p = P(line="Hello there", speaker="jin", cast=[{"id": "jin"}], camera="pan_left")
    for i in range(3):  # each shot opens a new context; an earlier one must not break it
        r = A.animate(p, art, tmp_path / f"{i}.mp4", 480, 270, 30, 30, .3 * np.sin(np.arange(20000) * .06))
        still, clean = cv2.imread(r["still"]).astype(int), cv2.imread(r["clean"]).astype(int)
        assert (r["drawn_by"] == "OpenCV") == (draw == "opencv")
        assert still[20:45, 35:180].min() > 235 and clean[20:45, 35:180].max() < 200  # all of the bubble, and none of it
        assert abs(still[150:] - clean[150:]).mean() < 3
    v = probe(r["video"])
    assert (v["frames"], v["fps"], v["time_base"]) == (30, 30, "1/60000")
    ff("-i", r["video"], tmp_path / "f%02d.png")
    a, b = (cv2.imread(str(tmp_path / f"f{i:02d}.png")).astype(int) for i in (8, 30))
    assert abs(a[150:] - b[150:]).mean() > 3
    assert len(r["faces"]) == 1 and .3 < r["faces"][0][0] < .5


def test_without_any_model_the_shot_is_still_made(art, tmp_path, monkeypatch):
    for m in ("DEPTH", "MATTE", "FILL"):
        monkeypatch.setattr(A, m, tmp_path / "none")
    r = A.animate(P(cast=[{"id": "a"}, {"id": "b"}]), art | {"faces": [None, art["faces"][0]]}, tmp_path / "o.mp4", 270, 480, 60, 30)
    assert not r["figure"] and len(r["faces"]) == 1 and probe(r["video"])["fps"] == 60


def test_layers_are_made_once_and_the_figure_is_cut_out(art, monkeypatch):
    if not A.MATTE.is_file():
        pytest.skip("matte model not downloaded")
    l = A.layers(art["picture"])
    assert l["matte"][300, 320] > 230 and l["matte"][60, 60] < 20
    assert abs(l["back"][300, 320].astype(int) - (40, 40, 190)).max() > 60  # the figure is gone from the background
    monkeypatch.setattr(A, "_run", lambda *a: pytest.fail("asked a model again"))
    A.layers(art["picture"])


@pytest.mark.parametrize("kind", ["dolly_in", "dolly_out", "pan_left", "pan_right", "whip_pan", "dutch_tilt", "impact_shake"])
@pytest.mark.parametrize("h_w", [9 / 16, 16 / 9])
def test_the_edge_of_the_picture_never_shows(kind, h_w):
    tl, half, ks = A.timeline(P(camera=kind, seconds=3), 90, 30), (.5, .5 * h_w), (.32, .9)
    z = A.least_zoom(tl, half, h_w, ks)
    corners = np.array([[x / 2, y * h_w / 2] for x in (-1, 1) for y in (-1, 1)])
    assert z < 1.4 and all((np.abs(A.source(corners, f, k, z)) <= np.array(half) + 1e-6).all() for f in tl for k in ks)


def test_a_busy_card_falls_back_to_the_processor(art, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "MATTE", tmp_path / "none")
    monkeypatch.setattr(A, "codec", lambda: ("-c:v", "h264_nvenc", "-gpu", "99"))
    r = A.animate(P(), art, tmp_path / "o.mp4", 320, 180, 30, 10)
    assert r["encoder"] == "libx264" and probe(r["video"])["frames"] == 10


def test_speed_report():
    r = A.speed(320, 180, 30)
    assert r["draw_ms"] > 0 and r["encode_ms"] > 0 and r["device"] and r["encoder"] in ("libx264", "h264_nvenc")


def clip(path, fps, n, codec=A.X264, size="160x90"):
    ff("-f", "lavfi", "-i", f"testsrc=s={size}:r={fps}", "-frames:v", n, *A.video_args(fps, codec), path)
    return path


@pytest.mark.parametrize("fps", [30])
def test_thirty_minutes_without_drift(tmp_path, fps):
    n = 91 * fps // 2 + 1  # an odd length, so rounding errors would add up
    sf.write(tmp_path / "v.wav", .3 * np.sin(np.arange(24000 * 2) * .06), 24000)
    m = build_segment(1, "Part; one=#", [P(line="hello")], [clip(tmp_path / "p.mp4", fps, n)], [str(tmp_path / "v.wav")], [n], 160, 90, fps, tmp_path / "c", [])
    assert abs(loudness(m.audio) + 14) < .6
    r = stitch([m] * 40, tmp_path / "ep.mp4", "Test")
    assert r["seconds"] > 1800 and r["frames"] == n * 40 and r["chapters"] == 40 and r["time_base"] == "1/60000"
    assert abs(r["video"] - r["expected"]) < .002 and r["drift_ms"] < 30
    assert (tmp_path / "youtube_chapters.txt").read_text().startswith("0:00 Part")


def made(tmp_path, i, video, fps, n):
    sf.write(tmp_path / f"{i}.wav", np.zeros((n * 48000 // fps, 2)), 48000)
    return SegmentManifest(segment=i, title=f"Part {i}", video=str(video), audio=str(tmp_path / f"{i}.wav"), frames=n, fps=fps, width=160, height=90, panels=[])


def test_an_arc_has_a_mark_for_every_unit_of_six_parts(tmp_path):
    v = clip(tmp_path / "v.mp4", 30, 45)
    ms = [made(tmp_path, i, v, 30, 45) for i in range(1, 34)]
    assert stitch(ms, tmp_path / "a.mp4", "Arc", every=6)["chapters"] == 6
    assert stitch(ms, tmp_path / "a.mp4", "Arc", every=99)["chapters"] == 6
    assert stitch(ms, tmp_path / "a.mp4", "Arc")["chapters"] == 33
    assert stitch(ms, tmp_path / "a.mp4", "Arc", every=6, units=[{"first": 1}, {"first": 3}, {"first": 4}])["chapters"] == 1 + 1 + 5


def test_clips_from_two_encoders_and_an_older_bear_still_join(tmp_path):
    a, b, old = clip(tmp_path / "a.mp4", 24, 30), clip(tmp_path / "b.mp4", 24, 30, ["-c:v", "libx264", "-preset", "slow", "-crf", "30", "-refs", "4"]), tmp_path / "old.mp4"
    ff("-f", "lavfi", "-i", "testsrc=s=160x90:r=24", "-frames:v", 30, "-pix_fmt", "yuv420p", "-video_track_timescale", 90000, old)
    r = stitch([made(tmp_path, i, v, 24, 30) for i, v in enumerate((old, a, b, old))], tmp_path / "e.mp4", "Mixed")
    assert r["frames"] == 120 and abs(r["video"] - 5) < .01
    bad = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "e.mp4"), "-f", "null", "-"], capture_output=True, text=True)
    assert not bad.stderr
    def frames(v):  # one checksum for each decoded frame
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(v), "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, text=True).stdout
        return [x.split(",")[-1].strip() for x in out.splitlines() if x[0] != "#"]
    assert frames(tmp_path / "e.mp4") == frames(old) + frames(a) + frames(b) + frames(old)


def test_critic_names_what_to_redo(tmp_path):
    v, x = clip(tmp_path / "v.mp4", 30, 30), 24000
    sf.write(tmp_path / "long.wav", .3 * np.sin(np.arange(x * 3) * .06), x)
    sf.write(tmp_path / "ok.wav", .3 * np.sin(np.arange(x // 2) * .06), x)
    noise = np.random.default_rng(1).integers(0, 255, (90, 160, 3), np.uint8)
    night = noise // 9
    night[:, :70] = 0  # half of a night panel may be plain black
    for name, im in (("good", noise), ("night", night), ("black", noise * 0), ("grey", noise * 0 + 120)):
        write_image(tmp_path / f"{name}.png", im)
    (tmp_path / "torn.png").write_bytes(b"x")
    p, face = P(line="Hi", cast=[{"id": "min"}], speaker="min"), [.4, .3, .6, .7]

    def look(pic="good", faces=(face,), box=(0, 0, .3, .2), voice="ok", frames=30, absent=(), **a):
        anim = {"video": str(v), "frames": frames, "clean": str(tmp_path / f"{pic}.png"), "faces": list(faces), "bubble": {"box": box, "inside": True} | a}
        r = inspect(p, {"faces": list(faces)}, anim, {"path": voice and str(tmp_path / f"{voice}.wav")}, 30, set(absent))
        return r["redo"] if r["problems"] else "fine"
    assert look() == look("night") == "fine"
    assert look("black") == look("grey") == look("torn") == look(faces=()) == look(faces=(face, face)) == look(faces=([1.1, .3, 1.3, .6],)) == ["art"]
    assert look(box=(.4, .3, .7, .6)) == look(inside=False) == look(frames=31) == ["move"]
    assert look(voice="long") == ["move", "voice"] and look(voice=None) == ["voice"] and look(absent=["min"]) == []


RUN = """import sys,dataclasses
sys.path.insert(0,sys.argv[2])
import swarm.swarm_runner as r, numpy as np
from PIL import Image
from swarm import parallax_animator as A, write_image
from swarm.hardware_profiler import probe
A.MATTE=A.DEPTH=A.FILL=A.MODELS/'none'
A.bubble=lambda text,w,h,*a:(Image.new('RGBA',(w,h)),{'box':[0,0,.1,.1],'inside':True})
A.sound_word=lambda word,w,h,at,seed:Image.new('RGBA',(w,h))
def draw(self,p,w,h,out,**a):
    out.mkdir(parents=True,exist_ok=True)
    write_image(out/'panel.png',np.random.default_rng(p.seed).integers(0,255,(h,w,3),np.uint8))
    return {'picture':str(out/'panel.png'),'faces':[[.4,.4,.6,.6] for _ in p.cast],'talk':None,'blink':None}
r.visual.Artist.draw=draw
r.speak=lambda *a:(.3*np.sin(np.arange(24000)*.06).astype('f4'),'test')
p=dataclasses.replace(probe('TIER_CPU'),llm='none',fps=30)
s=r.Swarm(sys.argv[1],p,(320,180),say=lambda x:print(x,flush=True))
s.lore.load_bible(sys.argv[2]+'/config/series_bible.yaml')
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
    assert b.counts() == {"done": 35} and not (tmp_path / "s/work/s0001").exists()  # panel files are cleared once the clip is joined
