import numpy as np, pytest, soundfile as sf
from swarm.voice_engine import AI_NOTE, RATE, SCORE, PAUSE, Chatterbox, Kokoro, Registry, _trim, breathe, effect, finish, music, resample, save, sentences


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
    assert abs(x[0]) < 1e-3 and abs(x[-1]) < 1e-3 and 9000 < len(x) < 13000
    assert len(resample(x, 1.05)) < len(x) < len(resample(x, .95))
    for m in SCORE:
        y = music(9, m, 1)
        assert len(y) == 9 * RATE and np.isfinite(y).all() and y[0] == 0 and y[-1] == 0 and .3 < np.abs(y).max() <= .5
        assert np.abs(np.diff(y)).max() < .15
    assert all(np.abs(effect(k)).max() <= 1 for k in ("impact", "whoosh", "heartbeat", "wind"))


def test_blend_is_a_weighted_average(monkeypatch):
    monkeypatch.setattr(Kokoro, "m", type("M", (), {"get_voice_style": lambda s, n: np.full((2, 1, 4), {"am_a": 1, "bm_b": 5}[n], "f4")})())
    assert np.allclose(Kokoro.style("am_a"), 1) and np.allclose(Kokoro.style("am_a*0.75 + bm_b*0.25"), 2)
    assert np.allclose(Kokoro.style("am_a*3+bm_b*1"), 2)  # weights need not add up to 1


def test_built_in_presets_never_use_the_vocoder(tmp_path):
    for n in ("deep_lead", "neutral_protagonist", "gravelly_antagonist", "older_man", "energetic_sidekick", "soft_female", "older_woman", "bright_female", "narrator"):
        v = Registry(tmp_path).get(n)
        assert v.formant == 1 and .92 <= v.pitch <= 1.08


def test_pauses_grow_only_at_punctuation():
    word = np.sin(np.arange(12000) * .1).astype("f4")
    x, rng = np.concatenate([word, np.zeros(2400, "f4"), word]), np.random.default_rng(0)
    assert len(breathe(x, "one two", rng)) == len(x)
    for text, mark in (("one, two", ","), ("one... two", "…"), ("one - two", "—")):
        y = breathe(x, text, rng)
        assert .8 * PAUSE[mark] * RATE - 1 <= len(y) - len(x) <= 1.25 * PAUSE[mark] * RATE
        assert np.array_equal(y[:12000], word) and np.array_equal(y[-12000:], word)


def test_finish_warms_lows_softens_hiss_and_stays_light():
    t = np.arange(RATE) / RATE
    low, hiss = np.sin(2 * np.pi * 90 * t), np.sin(2 * np.pi * 7000 * t)
    rms = lambda x: np.sqrt((x[4000:20000] ** 2).mean())
    assert 1.1 < rms(finish(low, 3)) / rms(low) < 1.5 and .5 < rms(finish(hiss, 3)) / rms(hiss) < .9
    assert abs(finish(low, 3)[-1]) < .01  # the room dies away, it is not cut
