"""`bear bench`: makes one real clip and prints what this computer really did. Nothing in the report is estimated."""
from __future__ import annotations
import json, platform, statistics, threading, time
from pathlib import Path
from .hardware_profiler import probe, read_gpu

SENTENCE = "A lighthouse keeper finds a phone that rings only when a ship is about to sink."


def watch(stop: threading.Event, seen: list[float]) -> None:
    while not stop.wait(.25):
        _, total, free, _ = read_gpu()
        seen.append(total - free)


def bench(folder: Path, mode: str = "clip", say=print) -> dict:
    from .parallax_animator import speed
    from .swarm_runner import Swarm
    if (folder / "board.db").exists():
        raise SystemExit(f"{folder} already holds a run. Choose a new folder with --project, so old work is not counted.")
    p, seen, stop = probe(), [], threading.Event()
    before = p.vram_total_gb - p.vram_free_gb
    s = Swarm(folder, p, say=say)
    s.plan(mode, SENTENCE)
    threading.Thread(target=watch, args=(stop, seen), daemon=True).start()
    t = time.time()
    try:
        ok = s.run()
        film = s.episode(s.lore.about()["title"]) if s.manifests() else {"seconds": 0}
    finally:
        stop.set()
    wall = time.time() - t
    rows = s.b.con.execute("SELECT kind, seconds, attempts, error FROM tasks WHERE status='done'").fetchall()
    by = {k: [r["seconds"] for r in rows if r["kind"] == k and r["seconds"]] for k in ("lore", "board", "art", "voice", "move")}
    errors = [r["note"] or "" for r in s.b.con.execute("SELECT note FROM log").fetchall()]  # a retry that worked is still counted
    out = {
        "film_drawing": speed(p.width, p.height, p.fps),
        "computer": f"{platform.system()} {platform.machine()}, {p.cores} cores, {p.ram_gb} GB memory", "card": f"{p.gpu_name}, {p.vram_total_gb} GB", "tier": p.tier.value,
        "finished": ok, "panels": len(by["art"]), "minutes_from_sentence_to_film": round(wall / 60, 2), "film_seconds": round(film["seconds"], 1),
        "seconds_per_panel_painted": round(statistics.median(by["art"]), 2) if by["art"] else None, "slowest_panel": round(max(by["art"]), 2) if by["art"] else None,
        "seconds_for_story": round(sum(by["lore"] + by["board"]), 1), "seconds_per_line_spoken": round(statistics.median(by["voice"]), 2) if by["voice"] else None,
        "seconds_per_panel_moving": round(statistics.median(by["move"]), 2) if by["move"] else None,
        "card_memory_before_gb": round(before, 2), "card_memory_peak_gb": round(max(seen), 2) if seen and p.vram_total_gb else None,
        "out_of_memory_errors": sum("memory" in e.lower() and "out" in e.lower() for e in errors), "redone_tasks": sum(r["attempts"] > 1 for r in rows), "failed_tasks": len(s.b.dead())}
    (folder / "benchmark.json").write_text(json.dumps(out, indent=1), encoding="utf8")
    return out
