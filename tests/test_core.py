import os, signal, sqlite3, subprocess, sys, threading, time
from pathlib import Path
import numpy as np, pytest, soundfile as sf
from pydantic import ValidationError
from swarm import ROOT
from swarm.blackboard import Blackboard, LostLease
from swarm.hardware_profiler import probe
from swarm.lore import Lore
from swarm.schemas import CastMember, Fact, PanelBlueprint, StoryStateHandoff, SwarmTask, Tier, VoiceProfile
from swarm.storyboard import Writer, finish_panel, write_segment
from swarm.voice_engine import Registry, natural_pitch, shift
from swarm.vram_mutex import VramMutex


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
    raw = dict(action="x", framing="clash", angle="eye", location="street", mood="night", speaker="ghost", line=' "Run" ', sfx="none", cast=[{"id": "jin", "pose": "stand", "emotion": "calm"}, {"id": "ghost", "pose": "stand", "emotion": "calm"}])
    p = finish_panel(raw, 0, 1, {"jin"}, None)
    assert p.framing == "medium" and [c.id for c in p.cast] == ["jin"] and p.line == "Run." and p.speaker == "narrator"
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.load_bible(ROOT / "config/series_bible.yaml")
    panels, h, s = write_segment(Writer("none"), l.brief(1, "x"), 24, 1)
    assert len(panels) == 24 and s["writer"] == "template" and h.last_line
