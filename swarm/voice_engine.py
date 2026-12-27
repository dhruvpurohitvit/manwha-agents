"""Local voices: built-in ones, consent-based clones, and pitch/formant shifting to make one voice play many roles."""
from __future__ import annotations
import re, threading, time
from pathlib import Path
from typing import Any
import numpy as np, soundfile as sf, yaml
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, resample_poly, sawtooth, sosfilt, sosfiltfilt
from . import HOME, MODELS, ROOT
from .schemas import VoiceProfile

RATE = 24000
AI_NOTE = "AI-generated voice, made with Bear"
LANG = {"a": "en-us", "b": "en-gb", "h": "hi", "e": "es", "f": "fr-fr", "i": "it", "p": "pt-br"}  # first letter of a Kokoro voice
# How a feeling changes delivery: speed, pitch, loudness. Small on purpose, so words stay clear.
FEEL = {"angry": (1.03, 1.04, 1.12), "shocked": (1.05, 1.07, 1.08), "afraid": (1.05, 1.05, .88), "sad": (.92, .97, .82), "happy": (1.02, 1.04, 1), "determined": (.96, .98, 1.04), "smug": (.94, .98, .95)}
PAUSE = {",": .09, ";": .14, ":": .14, "—": .2, "–": .2, "…": .32}  # seconds added after each mark, on top of the pause the model makes
CUE = {"angry": "[angry] ", "afraid": "[fear] ", "shocked": "[surprised] ", "happy": "[happy] "}  # Chatterbox Turbo acts on these and does not read them aloud
_lock = threading.Lock()


def shift(x: np.ndarray, pitch: float, formant: float) -> np.ndarray:
    """WORLD vocoder: move the note (F0) and the throat size (formants) separately. Length is unchanged."""
    if abs(pitch - 1) < .01 and abs(formant - 1) < .01:
        return x
    import pyworld as pw
    d = x.astype(np.float64)
    f0, t = pw.harvest(d, RATE, f0_floor=60, f0_ceil=700)
    sp, ap = pw.cheaptrick(d, f0, t, RATE), pw.d4c(d, f0, t, RATE)
    n = sp.shape[1]
    src = np.clip(np.arange(n) / formant, 0, n - 1)
    lo = src.astype(int)
    hi, k = np.minimum(lo + 1, n - 1), src - lo
    sp = np.exp(np.log(sp[:, lo]) * (1 - k) + np.log(sp[:, hi]) * k)
    ap = ap[:, lo] * (1 - k) + ap[:, hi] * k
    y = pw.synthesize(f0 * pitch, np.ascontiguousarray(sp), np.ascontiguousarray(np.clip(ap, 0, 1)), RATE)[:len(x)]
    y = np.pad(y, (0, len(x) - len(y)))
    a, b = np.sqrt((x ** 2).mean()), np.sqrt((y ** 2).mean()) or 1
    return np.clip(y * a / b, -1, 1).astype(np.float32)


def natural_pitch(x: np.ndarray) -> float:
    import pyworld as pw
    f = pw.harvest(x.astype(np.float64), RATE, f0_floor=60, f0_ceil=500)[0]
    return round(float(np.median(f[f > 0])), 1) if (f > 0).any() else 0.0


def resample(x: np.ndarray, pitch: float) -> np.ndarray:
    """Small pitch moves by plain resampling: no vocoder, so no buzz. Also shortens or lengthens the line slightly."""
    return x if abs(pitch - 1) < .005 else resample_poly(x, 200, round(200 * pitch)).astype(np.float32)


def finish(x: np.ndarray, warm: float) -> np.ndarray:
    """Light studio finish: chest warmth in dB (low shelf), softer S sounds, and a very short quiet room."""
    x = x + (10 ** (warm / 20) - 1) * sosfilt(butter(1, 220, fs=RATE, output="sos"), x)
    hiss = sosfiltfilt(butter(2, 5000, "high", fs=RATE, output="sos"), x)
    level = np.sqrt(np.maximum(uniform_filter1d(hiss ** 2, 240), 1e-12))  # over 10 ms
    limit = .5 * np.sqrt((x ** 2).mean())
    x = x - hiss * (1 - np.minimum(1, (limit / level) ** .5))
    t = np.arange(int(.11 * RATE)) / RATE
    room = np.random.default_rng(7).standard_normal(len(t)) * np.exp(-t * 45) * (t > .007)
    room = sosfilt(butter(2, (400, 3500), "band", fs=RATE, output="sos"), room)  # no lows, so the room does not blur the chest
    return np.convolve(x, np.r_[1, .09 * room[1:] / np.sqrt((room ** 2).sum())]).astype(np.float32)


