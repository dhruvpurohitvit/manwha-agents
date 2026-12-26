"""Throwaway: paints a few test panels on GitHub's computers."""
import sys, time; sys.path.insert(0, ".")
from pathlib import Path
from swarm import visual, write_image
from swarm.schemas import *
def sh(i, look, outfit, model, hair, top): return CharacterSheet(id=i, name=i.title(), role="x", model=model, voice="narrator", look=look, outfit=outfit, tint={"hair": hair, "top": top})
C = {"kim": sh("kim", "a lean young man with messy black hair and a scar through one eyebrow", "worn dark grey hooded jacket", "Sakurada_Fumiriya", "#23222e", "#3a3f4a"),
     "chung": sh("chung", "a middle-aged man with slicked-back grey hair", "black three-piece suit, red tie", "Sakurada_Fumiriya", "#8a8d96", "#22242c"),
     "elena": sh("elena", "a young woman with long silver hair", "navy field jacket with a torn collar", "Sendagaya_Shino", "#c3cad8", "#33456f")}
c = lambda i, pose, e: CastMember(id=i, pose=pose, emotion=e)
J = {"close_m": dict(framing="close", location="alley", mood="night", cast=[c("kim", "stand", "determined")], line="You should have run."),
     "close_f": dict(framing="close", location="corridor", mood="dusk", cast=[c("elena", "stand", "afraid")], line="He is still alive."),
     "menace": dict(framing="close", location="alley", mood="menace", angle="low", cast=[c("chung", "stand", "smug")]),
     "medium_f": dict(framing="medium", location="rooftop", mood="night", cast=[c("elena", "stance", "angry")]),
     "duo": dict(framing="medium", location="street", mood="dusk", angle="low", cast=[c("kim", "stance", "angry"), c("chung", "stand", "calm")]),
     "wide": dict(framing="wide", location="alley", mood="dusk", angle="low", cast=[c("kim", "punch", "angry")])}
n = sys.argv[1]; t = time.time(); e = visual.Painted(False)
k = J[n]
if "line" in k: k["speaker"] = k["cast"][0].id
try:
    r = e.draw(PanelBlueprint(index=0, seconds=3, seed=5, **k), 1280, 720, Path("out") / n, C)
    write_image(f"out/{n}.png", visual.flatten(r["layers"], "flat" if "flat" in r["layers"] else "ch", "fx"))
    if "ch_open" in r["layers"]: write_image(f"out/{n}_open.png", visual.flatten(r["layers"], "ch_open"))
    Path(f"out/{n}.txt").write_text(f"{n} {time.time()-t:.0f}s whole={r['whole']}\n")
finally: e.close()
