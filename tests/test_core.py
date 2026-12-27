import json, os, sqlite3, subprocess, sys, threading, time
import numpy as np, psutil, pytest, soundfile as sf
from pydantic import ValidationError
from swarm import ROOT
from swarm.blackboard import Blackboard, LostLease
from swarm.hardware_profiler import probe
from swarm.lore import Lore
from swarm.schemas import CastMember, Fact, PanelBlueprint, StoryStateHandoff, SwarmTask, Tier, VoiceProfile
from swarm.storyboard import Writer, finish_panel, write_segment
from swarm.voice_engine import Registry, natural_pitch, shift
from swarm import swarm_runner
from swarm.swarm_runner import Swarm
from swarm.visual import Artist
from swarm.vram_mutex import Paused, VramMutex, stop_leftovers


def T(k, needs=(), **a):
    return SwarmTask(key=k, kind=a.pop("kind", "x"), segment=1, needs=list(needs), **a)


@pytest.mark.parametrize("gb,tier", [(0, Tier.CPU), (3.9, Tier.LOW), (5.99, Tier.LOW), (7.99, Tier.OPT), (12, Tier.HIGH)])
def test_tiers(gb, tier):  # an RTX 4050 laptop reports about 6 GB, a 4060 about 8
    p = probe(vram_gb=gb)
    assert p.tier is tier and p.multiplex is (tier is not Tier.HIGH) and p.cpu_workers >= 1


def test_contracts():
    with pytest.raises(ValidationError):
        VoiceProfile(id="a", kind="clone", reference="x.wav", speaker_name="A", consent="")
    with pytest.raises(ValidationError):
        PanelBlueprint(index=0, seconds=2, framing="clash", cast=[CastMember(id="jin")])


def test_one_voice_plays_many_roles(tmp_path):
    r, x = Registry(tmp_path), np.zeros(24000 * 6)
    t = np.arange(len(x)) / 24000
    for k in range(1, 9):
        x += np.sin(2 * np.pi * 120 * k * t) / k * .1
    sf.write(tmp_path / "a.wav", x, 24000)
    v = r.enroll("me", str(tmp_path / "a.wav"), "synthetic", "test")
    assert abs(v.f0 - 120) < 3
    girl, villain, me = (r.resolve(p, "me") for p in ("soft_female", "gravelly_antagonist", "neutral_protagonist"))
    assert girl.pitch > 1.35 and villain.pitch < .85 and me.pitch == 1
    y = shift(x[:48000].astype("f4"), girl.pitch, girl.formant)
    assert len(y) == 48000 and abs(natural_pitch(y) - 120 * girl.pitch) < 6


def test_order_and_idempotency(tmp_path):
    b = Blackboard(tmp_path / "b.db")
    assert b.add(T("a"), T("b", ["a"])) == 2 and b.add(T("a"), T("b", ["a"])) == 0
    a = b.lease(["x"])
    assert a["key"] == "a" and b.lease(["x"]) is None
    b.finish(a, {"v": 1}, [T("c", ["b"])])
    n = b.lease(["x"])
    assert n["key"] == "b" and b.result("a") == {"v": 1} and b.lease(["x"]) is None


def test_no_task_is_taken_twice(tmp_path):
    b, got = Blackboard(tmp_path / "b.db"), []
    b.add(*[T(f"t{i}") for i in range(120)])

    def work():
        while t := b.lease(["x"]):
            got.append(t["key"])
            b.finish(t)
    th = [threading.Thread(target=work) for _ in range(8)]
    [x.start() for x in th]
    [x.join() for x in th]
    assert len(got) == len(set(got)) == 120


