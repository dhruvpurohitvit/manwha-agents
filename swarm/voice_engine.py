"""Local voices: built-in ones, consent-based clones, and pitch/formant shifting to make one voice play many roles."""
from __future__ import annotations
import json, re, threading, time
from pathlib import Path
import numpy as np, soundfile as sf, yaml
from scipy.signal import resample_poly
from . import MODELS, ROOT
from .schemas import VoiceProfile

RATE = 24000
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


class Registry:
    """Voices saved on this computer, as plain files the user can read or delete."""

    def __init__(self, root: Path = ROOT / "voices"):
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
        t = yaml.safe_load((ROOT / "config/voice_presets.yaml").read_text())
        return VoiceProfile(id=vid, kind="builtin", **t[vid if vid in t and vid != "clone_pitch" else "narrator"])

    def resolve(self, preset: str, clone: str | None) -> VoiceProfile:
        """With a clone assigned, one recorded person plays the role through pitch and formant shifts."""
        if not clone:
            return self.get(preset)
        t = yaml.safe_load((ROOT / "config/voice_presets.yaml").read_text())
        v, want = self.get(clone), t["clone_pitch"].get(preset, "own")
        k = 1.0 if want == "own" or not v.f0 else min(1.7, max(.6, want / v.f0))
        return v.model_copy(update={"id": f"{clone}+{preset}", "pitch": round(k, 3), "formant": round(min(1.16, max(.88, k ** .3)), 3)})


class Kokoro:
    m = None

    def say(self, text: str, v: VoiceProfile) -> np.ndarray:
        with _lock:
            if Kokoro.m is None:
                from kokoro_onnx import Kokoro as K
                Kokoro.m = K(str(MODELS / "kokoro/kokoro-v1.0.int8.onnx"), str(MODELS / "kokoro/voices-v1.0.bin"))
            x, r = Kokoro.m.create(text, voice=v.base, speed=v.speed, lang="en-gb" if v.base[0] == "b" else "en-us")
        assert r == RATE
        return x.astype(np.float32)


class Chatterbox:
    """Zero-shot cloning with the MIT-licensed Chatterbox Turbo ONNX files. English."""
    s = None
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
            lm, ids = self.s["language_model"], np.array([self.tok.encode(text).ids], np.int64)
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

    @staticmethod
    def unload():
        Chatterbox.s = None
        Chatterbox.cond.clear()


def speak(text: str, v: VoiceProfile, seed: int = 0) -> tuple[np.ndarray, str]:
    if v.kind == "clone":
        c = Chatterbox()
        if not c.ready():
            raise FileNotFoundError("cloning model missing: run `bear setup --clone`")
        x, eng = c.say(text, v, seed), "chatterbox"
    else:
        if not (MODELS / "kokoro/voices-v1.0.bin").is_file():
            raise FileNotFoundError("voice model missing: run `bear setup`")
        x, eng = Kokoro().say(re.sub(r"\[[^\]]*\]", "", text), v), "kokoro"
    x = shift(x, v.pitch, v.formant)
    loud = np.flatnonzero(np.abs(x) > .01)  # trim silence so timing follows speech
    if len(loud):
        x = x[max(0, loud[0] - 480):loud[-1] + 1200]
    return x / (np.abs(x).max() or 1) * .82, eng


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
        x = np.convolve(noise, np.hanning(90) / 45, "same") * np.sin(np.pi * t / t[-1]) * 1.2
    else:
        return np.zeros(0, np.float32)
    return (x / (np.abs(x).max() or 1) * {"impact": .95, "whoosh": .5, "heartbeat": .55, "wind": .3}[kind]).astype(np.float32)


def music(seconds: float, mood: str, seed: int) -> np.ndarray:
    r, n = np.random.default_rng(seed), int(seconds * RATE)
    t, x = np.arange(n) / RATE, np.zeros(n)
    root = {"night": 55.0, "menace": 49.0, "dusk": 65.41, "day": 73.42}[mood]
    for bar in range(int(seconds / 4) + 1):
        f = root * 2 ** ([0, -4, 3, -2][bar % 4] / 12)
        g = np.clip(np.minimum((t - bar * 4) / .8, (bar * 4 + 4.6 - t) / .8), 0, 1)
        for k, a in ((1, .5), (1.5, .22), (2, .25), (2.378, .16), (3, .1)):
            x += a * g * np.sin(2 * np.pi * f * k * t + r.random() * 6) * (1 + .25 * np.sin(2 * np.pi * .19 * k * t))
    beat = (t % 1.0)
    x += .55 * np.sin(2 * np.pi * (48 * beat + 3 * (1 - np.exp(-beat * 30)))) * np.exp(-beat * 9) * (t > 2)
    return (x / (np.abs(x).max() or 1) * .5).astype(np.float32)
