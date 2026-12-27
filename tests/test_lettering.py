import cv2, numpy as np, pytest
from PIL import Image
from swarm.lettering import BAR, FONTS, bubble, caps, crosses, font, length, pause, scroll, sound_word, split, spot, strip
from swarm.schemas import PanelBlueprint

KINDS = ["speech", "shout", "thought", "whisper", "narration"]
LONG = ("Donaudampfschifffahrt is not what I wanted to hear from you tonight, because I came back only for the truth you owe me and nothing else at all.")[:140]


def noise(w, h):
    return cv2.resize(np.random.default_rng(1).integers(0, 255, (9, 16, 3), np.uint8), (w, h))


def ink(im, box, w, h):
    x0, y0, x1, y1 = (round(v * s) for v, s in zip(box, (w, h) * 2))
    return np.asarray(im)[y0:y1, x0:x1, 3]


@pytest.mark.parametrize("w,h", [(1280, 720), (720, 1280), (320, 180)])
@pytest.mark.parametrize("kind", KINDS)
def test_the_longest_line_stays_in_the_panel(w, h, kind):
    im, i = bubble(LONG, w, h, noise(w, h), [], -1, kind, 1)
    a = np.asarray(im)[..., 3]
    assert im.size == (w, h) and im.mode == "RGBA" and i["inside"]
    assert not a[0].any() and not a[-1].any() and not a[:, 0].any() and not a[:, -1].any()
    assert all(isinstance(v, float) for v in i["box"])


@pytest.mark.parametrize("w,h", [(640, 360), (360, 640)])
@pytest.mark.parametrize("kind", KINDS)
def test_no_face_is_covered_by_bubble_or_tail(w, h, kind):
    for faces, who in (([[.25, .3, .35, .48]], 0), ([[.45, .4, .55, .6]], 0), ([[.35, .2, .65, .6]], 0), ([[.2, .3, .35, .5], [.6, .3, .75, .5]], 1), ([[.2, .3, .35, .5], [.6, .3, .75, .5]], 0)):
        im, i = bubble("Get a hold of yourself. We have to ask.", w, h, noise(w, h), faces, who, kind, 1)
        assert i["inside"] and not any((ink(im, f, w, h) > 128).any() for f in faces)


def test_words_take_the_quiet_side():
    pic = np.zeros((360, 640, 3), np.uint8)
    pic[:, :320] = cv2.resize(np.random.default_rng(2).integers(0, 255, (90, 80, 3), np.uint8), (320, 360))
    assert bubble("It is quiet here.", 640, 360, pic, [], -1, "speech", 1)[1]["box"][0] > .48


def test_two_people_each_keep_their_side():
    faces, pic = [[.3, .35, .4, .55], [.6, .35, .7, .55]], np.zeros((360, 640, 3), np.uint8)
    for who in (0, 1):
        b = bubble("That is my line.", 640, 360, pic, faces, who, "speech", 1)[1]["box"]
        mid = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        assert (mid[0] < .5) == (who == 0) and not crosses(mid, (faces[who][0] + .05, .5), faces[1 - who])


def test_only_a_known_speaker_gets_a_tail():
    face, pic = [[.45, .4, .55, .6]], np.zeros((360, 640, 3), np.uint8)
    past = lambda who, kind: np.array(bubble("Over here.", 640, 360, pic, face, who, kind, 1)[0])[..., 3]
    for who, kind, tail in ((0, "speech", True), (-1, "speech", False), (0, "narration", False)):
        a = past(who, kind)
        b = bubble("Over here.", 640, 360, pic, face, who, kind, 1)[1]["box"]
        a[int(b[1] * 360) - 1:int(b[3] * 360) + 2, int(b[0] * 640) - 1:int(b[2] * 640) + 2] = 0
        assert a.any() == tail


def test_only_the_word_i_has_bars():
    assert caps("I think it's Min... I'm in").replace(BAR, "|") == "I TH|NK |T’S M|N… I’M |N"
    assert caps("A.I. or I-it?").replace(BAR, "|") == "A.|. OR |-|T?" and caps('"No," I said.') == f"“NO,” I SA{BAR}D."
    f = font("BearLettering", 100)
    assert f.getlength(BAR) < .7 * f.getlength("I") and length(f, "AVA") < sum(map(f.getlength, "AVA")) - 5


def test_lines_are_widest_in_the_middle():
    lines = split(caps("I told you never to come back to this house again").split(), 4, f := font("BearLettering", 40), False)[1]
    a, b, c, d = (length(f, x) for x in lines)
    assert a < max(b, c) and d < max(b, c) and " ".join(lines) == caps("I told you never to come back to this house again")


def test_the_font_licence_is_there():
    t = (FONTS / "OFL.txt").read_text(encoding="utf8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in t and all(f.name in t for f in FONTS.glob("*.ttf"))


@pytest.mark.parametrize("word", ["!", "THUD", "WHOOOOOOSH!!", "tik tik", "ÉCLAT", " "])
def test_a_sound_word_is_whole_and_inside(word):
    for at in ((0, 0), (.5, .5), (1, 1)):
        a = np.asarray(sound_word(word, 640, 360, at, 3))[..., 3]
        assert a.any() == bool(word.strip()) and not (a[0].any() or a[-1].any() or a[:, 0].any() or a[:, -1].any())
    assert spot([[.1, .6, .4, .95]], [.55, .02, .95, .3]) == (.7, .8)


def P(i, **a):
    return PanelBlueprint(**{"index": i, "seconds": 1, "framing": "medium", "place": "roof", **a})


def test_the_strip_holds_its_breath_before_the_peak(tmp_path):
    calm, hit, peak = P(0), P(1, framing="action", noise="KRAK"), P(3, peak=True)
    assert [pause(None, calm), pause(calm, calm), pause(hit, hit), pause(hit, P(2, place="alley")), pause(hit, peak), pause(calm, P(2, mood="menace")), pause(P(1, mood="menace"), P(2, mood="menace"))] == ["start", "talk", "fast", "move", "hold", "hold", "talk"]
    ims = [Image.new("RGB", (160, 90), "red")] * 2
    assert scroll(ims, [calm, P(1, peak=True)]).height > scroll(ims, [calm, P(1)]).height + 500
    strip([Image.new("RGB", (36, 64))] * 60, [P(i, framing="wide") for i in range(60)], tmp_path / "s.jpg")
    assert Image.open(tmp_path / "s.jpg").height < 65500
