import numpy as np
from swarm import read_image, visual
from swarm.schemas import CastMember, CharacterSheet, PanelBlueprint

ANN = CharacterSheet(id="ann", name="Ann", role="hero", voice="x", look="an old woman with a white braid", body="very tall", face="hooked nose", outfit="a red sailcloth coat")


class Eyes:
    """Stands in for the two face models: answers are prepared, one per picture."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def match(self, im, cards):
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def studio(tmp_path, monkeypatch, *answers):
    asked = []

    def paint(prompt, w, h, seed, refs=()):
        asked.append((prompt, w, h, seed, len(refs)))
        return np.full((h, w, 3), len(asked) * 9, np.uint8)
    monkeypatch.setattr(visual.PAINTER, "paint", paint)
    a = visual.Artist(tmp_path / "cast", 512)
    a.eyes = Eyes(*answers)
    return a, asked


def P(**k):
    return PanelBlueprint(**{**dict(index=0, seconds=2, framing="close", place="a salt mine", action="Ann lifts a lantern", cast=[CastMember(id="ann", emotion="angry")], speaker="ann", line="Who is there?"), **k})


FACE = ([[.3, .2, .6, .7]], [.9])


def test_the_painter_gets_only_the_storys_words_and_one_reference(tmp_path, monkeypatch):
    a, asked = studio(tmp_path, monkeypatch, FACE)
    r = a.draw(P(), 1280, 720, tmp_path / "p", {"ann": ANN}, "a mining town in 1890")
    card, panel = asked[0], asked[1]
    assert card[4] == 0 and (tmp_path / "cast/ann.png").is_file() and panel[4] == 1 and panel[1:3] == (512, 288)
    for x in ("very tall", "hooked nose", "red sailcloth coat", "Ann lifts a lantern", "a salt mine", "a mining town in 1890"):
        assert x in panel[0]
    assert all(r[k] and read_image(r[k]).shape == (288, 512, 3) for k in ("picture", "talk", "blink")) and r["faces"] == FACE[0]
    a.draw(P(index=1), 1280, 720, tmp_path / "q", {"ann": ANN})
    assert sum(x[4] == 0 for x in asked) == 1  # the reference drawing is made once


def test_a_wrong_person_or_a_missing_face_is_painted_once_more(tmp_path, monkeypatch):
    a, asked = studio(tmp_path, monkeypatch, ([None], [None]), ([[.3, .2, .6, .7]], [.31]), FACE)
    r = a.draw(P(line=""), 640, 360, tmp_path / "p", {"ann": ANN})
    assert [x[3] for x in asked[1:3]] == [1, 7920] and r["likeness"] == [.31] and r["talk"] is None  # tried twice, kept the better one


def test_scenery_and_far_figures_need_no_face(tmp_path, monkeypatch):
    a, asked = studio(tmp_path, monkeypatch, ([None], [None]))
    r = a.draw(P(framing="wide"), 640, 360, tmp_path / "p", {"ann": ANN})
    assert len(asked) == 2 and r["faces"] == [None]


def test_a_redrawn_face_keeps_the_light_of_the_scene():
    rng = np.random.default_rng(1)
    dark = np.full((200, 200, 3), (30, 50, 90), np.uint8)
    bleached = np.clip(245 + rng.integers(-40, 10, (200, 200, 3)), 0, 255).astype(np.uint8)
    out = visual.relight(bleached, dark)
    assert np.abs(out.mean((0, 1)) - dark.mean((0, 1))).max() < 6 and out.std() > 8  # the old light, the new lines


def test_over_the_shoulder_shows_one_reference_and_one_face(tmp_path, monkeypatch):
    bo = ANN.model_copy(update={"id": "bo", "name": "Bo", "look": "a bald man"})
    a, asked = studio(tmp_path, monkeypatch, FACE)
    two = [CastMember(id="bo"), CastMember(id="ann")]
    r = a.draw(P(framing="over_shoulder", cast=two), 640, 360, tmp_path / "p", {"ann": ANN, "bo": bo})
    assert asked[1][4] == 1 and "back of the head of Bo, a bald man" in asked[1][0] and "Exactly one face" in asked[1][0]
    assert r["faces"] == [None, FACE[0][0]] and not (tmp_path / "cast/bo.png").exists()


def test_the_eye_colour_is_said_on_its_own():
    from types import SimpleNamespace as N

    from swarm.visual import irises, who
    c = N(look="a man", body="", face="Square face, green eyes, a scar", outfit="black shirt, a tuning tool")
    assert irises(c).startswith("Both irises are green,") and "tool" not in who(c, True) and "tool" in who(c)
    assert irises(N(face="Round face, eyes dark")).startswith("Both irises are dark,") and irises(N(face="narrow eyes")) == ""
