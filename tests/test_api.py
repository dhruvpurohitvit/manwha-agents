import io, time
import numpy as np, soundfile as sf
from fastapi.testclient import TestClient
import swarm.api as api

H, ORDER = {"x-bear": "1"}, {"story": "Jin comes back", "clips": 1, "panels": 3, "vertical": True, "title": "Last Bell"}


def client(tmp_path):
    return TestClient(api.build(tmp_path / "p", tmp_path / "v"), base_url="http://127.0.0.1")


def test_only_this_computer(tmp_path):
    c = client(tmp_path)
    assert c.get("/").status_code == 200 and c.get("/api/status").json()["busy"] is False
    assert c.post("/api/x/make", json=ORDER).status_code == 403  # no header, as from another website
    assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    assert c.post("/api/x/make", json={**ORDER, "clips": 999}, headers=H).status_code == 422
    assert c.get("/media/x/..%2Fboard.db").status_code == 404 and c.get("/api/status?name=../x").status_code == 400
    assert c.post("/api/x/resume", headers=H).status_code == 404 and not (tmp_path / "p/x").exists()


def test_voice_needs_consent_and_can_be_deleted(tmp_path):
    c, f = client(tmp_path), io.BytesIO()
    sf.write(f, .3 * np.sin(np.arange(24000 * 6) * .03), 24000, format="WAV")
    add = lambda **d: c.post("/api/voices", data={"id": "me", "speaker": "A", **d}, files={"wav": ("a.wav", f.getvalue())}, headers=H).status_code
    assert add() == 400 and add(consent="true") == 200 and c.get("/api/status").json()["voices"] == ["me"]
    assert c.delete("/api/voices/me").status_code == 403 and c.delete("/api/voices/..", headers=H).status_code in (404, 405)
    assert c.delete("/api/voices/me", headers=H).status_code == 200 and c.get("/api/status").json()["voices"] == []


def test_resume_keeps_size_and_voice(tmp_path, monkeypatch):
    seen = []

    class Fake(api.Swarm):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            seen.append((self.w, self.h, self.clone))

        def run(self):
            return True
    monkeypatch.setattr(api, "Swarm", Fake)
    c = client(tmp_path)
    assert c.post("/api/x/make", json={**ORDER, "voice": "me"}, headers=H).status_code == 200
    while c.get("/api/status").json()["busy"]:
        time.sleep(.05)
    assert c.post("/api/x/resume", headers=H).status_code == 200
    s = c.get("/api/status?name=x").json()
    assert seen == [(720, 1280, {"*": "me"})] * 2 and s["series"] == [{"id": "x", "title": "Last Bell"}] and s["left"] == 2 and s["cast"] == []  # Fake never ran, so nobody is invented yet
