import numpy as np, pytest, soundfile as sf
from swarm.voice_engine import AI_NOTE, RATE, SCORE, Chatterbox, Registry, _trim, effect, music, resample, save, sentences


def test_long_text_is_split_without_losing_words():
    t = "One short line. " + "word " * 120 + "end. वह गया। फिर आया।"
    p = sentences(t)
    assert max(map(len, p)) <= 220 and " ".join(p).split() == t.split()


def test_saved_files_say_they_are_ai(tmp_path):
    save(tmp_path / "a.wav", np.zeros(2400, np.float32))
    with sf.SoundFile(tmp_path / "a.wav") as f:
        assert f.comment == AI_NOTE and f.samplerate == RATE


def test_unknown_voice_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="narrator"):
        Registry(tmp_path).get("nobody")
    assert Registry(tmp_path).get("hindi_female").base[0] == "h"


def test_only_sounds_the_model_knows_are_kept():
    c = Chatterbox()
    c.tok = type("T", (), {"token_to_id": lambda s, x: 5 if x == "[laugh]" else None})()
    assert c.tags("[laugh] No. [explodes]") == "[laugh] No. "


def test_no_clicks(tmp_path):
    x = _trim(np.concatenate([np.zeros(5000), np.sin(np.arange(9000) * .1), np.zeros(9000)]).astype("f4"))
    assert abs(x[0]) < 1e-3 and abs(x[-1]) < 1e-3 and 9000 < len(x) < 12000
    assert len(resample(x, 1.05)) < len(x) < len(resample(x, .95))
    for m in SCORE:
        y = music(9, m, 1)
        assert len(y) == 9 * RATE and np.isfinite(y).all() and y[0] == 0 and y[-1] == 0 and .3 < np.abs(y).max() <= .5
        assert np.abs(np.diff(y)).max() < .15
    assert all(np.abs(effect(k)).max() <= 1 for k in ("impact", "whoosh", "heartbeat", "wind"))
