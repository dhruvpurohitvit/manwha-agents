from fastapi.testclient import TestClient
from swarm.api import build


def test_only_this_computer(tmp_path):
    c = TestClient(build(tmp_path), base_url="http://127.0.0.1")
    assert c.get("/").status_code == 200 and c.get("/api/status").json()["busy"] is False
    order = {"story": "Jin comes back", "clips": 1}
    assert c.post("/api/x/make", json=order).status_code == 403  # no header, as from another website
    assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    h = {"x-bear": "1"}
    assert c.post("/api/x/make", json={**order, "clips": 999}, headers=h).status_code == 422
    assert c.get("/media/x/..%2Fboard.db").status_code == 404 and c.get("/api/status?name=../x").status_code == 400
    f = {"wav": ("a.wav", b"x")}
    assert c.post("/api/voices", data={"id": "me", "speaker": "A"}, files=f, headers=h).status_code == 400
