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
J = {"wide": dict(framing="wide", angle="high", mood="night", place="a steep narrow alley of old brick houses under tangled power lines", action="Tae walks alone through heavy rain with a duffel bag", cast=[c("tae", "calm")]),
 "close": dict(framing="close", angle="low", mood="menace", place="a basement gambling room", action="Goh leans forward out of the dark and smiles with cigarette smoke around his face", cast=[c("goh", "smug")]),
 "eyes": dict(framing="extreme_close", mood="night", place="the alley", action="Tae's eyes widen as he recognises somebody", cast=[c("tae", "shocked")]),
 "over": dict(framing="over_shoulder", mood="dusk", place="a small noodle kitchen", action="Goh's huge back blocks the door while Bora faces him and grips a cleaver", cast=[c("bora", "angry"), c("goh", "calm")]),
 "fight": dict(framing="action", angle="dutch", mood="night", place="a flooded parking garage", action="Bora drives her fist into Goh's jaw, water and teeth fly", cast=[c("bora", "angry"), c("goh", "shocked")]),
 "duo": dict(framing="medium", mood="day", place="a bus stop beside a convenience store", action="Tae kneels and zips up the raincoat of Min, who looks away", cast=[c("tae", "sad"), c("min", "afraid")]),
 "kid": dict(framing="medium", angle="low", mood="dusk", place="the roof edge of an apartment block", action="Min holds out a brass key at arm's length towards the viewer", cast=[c("min", "determined")])}
n = sys.argv[1]; k = J[n]; out = Path("out"); a = visual.Artist(out / "cards"); T = {}
try:
    for m in k["cast"]:
        t = time.time(); a.card(C[m.id]); T["card " + m.id] = round(time.time() - t)
    t = time.time(); a.draw(PanelBlueprint(index=0, seconds=3, seed=5, **k), 1280, 720, out / n, C, W); T[n] = round(time.time() - t)
finally: a.close()
(out / n / "panel.png").rename(out / f"{n}.png"); (out / n).rmdir(); (out / f"{n}.txt").write_text(str(T) + "\n")