def test_late_worker_cannot_overwrite(tmp_path):
    b = Blackboard(tmp_path / "b.db", lease_seconds=.1)
    b.add(T("a"))
    old = b.lease(["x"])
    time.sleep(.15)
    new = b.lease(["x"])
    assert new["attempts"] == 2
    with pytest.raises(LostLease):
        b.finish(old, {"v": "old"}, [T("ghost")])
    b.finish(new, {"v": "new"})
    assert b.result("a") == {"v": "new"} and b.counts() == {"done": 1}  # and no ghost child


def test_dead_letter_and_revive(tmp_path):
    b = Blackboard(tmp_path / "b.db")
    b.add(T("a", max_attempts=2), T("b", ["a"]))
    assert b.fail(b.lease(["x"]), "one") == "retry"
    assert b.lease(["x"]) is None  # waits before trying again
    b.con.execute("UPDATE tasks SET not_before=0")
    assert b.fail(b.lease(["x"]), "two") == "dead" and b.stuck()
    assert b.revive() == 1 and b.lease(["x"])["key"] == "a"


def test_critic_redoes_only_the_bad_panel(tmp_path):
    b = Blackboard(tmp_path / "b.db")
    b.add(T("p1"), T("p2"), T("c1", ["p1"], kind="c"))
    for _ in range(2):
        b.finish(b.lease(["x"]))
    c = b.lease(["c"])
    b.redo(c, ["p1"], {"redo": 1})
    t = b.lease(["x"])
    assert t["key"] == "p1" and t["payload"] == {"redo": 1} and b.lease(["x", "c"]) is None
    b.finish(t)
    assert b.lease(["c"])["attempts"] == 2


HOLD = "import sys,time;sys.path.insert(0,sys.argv[2]);from swarm.vram_mutex import VramMutex\nwith VramMutex(sys.argv[1]).lease('other'):\n print('in',flush=True);time.sleep(60)"


