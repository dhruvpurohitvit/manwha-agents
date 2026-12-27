"""Look at the machine once at boot and choose how hard to push it."""
from __future__ import annotations
import os, subprocess
from dataclasses import dataclass
import psutil, yaml
from . import ROOT
from .schemas import Tier


@dataclass(frozen=True)
class Profile:
    tier: Tier
    gpu_name: str
    vram_total_gb: float
    vram_free_gb: float
    ram_gb: float
    cores: int
    gpu_slots: int
    cpu_workers: int
    art_workers: int
    llm: str
    ctx: int
    width: int
    height: int
    fps: int
    multiplex: bool
    driver: str = ""


def read_gpu() -> tuple[str, float, float, str]:
    """The largest NVIDIA card: name, total and free memory in GB, driver version."""
    try:
        import pynvml as nv
        nv.nvmlInit()
        try:
            best = max((nv.nvmlDeviceGetHandleByIndex(i) for i in range(nv.nvmlDeviceGetCount())), key=lambda h: nv.nvmlDeviceGetMemoryInfo(h).total)
            m, text = nv.nvmlDeviceGetMemoryInfo(best), lambda x: x.decode() if isinstance(x, bytes) else x
            return text(nv.nvmlDeviceGetName(best)), m.total / 2**30, m.free / 2**30, text(nv.nvmlSystemGetDriverVersion())
        finally:
            nv.nvmlShutdown()
    except Exception:  # no NVIDIA card or driver
        return "none", 0.0, 0.0, ""


def nvenc() -> str:
    """Empty when this card really encodes video, checked with eight small frames. Otherwise the reason."""
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30", "-frames:v", "8", "-pix_fmt", "yuv420p", "-c:v", "h264_nvenc", "-f", "null", "-"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=30)
    except FileNotFoundError:
        return "FFmpeg is missing"
    except subprocess.TimeoutExpired:
        return "the test took over 30 seconds"
    return "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["unknown error"])[0]


def classify(vram_gb: float, table: dict) -> Tier:
    return next(Tier(k) for k, v in table.items() if vram_gb < v["max_vram_gb"])


def probe(force: str | None = None, vram_gb: float | None = None) -> Profile:
    table = yaml.safe_load((ROOT / "config/hardware_profiles.yaml").read_text())
    name, total, free, driver = read_gpu()
    if vram_gb is not None:
        name, total, free = "simulated", vram_gb, vram_gb
    force = force or os.getenv("BEAR_TIER")
    tier = Tier(force) if force else classify(total, table)
    v = {k: x for k, x in table[tier.value].items() if k != "max_vram_gb"}
    ram, cores = psutil.virtual_memory().total / 2**30, psutil.cpu_count() or 1
    # Never ask for more workers than the processor or memory can feed (about 1.5 GB each).
    v["cpu_workers"] = max(1, min(v["cpu_workers"], cores - 1 or 1, int(ram // 3) or 1))
    return Profile(tier=tier, gpu_name=name, vram_total_gb=round(total, 2), vram_free_gb=round(free, 2), ram_gb=round(ram, 1), cores=cores, driver=driver, **v)
