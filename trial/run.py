"""Throwaway: paints one panel of a chapter on GitHub's computers."""
import json, sys, time; sys.path.insert(0, ".")
from pathlib import Path
from swarm import visual
from swarm.schemas import *
d = json.loads(Path("trial/chapter.json").read_text()); n = int(sys.argv[1]); t = time.time()
C = {c["id"]: CharacterSheet(**c) for c in d["cast"]}
out = Path("out") / f"p{n:03d}"; e = visual.Painted(False)
try:
    r = e.draw(PanelBlueprint(**d["panels"][n]), 1280, 720, out, C, d["world"])
finally: e.close()
keep = {Path(f).name for f in r["layers"].values()}
r["layers"] = {k: Path(f).name for k, f in r["layers"].items()}; r["took"] = round(time.time() - t)
(out / "art.json").write_text(json.dumps(r))
for f in out.iterdir():
    if f.name not in keep | {"art.json"}: f.unlink()
