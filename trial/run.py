"""Throwaway: 2D-only panels, painted from words and one reference drawing per person."""
import sys, time; sys.path.insert(0, ".")
from pathlib import Path
from swarm import visual, write_image
from swarm.schemas import *
def sh(i, look, body, face, outfit): return CharacterSheet(id=i, name=i.title(), role="x", voice="narrator", look=look, body=body, face=face, outfit=outfit)
C = {c.id: c for c in [
 sh("tae", "a 24-year-old Korean man with messy black hair", "tall and lean, long arms, hunched shoulders", "long narrow face, sharp jaw, tired dark brown eyes, split lip", "a worn olive bomber jacket over a grey hoodie, black jeans"),
 sh("bora", "a 30-year-old Korean woman with a short dark red bob", "short and muscular, broad shoulders", "round face, strong cheekbones, dark eyes, a burn scar on the left cheek", "a black leather apron over a white tank top, bandaged hands"),
 sh("goh", "a 62-year-old Korean man, bald with a grey beard", "enormous and heavy, thick neck, big belly", "wide square face, small dark eyes, broken nose", "an open burgundy silk shirt, gold chain, black trousers"),
 sh("min", "a 9-year-old Korean boy with a bowl cut of black hair", "small and very thin", "round face, big dark eyes, missing front tooth", "an oversized yellow raincoat, red rubber boots")]}
c = lambda i, e: CastMember(id=i, emotion=e)
W = "Seoul, South Korea, 2024"
J = {"eyes": dict(framing="extreme_close", mood="night", place="the alley", action="Tae's eyes widen as he recognises somebody", cast=[c("tae", "shocked")]),
 "over": dict(framing="over_shoulder", mood="dusk", place="a small noodle kitchen", action="Goh blocks the door while Bora faces him and grips a cleaver", cast=[c("bora", "angry"), c("goh", "calm")], speaker="bora", line="Move."),
 "talk": dict(framing="close", mood="dusk", place="a hospital corridor", action="Bora turns her head and speaks over her shoulder", cast=[c("bora", "sad")], speaker="bora", line="You were late."),
 "kick": dict(framing="action", angle="low", mood="menace", place="the roof of a parked bus", action="Tae jumps off the roof and swings a duffel bag down at the viewer", cast=[c("tae", "determined")]),
 "crowd": dict(framing="medium", mood="night", place="a street food market", action="Min hides behind Bora's apron and points at somebody", cast=[c("bora", "determined"), c("min", "afraid")], speaker="min", line="That is the man.")}
n = sys.argv[1]; k = J[n]; out = Path("out"); a = visual.Artist(out / "cards"); T = {}
try:
    for m in k["cast"]:
        t = time.time(); a.card(C[m.id]); T["card " + m.id] = round(time.time() - t)
    t = time.time(); r = a.draw(PanelBlueprint(index=0, seconds=3, seed=5, **k), 1280, 720, out / n, C, W); T[n] = round(time.time() - t); T["like"] = r["likeness"]; T["faces"] = r["faces"]
finally: a.close()
[f.rename(out / f"{n}-{f.name}") for f in (out / n).iterdir()]; (out / n).rmdir()
(out / "cards").rename(out / f"cards-{n}"); (out / f"{n}.txt").write_text(str(T) + "\n")
