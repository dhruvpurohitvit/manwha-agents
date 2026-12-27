import io, json, shutil, subprocess, threading, time
from pathlib import Path
import httpx, numpy as np, pytest, soundfile as sf, uvicorn
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import swarm
import swarm.api as api
from swarm import listen
from swarm.blackboard import Blackboard
from swarm.hardware_profiler import classify, probe
from swarm.lore import Lore
from swarm.schemas import CharacterSheet, Fact, PanelBlueprint, SegmentManifest, StoryStateHandoff, SwarmTask, Tier

H, ORDER = {"x-bear": "1"}, {"story": "Jin comes back", "mode": "page", "vertical": True, "title": "Last Bell"}
LINES = ["You said nobody had the key.", "Then who locked it?", "", "I counted the steps twice.", "It is your handwriting, Jin."]


class StandIn:
    """Does what the real runner does to the board and the disk, without any model. `slow` is the pause in each step."""
    slow, pictures, panels = 0.0, [], {"page": (1, 5), "clip": (1, 22), "chapter": (6, 22), "arc": (33, 22)}

    def __init__(self, project, profile, size=None, clone=None, voices=None, say=print):
        self.dir, (self.w, self.h), self.clone, self.units, self.stop = Path(project), size or (1280, 720), clone or {}, [], threading.Event()
        self.dir.mkdir(parents=True, exist_ok=True)
        f = self.dir / "project.json"
        if f.is_file():
            self.units = json.loads(f.read_text())["units"]
        self.b = Blackboard(self.dir / "board.db")
        self.lore = Lore(self.b)
        self._save()

    def _save(self):
        (self.dir / "project.json").write_text(json.dumps({"size": [self.w, self.h], "fps": 30, "clone": self.clone, "units": self.units}))

    def plan(self, mode, text="", seed=1, parts=0):
        n, panels = self.panels[mode]
        first = self.b.con.execute("SELECT COALESCE(MAX(segment),0) FROM tasks").fetchone()[0] + 1
        for i in range(first, first + (parts or n)):
            self.b.add(SwarmTask(key=f"s{i:04d}/lore", kind="lore", segment=i, payload={"text": text}, needs=[f"s{i - 1:04d}/board"] if i > 1 else [], priority=10),
                       SwarmTask(key=f"s{i:04d}/board", kind="board", segment=i, payload={"panels": panels}, needs=[f"s{i:04d}/lore"], priority=10))
        self.units.append({"mode": mode, "first": first, "last": first + (parts or n) - 1})
        self._save()

    def run(self):
        self.stop.clear()
        pools = [["art"], ["voice"], ["lore", "board"], ["move", "check", "join"]]
        ts = [threading.Thread(target=self._work, args=(k,)) for k in pools]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return True

    def _work(self, kinds):
        while not self.stop.is_set():
            t = self.b.lease(kinds)
            if t:
                self.b.finish(t, *getattr(self, "do_" + t["kind"])(t))
            elif not self.b.counts().get("ready") and not self.b.counts().get("leased"):
                return
            else:
                self.stop.wait(.02)

    def _dir(self, t):
        d = self.dir / "work" / t["key"].rsplit("/", 1)[0]
        d.mkdir(parents=True, exist_ok=True)
        return d

    def do_lore(self, t):
        if not self.lore.characters():
            with self.b.tx() as c:
                for i, n, r, v, look in (("jin", "Jin", "protagonist", "deep_lead", "a tall young man, short black hair"), ("hana", "Hana", "ally", "soft_female", "a young woman, silver hair in a bun"), ("mr_oh", "Mr Oh", "antagonist", "older_man", "an old man, round glasses")):
                    c.execute("INSERT OR REPLACE INTO characters(id,sheet) VALUES(?,?)", (i, CharacterSheet(id=i, name=n, role=r, voice=v, look=look, outfit="a long navy coat", traits=["stubborn", "loyal"]).model_dump_json()))
            self.lore.add_fact(Fact(subject="jin", predicate="has", object="the key to the lighthouse"))
        return {}, []

    def do_board(self, t):
        for note in ("plan", "dialogue", "shots"):
            self.b.con.execute("INSERT INTO log VALUES(?,?,'now',?)", (time.time(), t["key"], note))
            time.sleep(self.slow * 6)
        s, n, kids = t["key"][:5], t["payload"]["panels"], []
        self.lore.save_handoff(StoryStateHandoff(segment=t["segment"], summary="Jin finds the lighthouse door open, and somebody has already lit the lamp.", open_threads=["Who lit the lamp?"]))
        for i in range(n):
            p = PanelBlueprint(index=i, seconds=2, framing="medium", speaker="jin" if LINES[i % 5] else None, line=LINES[i % 5], action="Jin climbs the stairs").model_dump()
            k = f"{s}/p{i:03d}"
            kids += [SwarmTask(key=f"{k}/{x}", kind=x, segment=t["segment"], payload={"panel": p}, needs=[f"{k}/{y}" for y in need], priority=5) for x, need in (("art", ()), ("voice", ()), ("move", ("art", "voice")), ("check", ("move",)))]
        return {"panels": []}, [*kids, SwarmTask(key=f"{s}/join", kind="join", segment=t["segment"], payload={"panels": n}, needs=[f"{s}/p{i:03d}/check" for i in range(n)])]

    def do_art(self, t):
        time.sleep(self.slow * 3)
        f, i = self._dir(t) / "panel.jpg", t["payload"]["panel"]["index"]
        if self.pictures:
            shutil.copyfile(self.pictures[i % len(self.pictures)], f)
        else:
            im = Image.new("RGB", (self.w, self.h), (40 + i * 7 % 90, 52, 60))
            ImageDraw.Draw(im).ellipse([self.w * .3, self.h * .2, self.w * .6, self.h * .9], fill=(169, 205, 184))
            im.save(f)
        return {"picture": str(f)}, []

    def do_voice(self, t):
        time.sleep(self.slow)
        if not t["payload"]["panel"]["line"]:
            return {"path": None}, []
        sf.write(self._dir(t) / "voice.wav", .2 * np.sin(np.arange(24000) * .05), 24000)
        return {"path": str(self._dir(t) / "voice.wav")}, []

    def do_move(self, t):
        time.sleep(self.slow)
        d, clip = self._dir(t), self.dir / "one.mp4"
        if not clip.is_file():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(d / "panel.jpg"), "-t", "2", "-r", "30", "-vf", "scale=640:-2", "-pix_fmt", "yuv420p", str(clip)], check=True)
        shutil.copyfile(clip, d / "move.mp4")
        with Image.open(d / "panel.jpg") as im:
            if line := t["payload"]["panel"]["line"]:
                ImageDraw.Draw(im).rounded_rectangle([im.width * .06, im.height * .06, im.width * .06 + 24 * len(line) * im.width / 1280, im.height * .2], 40, fill="white")
                ImageDraw.Draw(im).text((im.width * .08, im.height * .1), line, fill="black", font_size=im.width // 32)
            im.save(d / "still.jpg")
        return {"still": str(d / "still.jpg"), "video": str(d / "move.mp4")}, []

    def do_check(self, t):
        return {"ok": True}, []

    def do_join(self, t):
        s, n = t["key"][:5], t["payload"]["panels"]
        d = self.dir / "clips" / s
        (d / "panels").mkdir(parents=True, exist_ok=True)
        ims = [Image.open(self.dir / f"work/{s}/p{i:03d}/still.jpg").resize((900, round(900 * self.h / self.w))) for i in range(n)]
        strip = Image.new("RGB", (900, sum(i.height + 30 for i in ims)), "#fffdf8")
        for i, im in enumerate(ims):
            strip.paste(im, (0, i * (im.height + 30)))
            shutil.copyfile(self.dir / f"work/{s}/p{i:03d}/still.jpg", d / f"panels/{i:03d}.jpg")
        strip.save(d / "strip.jpg")
        shutil.copyfile(self.dir / "one.mp4", d / "clip.mp4")
        m = SegmentManifest(segment=t["segment"], title=s, video="x", audio="x", frames=60 * n, fps=30, width=self.w, height=self.h, panels=[PanelBlueprint(index=i, seconds=2, framing="wide") for i in range(n)])
        (d / "manifest.json").write_text(m.model_dump_json())
        return {}, []

    def manifests(self):
        return sorted((self.dir / "clips").glob("s*/manifest.json"))

    def episode(self, title):
        shutil.copyfile(self.dir / "one.mp4", self.dir / "episode.mp4")
        return {"seconds": 10.0 * len(self.manifests())}


@pytest.fixture
def bear(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "swarm", StandIn)
    return TestClient(api.build(tmp_path / "p", tmp_path / "v"), base_url="http://127.0.0.1")


def done(c, name="x"):
    end = time.time() + 30
    while (s := c.get(f"/api/status?name={name}").json())["busy"]:
        assert time.time() < end
        time.sleep(.05)
    return s


def test_only_this_computer(bear, tmp_path):
    assert bear.get("/").status_code == 200 and bear.get("/api/status").json()["busy"] is False
    assert bear.post("/api/x/make", json=ORDER).status_code == 403  # no header, as from another website
    assert bear.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    for h in ({"origin": "https://evil.example"}, {"origin": "http://127.0.0.1:9999"}, {"sec-fetch-site": "cross-site"}):
        assert bear.get("/api/status", headers=h).status_code == 403 and bear.post("/api/x/make", json=ORDER, headers=H | h).status_code == 403
    assert bear.get("/", headers={"sec-fetch-site": "cross-site"}).status_code == 200  # a link to the studio may open it
    assert bear.post("/api/x/make", json={**ORDER, "parts": 999}, headers=H).status_code == 422
    assert bear.post("/api/x/make", json={**ORDER, "story": " "}, headers=H).status_code == 400
    assert bear.get("/media/x/..%2Fboard.db").status_code == 404 and bear.get("/api/status?name=../x").status_code == 400
    assert bear.get("/api/events?name=../x").status_code == 400 and bear.get("/voice/..%2F..%2Fx").status_code == 404
    assert bear.post("/api/x/resume", headers=H).status_code == 404 and not (tmp_path / "p/x").exists()


def test_a_story_from_one_sentence_to_a_reader(bear, tmp_path):
    assert bear.post("/api/x/make", json=ORDER, headers=H).status_code == 200
    s = done(bear)
    assert s["error"] == "" and s["left"] == 0 and s["panels"] == [] and s["size"] == [720, 1280] and s["series"] == [{"id": "x", "title": "Last Bell"}]
    assert [w["name"] for w in s["workers"]] == ["Scout", "Showrunner", "Script-Doctor", "Director", "Painter", "Voice", "Publisher"] and s["workers"][4]["done"] == 5
    c = s["clips"][0]
    assert (c["part"], c["mode"], c["panels"], c["seconds"]) == (1, "page", 5, 10) and c["strip"][0] == 900 and s["episode"] and s["cast"][0]["voice"]
    for u in ("/media/x/s0001-strip.jpg", "/media/x/s0001-clip.mp4", "/media/x/episode.mp4", "/panel/x/1/5/art", "/panel/x/1/5/page"):
        assert bear.get(u).status_code == 200, u
    assert bear.get("/panel/x/1/6/art").status_code == 404 and bear.get("/panel/x/1/1/secret").status_code == 422
    # The next page needs no sentence, and the first part has already fixed the shape.
    assert bear.post("/api/x/make", json={"mode": "page"}, headers=H).status_code == 200
    s = done(bear)
    assert [c["part"] for c in s["clips"]] == [1, 2] and s["size"] == [720, 1280] and s["last"] == 2
    assert bear.post("/api/x/episode", headers=H).json()["seconds"] == 20 and bear.post("/api/y/episode", headers=H).status_code == 400


def test_a_panel_file_never_comes_from_outside_the_series(bear, tmp_path):
    (tmp_path / "secret.txt").write_text("no")
    b = Blackboard((tmp_path / "p/x").mkdir(parents=True) or tmp_path / "p/x/board.db")
    b.add(SwarmTask(key="s0001/p000/art", kind="art", segment=1, payload={"panel": {}}))
    b.finish(b.lease(["art"]), {"picture": str(tmp_path / "secret.txt")})
    assert bear.get("/panel/x/1/1/art").status_code == 404


def test_voices_need_consent_and_play_who_you_choose(bear, tmp_path):
    f = io.BytesIO()
    sf.write(f, .3 * np.sin(np.arange(24000 * 6) * .03), 24000, format="WAV")
    add = lambda id="me", **d: bear.post("/api/voices", data={"id": id, "speaker": "A", **d}, files={"wav": ("a.wav", f.getvalue())}, headers=H).status_code
    assert add() == 400 and add(consent="true") == 200 and bear.get("/api/status").json()["voices"]["saved"] == ["me"]
    assert add(consent="true") == 400 and add("narrator", consent="true") == 400  # never written over
    assert bear.get("/voice/me").status_code == 200
    bear.post("/api/x/make", json=ORDER, headers=H)
    done(bear)
    say = lambda who, v: bear.post("/api/x/cast", json={"who": who, "voice": v}, headers=H).status_code
    assert say("jin", "me") == 200 and say("*", "older_woman") == 200 and say("hana", "nobody") == 404 and say("../x", "me") == 422
    assert say("*", "") == 200 and bear.get("/api/status?name=x").json()["casting"] == {"jin": "me"}
    assert bear.post("/api/x/make", json={"mode": "page"}, headers=H).status_code == 200
    done(bear)
    assert json.loads((tmp_path / "p/x/project.json").read_text())["clone"] == {"jin": "me"}  # the runner got it
    assert bear.delete("/api/voices/me").status_code == 403 and bear.delete("/api/voices/..", headers=H).status_code in (404, 405)
    assert bear.delete("/api/voices/me", headers=H).status_code == 200 and bear.get("/api/status").json()["voices"]["saved"] == []


def test_settings_from_an_older_version_still_open(bear, tmp_path):
    Blackboard((tmp_path / "p/old").mkdir(parents=True) or tmp_path / "p/old/board.db")
    (tmp_path / "p/old/series.json").write_text(json.dumps({"size": [640, 360], "voice": "me", "title": "Old"}))
    s = bear.get("/api/status?name=old").json()
    assert s["casting"] == {"*": "me"} and s["size"] == [640, 360] and s["series"][0]["title"] == "Old"


def test_time_left_only_from_measurements(tmp_path):
    b, p = Blackboard(tmp_path / "b.db"), probe("TIER_6GB")
    b.add(*[SwarmTask(key=f"s0001/p{i:03d}/art", kind="art", segment=1, payload={"panel": {}}) for i in range(10)])
    for i in range(3):
        assert api.pace(b, p) == (0, None)
        t = b.lease(["art"])
        b.finish(t)
        b.con.execute("UPDATE tasks SET seconds=? WHERE key=?", (8 + i, t["key"]))
    assert api.pace(b, p) == (9, 63)  # seven panels at the measured nine seconds
    b.add(SwarmTask(key="s0002/board", kind="board", segment=2, payload={"panels": 5}))
    assert api.pace(b, p) == (9, None)  # writing was never measured, so there is no guess


def test_live_feed_shows_each_panel_and_survives_a_drop(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "swarm", StandIn)
    monkeypatch.setattr(StandIn, "slow", .12)
    srv = uvicorn.Server(uvicorn.Config(api.build(tmp_path / "p", tmp_path / "v"), port=0, log_level="error", timeout_graceful_shutdown=1))
    th = threading.Thread(target=srv.run)
    th.start()
    try:
        while not srv.started:
            time.sleep(.02)
        url, painted, doing, share = f"http://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}", set(), set(), []
        assert httpx.post(url + "/api/x/make", json=ORDER, headers=H, trust_env=False).status_code == 200
        for drop in (3, 99):  # the first connection is cut after three messages; the second begins with everything so far
            with httpx.stream("GET", url + "/api/events?name=x", timeout=20, trust_env=False) as r:
                assert r.headers["content-type"].startswith("text/event-stream")
                n = 0
                for line in r.iter_lines():
                    if line.startswith("data: "):
                        s, n = json.loads(line[6:]), n + 1
                        share.append(s["progress"])
                        painted.add(sum(bool(t["art"]) for t in s["panels"]))
                        doing |= {w["name"] for w in s["workers"] if w["doing"]}
                        if n >= drop or s["clips"] and not s["busy"]:
                            break
        assert s["clips"] and len(painted) >= 4 and {"Painter", "Script-Doctor", "Publisher"} <= doing and share == sorted(share) and share[-1] == 1  # never backwards
    finally:
        srv.should_exit = True
        th.join(10)


def test_speaking(bear, monkeypatch):
    f = io.BytesIO()
    sf.write(f, np.zeros(16000), 16000, format="WAV")
    ask = lambda x: bear.post("/api/listen", files={"wav": ("a.wav", x)}, headers=H)
    monkeypatch.setattr(listen, "ready", lambda: None)
    assert ask(f.getvalue()).status_code == 404 and "download" in ask(f.getvalue()).json()["detail"] and ask(b"junk").status_code == 400
    monkeypatch.setattr(listen, "hear", lambda x: f"{len(x)} samples")
    assert ask(f.getvalue()).json() == {"text": "16000 samples"}
    small, large = probe("TIER_6GB"), probe("TIER_8GB")
    object.__setattr__(small, "ram_gb", 15.7)
    object.__setattr__(large, "ram_gb", 31.7)
    object.__setattr__(large, "cores", 16)
    assert "small" in listen.choose(small)["repo"] and "large" in listen.choose(large)["repo"]


def test_tiers_and_places(tmp_path, monkeypatch):
    assert [probe(vram_gb=g).tier.value for g in (0, 5.99, 7.99, 12)] == ["TIER_CPU", "TIER_6GB", "TIER_8GB", "TIER_12GB_PLUS"]
    assert all(probe(t.value).fps == 30 for t in Tier) and probe("TIER_4_6GB").tier is Tier.LOW and probe("TIER_8GB_OPT").tier is Tier.OPT and classify(5, {"TIER_6GB": {"max_vram_gb": 7}}) is Tier.LOW
    # A checkout keeps its own folders. An installed package has no config beside it, so user files go to BEAR_HOME.
    assert swarm.ROOT == swarm.HOME == Path(swarm.__file__).resolve().parent.parent
    monkeypatch.setenv("BEAR_HOME", str(tmp_path / "home"))
    assert swarm._places(tmp_path / "site/swarm") == (tmp_path / "site/swarm", tmp_path / "home")
    (tmp_path / "home/app/models").mkdir(parents=True)
    assert swarm._places(tmp_path / "site/swarm")[1] == tmp_path / "home/app"


def test_every_download_has_a_checksum():
    from swarm.__main__ import downloads
    known = json.loads((swarm.ROOT / "config/checksums.json").read_text())
    files = [to.relative_to(swarm.MODELS).as_posix() for t in ("TIER_CPU", "TIER_6GB") for _, to in downloads(probe(t), clone=True)]
    files += [f"listen/{m['repo'].split('/')[1]}/{f}" for m in listen._models().values() for f in m["files"]]
    assert not [f for f in files if f not in known] and any("flux" in f for f in files) and any("face" in f for f in files)
