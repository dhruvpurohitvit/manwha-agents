"""Speaking instead of typing. The sound is turned into text on this computer's processor and is never kept."""
from __future__ import annotations
import os, threading
from pathlib import Path
from typing import Any
import yaml
from . import MODELS, ROOT
from .hardware_profiler import Profile

RATE = 16000
state: dict = {"busy": False, "error": ""}
_lock = threading.Lock()
_model: Any = None
_timer: threading.Timer | None = None


def _models() -> dict:
    return yaml.safe_load((ROOT / "config/models.yaml").read_text())["listen"]


def _folder(m: dict) -> Path:
    return MODELS / "listen" / m["repo"].split("/")[1]


def choose(p: Profile) -> dict:
    """The large model hears names better, but it must fit beside the painter, whose weights also wait in memory."""
    return _models()["large" if p.ram_gb >= 30 and p.cores >= 8 else "small"]


def ready() -> Path | None:
    return next((_folder(m) for m in reversed(_models().values()) if all((_folder(m) / f).is_file() for f in m["files"])), None)


def get(p: Profile) -> None:
    from .__main__ import fetch
    m = choose(p)
    for f in m["files"]:
        fetch(f"https://huggingface.co/{m['repo']}/resolve/main/{f}", _folder(m) / f)


def get_later(p: Profile) -> None:
    """The same download in the background, for the button in the studio."""
    with _lock:
        if state["busy"]:
            return
        state.update(busy=True, error="")

    def work():
        try:
            get(p)
        except Exception as e:
            state["error"] = f"The download stopped: {e}. Try again and it carries on from there."
        finally:
            state["busy"] = False
    threading.Thread(target=work, daemon=True).start()


def about(p: Profile) -> dict:
    m = choose(p)
    have = sum(f.stat().st_size for f in _folder(m).glob("*")) if state["busy"] else 0
    return {"ready": bool(ready()), "mb": m["mb"], "got": min(99, round(have / m["mb"] / 1e4)), **state}


def warm():
    """Load the model while the person is still speaking. It is dropped two minutes after its last use, because the painter needs the memory."""
    global _model, _timer
    d = ready()
    if not d:
        raise FileNotFoundError("Speaking needs one more download first.")
    with _lock:
        if _timer:
            _timer.cancel()
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(str(d), device="cpu", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4))
        _timer = threading.Timer(120, _drop)
        _timer.daemon = True
        _timer.start()
        return _model


def _drop() -> None:
    global _model
    with _lock:
        _model = None


def hear(x) -> str:
    """Mono sound at 16 kHz -> text. Silence gives an empty text."""
    parts, _ = warm().transcribe(x, language="en", beam_size=2, vad_filter=True, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in parts).strip()