def breathe(x: np.ndarray, text: str, rng) -> np.ndarray:
    """Lengthen the silence the model already leaves at commas, dashes and ellipses. The words are never cut."""
    text = re.sub(r"\.{2,}", "…", re.sub(r"\s-+\s|--+", "—", text)).strip()
    n = 240
    level = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    edge = np.flatnonzero(np.diff(np.r_[0, level < .02 * (np.abs(x).max() or 1), 0]))
    gaps, cuts = [g for g in edge.reshape(-1, 2) if g[1] - g[0] >= 5 and g[0] > 0 and g[1] < len(level)], {}
    for m in re.finditer("[,;:—–…](?=.*\\w)", text):
        near = [g for g in gaps if abs(g.mean() / len(level) - m.start() / len(text)) < .13]
        if near:
            a, b = max(near, key=lambda g: g[1] - g[0])
            cuts[int((a + b) / 2 * n)] = PAUSE[m[0]] * rng.uniform(.8, 1.25)
    out, at = [], 0
    for i, s in sorted(cuts.items()):
        out += [x[at:i], np.zeros(int(s * RATE), np.float32)]
        at = i
    return np.concatenate([*out, x[at:]])


def save(path, x: np.ndarray) -> None:
    with sf.SoundFile(path, "w", RATE, 1, "PCM_16", format="WAV") as f:
        f.comment = AI_NOTE
        f.write(x)


def sentences(text: str, limit: int = 220) -> list[str]:
    out = [""]
    for s in re.split(r"(?<=[.!?…।])\s+", text.strip()):
        for w in [s] if len(s) <= limit else s.split():
            if len(out[-1]) + len(w) >= limit:
                out.append("")
            out[-1] = (out[-1] + " " + w).strip()
    return [x for x in out if x]