def test_gpu_lock_across_processes_and_crash(tmp_path):
    db = str(tmp_path / "g.db")
    p = subprocess.Popen([sys.executable, "-c", HOLD, db, str(ROOT)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "in"
    m, order = VramMutex(db), []
    with pytest.raises(TimeoutError):
        with m.lease("mine", timeout=.4):
            pass
    p.kill()
    p.wait()
    with m.lease("mine", timeout=5, unload=lambda: order.append(len(m.holders()))):
        pass
    assert order == [1] and m.holders() == []  # memory is freed while still holding the lock


def test_memory_over_time(tmp_path):
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.load_bible(ROOT / "config/series_bible.yaml")
    l.add_fact(Fact(subject="jin", predicate="arm", object="broken", since=4))
    l.add_fact(Fact(subject="jin", predicate="arm", object="healed", since=8), replaces=True)
    l.add_fact(Fact(subject="min", predicate="status", object="dead", since=10))
    arm = lambda n: [f.object for f in l.facts(n, ["jin"]) if f.predicate == "arm"]
    assert arm(3) == [] and arm(6) == ["broken"] and arm(9) == ["healed"]
    assert l.absent(9) == set() and l.absent(10) == {"min"}
    for i in range(1, 301):
        l.remember(i, f"Clip {i}: Jin trains alone on the street and thinks about day {i}.")
        l.save_handoff(StoryStateHandoff(segment=i, summary=f"Day {i} ends."))
    l.remember(57, "Hana hides the silver key under the shrine bell.")
    b = l.brief(301, "Where did Hana put the silver key?")
    assert any("shrine bell" in m for m in b["memories"]) and not any(c.startswith("min:") for c in b["cast"])
    assert len(str(b)) < 3500  # clip 301 costs the writer no more than clip 5


def test_repairs_and_template(tmp_path):
    raw = dict(framing="clash", angle="eye", location="street", mood="night", speaker="ghost", line=' "Run" ', sfx="none", cast=[{"id": "jin", "pose": "stand", "emotion": "calm"}, {"id": "ghost", "pose": "stand", "emotion": "calm"}])
    p = finish_panel(raw, 0, 1, {"jin"}, None)
    assert p.framing == "medium" and [c.id for c in p.cast] == ["jin"] and p.line == "Run." and p.speaker == "narrator"
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.load_bible(ROOT / "config/series_bible.yaml")
    panels, h, s = write_segment(Writer("none"), l.brief(1, "x"), 24, 1)
    assert len(panels) == 24 and s["writer"] == "template" and h.last_line


def test_give_back_and_pause(tmp_path):
    b, m, stop = Blackboard(tmp_path / "b.db"), VramMutex(tmp_path / "b.db"), threading.Event()
    b.add(T("a"))
    b.lease(["x"])
    assert b.lease(["x"]) is None and b.waiting("x")
    b.give_back()
    assert b.lease(["x"])["attempts"] == 1  # ready at once, and no attempt was used up
    with m.lease("one"):
        threading.Timer(.2, stop.set).start()
        with pytest.raises(Paused):
            with m.lease("two", timeout=30, stop=stop):
                pass


def test_series_keeps_its_settings(tmp_path):
    d, say = tmp_path / "sé'ries", lambda x: None
    Swarm(d, probe(vram_gb=0), (360, 640), clone={"*": "me"}, say=say)
    s = Swarm(d, probe(vram_gb=24), say=say)  # same series on a stronger computer
    assert (s.w, s.h, s.p.fps, s.clone) == (360, 640, s.p.fps, {"*": "me"})
    assert Swarm(d, probe(), clone={}, say=say).clone == {}
    s.b.add(T("a", kind="lore"))
    with s.lock.lease("series"):
        with pytest.raises(RuntimeError, match="another Bear"):
            s.run()


def test_one_model_on_the_card_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm_runner, "MODELS", tmp_path)
    s = Swarm(tmp_path / "s", probe(vram_gb=6), say=lambda x: None)
    s.gpu.unload.update(art=lambda: None)
    s.do_voice = s.do_art = lambda t: ({}, [])
    s.b.add(*[T(f"v{i}", kind="voice", gpu=True) for i in range(6)], *[T(f"a{i}", kind="art", gpu=True) for i in range(6)])
    s.b.ttl = 5
    assert s.run() and len(s.gpu.loads) <= 3 and s.gpu.mutex.holders() == []


SPAWN = """import subprocess,sys
sys.path.insert(0,sys.argv[2])
from swarm.vram_mutex import remember_child
p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(90)'])
remember_child(sys.argv[1],p.pid)
print(p.pid,flush=True)
p.wait()"""


def test_model_server_of_a_killed_bear_is_stopped(tmp_path):
    db = str(tmp_path / "g.db")
    bear = subprocess.Popen([sys.executable, "-c", SPAWN, db, str(ROOT)], stdout=subprocess.PIPE, text=True)
    child = psutil.Process(int(bear.stdout.readline()))
    assert stop_leftovers(db) == 0 and child.is_running()  # its owner is alive
    bear.kill()
    bear.wait()
    other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
    c = sqlite3.connect(db)
    exe, owner = c.execute("SELECT exe,owner FROM children").fetchone()
    c.execute("INSERT INTO children VALUES(?,?,?,?,1)", (other.pid, psutil.Process(other.pid).create_time() - 100, exe, owner))
    c.commit()  # a stranger that got a reused number
    c.close()
    assert stop_leftovers(db) == 1 and not (child.is_running() and child.status() != psutil.STATUS_ZOMBIE)
    assert other.poll() is None and stop_leftovers(db) == 0
    other.kill()
    other.wait()


def test_new_story_starts_on_a_computer_with_a_card(tmp_path):
    """The test machines have no card, so the first step once crashed only for people who had one."""
    s = Swarm(tmp_path / "s", probe(vram_gb=6), say=lambda x: None)
    s.request(1, "A baker finds a map in the flour", 1)
    s.lore.ensure_bible = lambda w, text: s.lore.load_bible(ROOT / "config/series_bible.yaml")  # stands in for the model
    try:
        brief, _ = s.do_lore({"segment": 1, "payload": {"text": "A baker finds a map in the flour"}})
        assert brief["cast"] and s.gpu.loads == ["board"]
    finally:
        s.gpu.close()


def test_download_carries_on_and_must_match(tmp_path, monkeypatch):
    import hashlib, http.server, json
    from swarm import __main__ as m
    data, asked = os.urandom(300_000), []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            r = self.headers.get("Range")
            asked.append(r)
            at = int(r[6:-1]) if r else 0
            self.send_response(206 if r else 200)
            self.send_header("Content-Length", str(len(data) - at))
            self.end_headers()
            self.wfile.write(data[at:])

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    (tmp_path / "config").mkdir()
    (tmp_path / "config/checksums.json").write_text(json.dumps({"a.bin": hashlib.sha256(data).hexdigest(), "b.bin": "0"}))
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "MODELS", tmp_path)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    (tmp_path / "a.bin.part").write_bytes(data[:100_000])
    m.fetch(f"http://127.0.0.1:{s.server_port}/", tmp_path / "a.bin")
    assert (tmp_path / "a.bin").read_bytes() == data and asked == ["bytes=100000-"]
    with pytest.raises(RuntimeError):
        m.fetch(f"http://127.0.0.1:{s.server_port}/", tmp_path / "b.bin")
    assert not (tmp_path / "b.bin").exists() and not (tmp_path / "b.bin.part").exists()
    s.shutdown()


