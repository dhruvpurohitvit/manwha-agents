import json, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import cv2, numpy as np, pytest, soundfile as sf
from PIL import Image
from swarm import MODELS, ROOT, read_image, write_image
from swarm.blackboard import Blackboard
from swarm.chapter_stitcher import build_segment, ff, loudness, probe, stitch
from swarm.critic import inspect
from swarm.lettering import bubble, strip
from swarm.parallax_animator import animate, split_flat
from swarm.schemas import PanelBlueprint
from swarm.visual import ComfyUI


def P(i, **a):
    return PanelBlueprint(index=i, seconds=1, framing="wide", **a)


@pytest.mark.parametrize("w,h", [(1280, 720), (720, 1280), (320, 180)])
def test_longest_line_still_fits(w, h):
    text = ("Donaudampfschifffahrt is not what I wanted to hear from you tonight, because I came back only for the truth you owe me and nothing else at all.")[:140]
    for who in ("min", "narrator"):
        assert bubble(text, who, w, h, np.zeros((h, w), np.float32), [], -1, True, 1)[1]["inside"]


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
r.speak=lambda *a:(.3*np.sin(np.arange(24000)*.06).astype('f4'),'test')
p=dataclasses.replace(probe('TIER_CPU'),llm='none',fps=12)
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
    assert b.counts() == {"done": 35} and (tmp_path / "s/clips/s0001/strip.jpg").is_file()
    assert not (tmp_path / "s/work/s0001").exists()  # panel files are cleared once the clip is joined


def test_flat_picture_gets_depth(tmp_path):
    if not (MODELS / "depth/model_quantized.onnx").is_file():
        pytest.skip("depth model not downloaded")
    im = np.full((360, 640, 3), (200, 150, 90), np.uint8)
    im[230:] = (60, 90, 70)
    cv2.ellipse(im, (320, 250), (70, 130), 0, 0, 360, (40, 40, 190), -1)
    cv2.circle(im, (320, 110), 55, (160, 190, 230), -1)
    write_image(tmp_path / "flåt.png", im)
    l = split_flat(tmp_path / "flåt.png", tmp_path)
    a = l["ch"][..., 3]
    assert l["bg"].shape == (360, 640, 4) and a[250, 320] > .9 and a[40, 40] < .1
    r = animate(P(0, line="Hello there"), {"layers": {"flat": str(tmp_path / "flåt.png")}}, tmp_path / "o.mp4", 480, 270, 12, 12)
    assert probe(r["video"])["frames"] == 12 and read_image(r["still"]).shape == (270, 480, 3)


def test_comfyui_client(tmp_path, monkeypatch):
    seen, png = {}, cv2.imencode(".png", np.zeros((8, 8, 3), np.uint8))[1].tobytes()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def out(self, b):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            seen[self.path] = json.loads(self.rfile.read(int(self.headers["content-length"])))
            self.out(b'{"prompt_id":"7"}')

        def do_GET(self):
            ok = seen["/prompt"]["prompt"]["3"]["inputs"]["seed"] == 1
            self.out(png if self.path.startswith("/view") else json.dumps({"7": {"outputs": {"9": {"images": [{"filename": "a.png"}]}} if ok else {}, "status": {"messages": "out of memory"}}}).encode())
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    c = ComfyUI(f"http://127.0.0.1:{s.server_port}")
    r = c.draw(P(0, action="runs"), 1280, 720, tmp_path)
    g = seen["/prompt"]["prompt"]
    assert read_image(r["layers"]["flat"]).shape[0] == 8 and "runs" in g["6"]["inputs"]["text"] and g["5"]["inputs"]["width"] % 64 == 0
    with pytest.raises(RuntimeError, match="out of memory"):
        c.draw(P(0, seed=2), 1280, 720, tmp_path)
    c.unload()
    assert seen["/free"]["unload_models"]
    s.shutdown()


def test_long_strip_is_a_legal_jpeg(tmp_path):
    strip([Image.new("RGB", (36, 64))] * 60, ["wide"] * 60, tmp_path / "s.jpg")
    assert Image.open(tmp_path / "s.jpg").height < 65500


def test_painted_panels_keep_the_figure_as_its_own_layer(tmp_path, monkeypatch):
    """A stand-in painter returns the picture tinted; the real one needs a 5 GB model."""
    import cv2, numpy as np
    from swarm import visual
    from swarm.schemas import CastMember, PanelBlueprint
    asked = []

    def edit(prompt, images, seed):
        asked.append((prompt, images[0].shape))
        return cv2.addWeighted(images[0], .5, np.full_like(images[0], (0, 0, 255)), .5, 0)
    monkeypatch.setattr(visual.PAINTER, "edit", edit)
    e = visual.Painted(False)
    try:
        r = e.draw(PanelBlueprint(index=0, framing="close", location="rooftop", mood="dusk", speaker="jin", line="Not again.", seconds=2, cast=[CastMember(id="jin", pose="stand", emotion="angry")]), 640, 360, tmp_path / "a")
    finally:
        e.close()
    ch, bg = (cv2.imread(r["layers"][k], cv2.IMREAD_UNCHANGED) for k in ("ch", "bg"))
    assert r["backend"] == "painted" and ch.shape[2] == 4 and 0.05 < (ch[..., 3] > 128).mean() < .9
    assert bg.shape[:2] == ch.shape[:2]
    assert all(s[0] % 16 == 0 and s[1] % 16 == 0 for _, s in asked) and visual.style()["feel"]["angry"] in asked[0][0]
    mouth = cv2.imread(r["layers"]["ch_open"], cv2.IMREAD_UNCHANGED)
    assert 0 < (cv2.absdiff(mouth, ch).max(axis=2) > 12).mean() < .1  # only the mouth differs


def test_a_painting_that_moved_the_figure_is_noticed():
    import cv2, numpy as np
    from swarm.visual import lines_up
    a = np.zeros((360, 640), np.uint8)
    cv2.ellipse(a, (320, 200), (70, 120), 0, 0, 360, 255, -1)
    good, moved = np.full((360, 640, 3), 200, np.uint8), np.full((360, 640, 3), 200, np.uint8)
    cv2.ellipse(good, (320, 200), (70, 120), 0, 0, 360, (20, 20, 20), 4)
    cv2.ellipse(moved, (250, 230), (120, 190), 0, 0, 360, (20, 20, 20), 4)
    assert lines_up(good, a) and not lines_up(moved, a)


def test_a_bubble_and_its_tail_leave_the_speakers_face_free():
    import numpy as np
    from swarm.lettering import bubble
    for face in ([.25, .3, .35, .48], [.45, .4, .5, .48], [.6, .25, .8, .6]):
        im, info = bubble("Get a hold of yourself. We have to ask.", "jin", 640, 360, np.zeros((360, 640), np.float32), [face], 0, True, 1)
        x0, y0, x1, y1 = (round(v * s) for v, s in zip(face, (640, 360) * 2))
        assert info["inside"] and not (np.asarray(im)[y0:y1, x0:x1, 3] > 128).any()