class Registry:
    """Voices saved on this computer, as plain files the user can read or delete."""

    def __init__(self, root: Path = HOME / "voices"):
        self.root = Path(root)

    def enroll(self, vid: str, wav: str, speaker_name: str, consent: str) -> VoiceProfile:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", vid):
            raise ValueError("voice id: small letters, numbers and _ only")
        x, r = sf.read(wav, always_2d=True)
        x = x.mean(1).astype(np.float32)
        if not 5 <= len(x) / r <= 30:
            raise ValueError(f"the recording must be 5 to 30 seconds, this one is {len(x) / r:.1f}")
        if np.sqrt((x ** 2).mean()) < .005 or (np.abs(x) > .999).mean() > .002:
            raise ValueError("the recording is too quiet or distorted")
        d = self.root / vid
        if (d / "voice.json").is_file():
            raise ValueError(f"there is already a voice called {vid}: delete it first or choose another name")
        p = VoiceProfile(id=vid, kind="clone", reference=str(d / "reference.wav"), speaker_name=speaker_name, consent=consent and f"{consent} ({time.strftime('%Y-%m-%d')})")
        d.mkdir(parents=True, exist_ok=True)
        g = np.gcd(RATE, r)
        x = resample_poly(x, RATE // g, r // g)
        sf.write(p.reference, x, RATE)
        p.f0 = natural_pitch(x)
        (d / "voice.json").write_text(p.model_dump_json(indent=1))
        return p

    def get(self, vid: str) -> VoiceProfile:
        f = self.root / vid / "voice.json"
        if f.is_file():
            return VoiceProfile.model_validate_json(f.read_text())
        t = yaml.safe_load((ROOT / "config/voice_presets.yaml").read_text(encoding="utf8"))
        t.pop("clone_pitch")
        if vid not in t:
            raise ValueError(f"no voice called {vid!r}. Try: {', '.join([*t, *sorted(d.name for d in self.root.glob('*') if (d / 'voice.json').is_file())])}")
        return VoiceProfile(id=vid, kind="builtin", **t[vid])

    def resolve(self, preset: str, clone: str | None) -> VoiceProfile:
        """With a clone assigned, one recorded person plays the role through pitch and formant shifts."""
        if not clone:
            return self.get(preset)
        t = yaml.safe_load((ROOT / "config/voice_presets.yaml").read_text(encoding="utf8"))
        v, want = self.get(clone), t["clone_pitch"].get(preset, "own")
        if v.kind == "builtin":
            return v  # chosen by hand, so it is used as it is
        # Move about two thirds of the way: roles stay distinct and nothing hits the limits that break speech.
        k = 1.0 if want == "own" or not v.f0 else min(2.0, max(.6, (want / v.f0) ** .65))
        return v.model_copy(update={"id": f"{clone}+{preset}", "pitch": round(k, 3), "formant": round(min(1.16, max(.88, k ** .3)), 3)})


class Kokoro:
    m: Any = None

    def say(self, text: str, v: VoiceProfile) -> np.ndarray:
        with _lock:
            if Kokoro.m is None:
                from kokoro_onnx import Kokoro as K
                Kokoro.m = K(str(MODELS / "kokoro/kokoro-v1.0.int8.onnx"), str(MODELS / "kokoro/voices-v1.0.bin"))
            x, r = Kokoro.m.create(text, voice=self.style(v.base), speed=v.speed, lang=LANG[v.base[0]], trim=False)
        assert r == RATE
        return x.astype(np.float32)


    @staticmethod
    def style(base: str) -> np.ndarray:
        """One voice, or a blend such as am_onyx*0.6+am_fenrir*0.4. The first one sets the language."""
        mix = [(n.strip(), float(w or 1)) for n, _, w in (p.partition("*") for p in base.split("+"))]
        total: Any = sum(w * Kokoro.m.get_voice_style(n) for n, w in mix)
        return (total / sum(w for _, w in mix)).astype(np.float32)


class Chatterbox:
    """Zero-shot cloning with the MIT-licensed Chatterbox Turbo ONNX files. English."""
    s: Any = None
    tok: Any = None
    cond: dict[str, list] = {}

    def __init__(self, dtype: str = "q4"):
        self.d, self.t = MODELS / "chatterbox", dtype

    def ready(self) -> bool:
        return (self.d / f"onnx/language_model_{self.t}.onnx_data").is_file()

    def _load(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        o = ort.SessionOptions()
        o.log_severity_level = 3
        Chatterbox.s = {k: ort.InferenceSession(str(self.d / f"onnx/{k}_{self.t}.onnx"), o, providers=[p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]) for k in ("speech_encoder", "embed_tokens", "language_model", "conditional_decoder")}
        Chatterbox.tok = Tokenizer.from_file(str(self.d / "tokenizer.json"))

    def speaker(self, wav: str) -> list:
        if wav not in self.cond:
            x, _ = sf.read(wav, dtype="float32")
            self.cond[wav] = self.s["speech_encoder"].run(None, {"audio_values": x[None]})
        return self.cond[wav]

    def say(self, text: str, v: VoiceProfile, seed: int = 0, temperature: float = .7) -> np.ndarray:
        with _lock:
            if self.s is None:
                self._load()
            emb, prompt, spk, feat = self.speaker(v.reference)
            lm, ids = self.s["language_model"], np.array([self.tok.encode(self.tags(text)).ids], np.int64)
            past = {i.name: np.zeros((1, 16, 0, 64), np.float16 if "16" in i.type else np.float32) for i in lm.get_inputs() if "past_key_values" in i.name}
            rng, out, n = np.random.default_rng(seed), [6561], 0
            for step in range(min(750, 60 + 14 * len(text))):  # 25 tokens a second: a cap against run-away speech
                e = self.s["embed_tokens"].run(None, {"input_ids": ids})[0]
                if step == 0:
                    e = np.concatenate((emb, e), 1)
                n += e.shape[1]
                y, *new = lm.run(None, {"inputs_embeds": e, "attention_mask": np.ones((1, n), np.int64), "position_ids": np.arange(n - e.shape[1], n)[None], **past})
                past = dict(zip(past, new))
                z = y[0, -1].astype(np.float64)
                u = np.unique(out)
                z[u] = np.where(z[u] < 0, z[u] * 1.2, z[u] / 1.2)
                top = np.argpartition(z, -50)[-50:]
                q = np.exp((z[top] - z[top].max()) / temperature)
                tok = int(rng.choice(top, p=q / q.sum()))
                out.append(tok)
                ids = np.array([[tok]], np.int64)
                if tok == 6562:
                    break
            sp = np.concatenate([prompt, np.array([[k for k in out[1:] if k < 6561] + [4299] * 3], np.int64)], 1)
            x = self.s["conditional_decoder"].run(None, {"speech_tokens": sp, "speaker_embeddings": spk, "speaker_features": feat})[0].squeeze()
        return x.astype(np.float32)

    def tags(self, text: str) -> str:
        """Keep [laugh], [sigh] and other sounds this model knows; drop the rest so they are not read aloud."""
        return re.sub(r"\[[^\]]*\]", lambda m: m[0] if self.tok.token_to_id(m[0]) is not None else "", text)

    @staticmethod
    def unload():
        Chatterbox.s = None
        Chatterbox.cond.clear()


def _trim(x: np.ndarray) -> np.ndarray:
    """Cut the silence, so timing follows speech, and fade the ends, so nothing clicks."""
    x = x / (np.abs(x).max() or 1)
    loud = np.flatnonzero(np.abs(x) > .006)
    if len(loud):
        x = x[max(0, loud[0] - 720):loud[-1] + 2880].copy()
        n, k = min(240, len(x) // 2), min(960, len(x) // 2)
        x[:n] *= np.linspace(0, 1, n)
        x[-k:] *= np.linspace(1, 0, k)
    return x


def speak(text: str, v: VoiceProfile, seed: int = 0, emotion: str = "calm") -> tuple[np.ndarray, str]:
    speed, pitch, loud = FEEL.get(emotion, (1, 1, 1))
    rng = np.random.default_rng(seed)
    if v.kind == "clone":
        c = Chatterbox()
        if not c.ready():
            from .__main__ import cloning, fetch
            print("Fetching the voice cloning model, once (700 MB)", flush=True)
            for url, to in cloning():
                fetch(url, to)
        eng, say = "chatterbox", lambda t: resample(shift(c.say(CUE.get(emotion, "") + t, v, seed), v.pitch, v.formant), pitch)
    else:
        if not (MODELS / "kokoro/voices-v1.0.bin").is_file():
            raise FileNotFoundError("voice model missing: run `bear setup`")
        text, eng = re.sub(r"\[[^\]]*\]", "", text), "kokoro"

        def say(t):
            """No two lines alike. Pitch moves by resampling only, and speed makes up for the length it changes."""
            k = pitch * v.pitch * rng.uniform(.988, 1.012)
            x = Kokoro().say(t, v.model_copy(update={"speed": v.speed * speed / k * rng.uniform(.97, 1.03)}))
            return breathe(resample(shift(x, 1, v.formant), k), t, rng)
    parts = []
    for t in sentences(text):
        parts += [_trim(say(t)), np.zeros(int(RATE * rng.uniform(.17, .27)), np.float32)]
    if not parts:
        raise ValueError("there is nothing to say")
    x = np.concatenate(parts[:-1])
    if v.kind == "builtin":
        x = finish(x, 3 if v.base[1] == "m" else 1.5)
        x /= np.abs(x).max() or 1
    return (x * min(.95, .8 * loud)).astype(np.float32), eng


# --- sound effects and music are synthesised, so there is nothing to license ---
def effect(kind: str, seed: int = 0) -> np.ndarray:
    r = np.random.default_rng(seed)
    t = np.arange(int(RATE * (1.1 if kind != "heartbeat" else 1.3))) / RATE
    noise = r.standard_normal(len(t))
    low = np.convolve(noise, np.ones(40) / 40, "same")
    if kind == "impact":
        x = np.sin(2 * np.pi * (45 * t + 9 * (1 - np.exp(-t * 18)))) * np.exp(-t * 6) + .7 * noise * np.exp(-t * 38) + 1.5 * low * np.exp(-t * 9)
    elif kind == "whoosh":
        x = low * 3 * np.exp(-((t - .16) / .09) ** 2)
    elif kind == "heartbeat":
        x = sum(np.sin(2 * np.pi * 52 * (t - s)) * np.exp(-np.clip(t - s, 0, 9) * 16) * (t >= s) * a for s, a in ((0, 1), (.24, .7)))
    elif kind == "wind":
        x = _low(noise, 420) * np.sin(np.pi * t / t[-1]) ** 2
    else:
        return np.zeros(0, np.float32)
    return (x / (np.abs(x).max() or 1) * {"impact": .95, "whoosh": .5, "heartbeat": .55, "wind": .3}[kind]).astype(np.float32)


def _low(x: np.ndarray, hz: float) -> np.ndarray:
    return sosfilt(butter(2, hz, fs=RATE, output="sos"), x)


SCORE = {  # beats a minute, root note, chords in semitones (one a bar), brightness, drum
    "night": (74, 45, [(0, 3, 7, 14), (-4, 0, 3, 7), (3, 7, 10, 14), (-2, 2, 5, 10)], 900, .5),
    "menace": (84, 40, [(0, 3, 7, 13), (0, 3, 6, 12), (-4, 0, 3, 8), (-1, 3, 6, 11)], 650, .8),
    "dusk": (68, 48, [(0, 4, 7, 14), (-3, 0, 4, 9), (-7, 0, 5, 9), (-5, 2, 7, 11)], 1100, .25),
    "day": (92, 50, [(0, 4, 7, 12), (-5, 2, 7, 11), (-3, 0, 4, 9), (-7, 0, 5, 9)], 1500, .4)}


def music(seconds: float, mood: str, seed: int) -> np.ndarray:
    """Soft pad, plucked notes, bass and a quiet drum. Written fresh each time, and faded at both ends so clips join cleanly."""
    r, n = np.random.default_rng(seed), int(seconds * RATE)
    bpm, root, chords, bright, drum = SCORE[mood]
    beat, hz = 60 / bpm, lambda k: 440 * 2 ** ((root + k - 69) / 12)
    x, turn = np.zeros(n + RATE * 8), int(r.integers(len(chords)))

    def put(at, y):
        i = int(at * RATE)
        x[i:i + len(y)] += y[:len(x) - i]
    for bar in range(int(seconds / (4 * beat)) + 1):
        at, chord = bar * 4 * beat, chords[(bar + turn) % 4]
        t = np.arange(int((4 * beat + 1.2) * RATE)) / RATE
        env = np.minimum(1, np.minimum(t / 1.1, (t[-1] - t) / 1.2))
        pad = sum(sawtooth(2 * np.pi * hz(k + 12) * d * t + r.random() * 6) for k in chord[:3] for d in (.997, 1.003))
        put(at, _low(pad, bright) * env * .05)
        put(at, np.sin(2 * np.pi * hz(chord[0]) * t) * np.minimum(1, t / .02) * np.exp(-t * .9) * .32)
        for step in range(8):  # a sparse melody from the notes of the chord
            if r.random() < .55:
                u = np.arange(int(1.6 * RATE)) / RATE
                f = hz(chord[int(r.integers(4))] + 24)
                put(at + step * beat / 2 + r.random() * .012, (np.sin(2 * np.pi * f * u) + .3 * np.sin(4 * np.pi * f * u) * np.exp(-u * 6)) * np.minimum(1, u / .006) * np.exp(-u * 3.6) * .13 * (.6 + .4 * r.random()))
        if bar:
            for b in (0, 2.5) if drum > .3 else (0,):
                u = np.arange(int(.4 * RATE)) / RATE
                put(at + b * beat, np.sin(2 * np.pi * (46 * u + 3 * (1 - np.exp(-u * 28)))) * np.exp(-u * 9) * drum * .5)
    x, k = x[:n], min(n // 2, int(.6 * RATE))
    x[:k] *= np.linspace(0, 1, k)
    x[-k:] *= np.linspace(1, 0, k)
    return (x / (np.abs(x).max() or 1) * .5).astype(np.float32)