def test_series_from_an_older_bear_still_opens(tmp_path):
    PanelBlueprint(index=0, seconds=2, framing="wide", action="gone since")
    (tmp_path / "s").mkdir()
    (tmp_path / "s/project.json").write_text('{"size": [640, 360], "fps": 24, "art": "comfyui", "clone": {}}')
    assert isinstance(Swarm(tmp_path / "s", probe(), say=lambda x: None).art, Artist)


def test_a_run_closes_its_artist(tmp_path):
    s, shut = Swarm(tmp_path / "s", probe(), say=lambda x: None), []
    s.art.close = lambda: shut.append(1)
    assert s.run() and shut == [1]


def test_the_benchmark_reads_the_cards_memory(monkeypatch):
    from swarm import bench
    stop, seen = threading.Event(), []
    monkeypatch.setattr(bench, "read_gpu", lambda: (stop.set(), 8.0, 2.5, "595.1"))
    monkeypatch.setattr(stop, "wait", lambda _: stop.is_set())
    bench.watch(stop, seen)
    assert seen == [5.5]


def test_a_series_grows_by_any_size_in_any_order(tmp_path):
    say = lambda x: None
    s = Swarm(tmp_path / "s", probe(vram_gb=0), say=say)
    with pytest.raises(ValueError, match="one sentence"):
        s.plan("page")
    s.plan("page", "A baker finds a map in the flour")
    s = Swarm(tmp_path / "s", probe(vram_gb=0), say=say)  # another day
    s.plan("chapter")
    assert s.plan("clip", "The map is a fake") == {"mode": "clip", "first": 8, "last": 8}
    assert s.plan("arc", parts=2)["last"] == 10
    ask = lambda n: s.b.con.execute("SELECT payload FROM tasks WHERE key=?", (f"s{n:04d}/lore",)).fetchone()[0]
    assert "baker" in ask(1) and "fake" in ask(8) and all(swarm_runner.CARRY_ON in ask(n) for n in (2, 7, 9, 10))
    size = lambda n: json.loads(s.b.con.execute("SELECT payload FROM tasks WHERE key=?", (f"s{n:04d}/board",)).fetchone()[0])["panels"]
    assert [size(n) for n in (1, 2, 8)] == [5, 22, 22]
    assert Swarm(tmp_path / "s", probe(vram_gb=0), say=say).units == s.units and len(s.units) == 4
