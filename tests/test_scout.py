import httpx, pytest
from swarm import scout


class Fake:
    kind = "llama"
    asked = []

    def ask(self, text, *a):
        self.asked.append(text)
        return {"idea": "A tired clockmaker must repair the town clock before her jealous rival does"}


def test_no_tragedies_and_no_real_names_reach_the_story(monkeypatch):
    assert all(scout.SAD.search(x) for x in ("50 people dead", "The prime minister resigned", "she was found strangled")) and not scout.SAD.search("A whale was seen in the warm harbour")
    monkeypatch.setattr(scout, "facts", lambda t: ["a pearl was found by Sheikh Amir in Port of Spain"])
    assert scout.ideas(Fake(), seed=1)[0]["idea"].endswith("rival does.")
    assert "Amir" not in Fake.asked[-1] and "Spain" not in Fake.asked[-1]


def test_topic_works_without_internet(monkeypatch):
    def down(t):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(scout, "facts", down)
    assert len(scout.ideas(Fake(), "old trains", 1)) == 3
    with pytest.raises(RuntimeError):
        scout.ideas(Fake())
