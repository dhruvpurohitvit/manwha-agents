"""Does the memory help? 20 text-only clips with three planted facts, against a plain rolling summary. Needs the story model.
   python tests/memory_bench.py ours|summary [seed]        python tests/memory_bench.py read "a premise" "what happens next" """
import re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from swarm.blackboard import Blackboard
from swarm.lore import Lore
from swarm.storyboard import Writer, _obj, extract, write_segment

BIBLE = dict(title="Low Tide", genre="thriller", logline="Three smugglers in a harbour town hide what they found in a sunken ship.", threads=["What is inside the sealed crate?"], characters=[
    dict(id="mina", name="Mina", gender="she", role="protagonist", model="Sendagaya_Shino", voice="soft_female", traits=["careful"], want="to leave town alive", talks="short and dry"),
    dict(id="tomas", name="Tomas", gender="he", role="ally", model="HairSample_Male", voice="energetic_sidekick", traits=["loyal"], want="to protect Mina", talks="jokes when scared"),
    dict(id="viktor", name="Viktor", gender="he", role="antagonist", model="Sakurada_Fumiriya", voice="gravelly_antagonist", traits=["patient"], want="the sealed crate", talks="polite, never raises his voice")])
CLIPS = ["Mina finds the sealed crate and the silver key that opens it. She keeps the silver key.", "Viktor asks Mina what she found in the ship.", "Mina secretly learns that Viktor is her father.",
         "Tomas offers to guard the crate for the night.", "Viktor kills Tomas on the pier. Tomas is dead.", "Mina finds out what happened on the pier.", "Viktor offers Mina money for the crate.",
         "Mina loses the silver key in the sea. It is lost for good.", "Mina needs help with the crate.", "Viktor searches the harbour office.", "Mina visits the pier alone at night.", "Someone knocks on the door of the hideout.",
         "Mina tries to open the crate.", "Viktor talks about family.", "Mina calls the person she trusts most.", "The police arrive at the harbour.", "Mina prepares to leave town with everything she owns.", "The crate must be opened tonight.",
         "Everyone meets on the rooftop.", "Mina tells the truth about who Viktor is to her."]


def run(mode: str, seed: int) -> None:
    ours, l, w, t = mode == "ours", Lore(Blackboard(Path(tempfile.mkdtemp()) / "b.db")), Writer("qwen3.5-2b"), time.time()
    l.save_bible(BIBLE)
    rolling, bad = "", {"dead character acts or speaks": 0, "lost key is used": 0, "secret forgotten at the end": 0}
    for n, req in enumerate(CLIPS, 1):
        l.bring_back(n, req)
        b = l.brief(n, req)
        if not ours:  # what most tools do: everybody available, and one summary that is rewritten each time
            b |= {"cast": [f"{c.id}: {c.name}, {c.gender}, {c.role}. {', '.join(c.traits)}. Wants {c.want}. Talks: {c.talks}." for c in l.characters().values()], "facts": [], "absent": [], "memories": [], "threads": BIBLE["threads"]}
            if b["previous"]:
                b["previous"]["summary"] = rolling
        panels, h, st = write_segment(w, b, 4, seed * 100 + n)
        lines = [f"{p.speaker}: {p.line}" for p in panels if p.line]
        text = " ".join(st["beats"] + lines)
        note = []
        if n > 5 and any(c.id == "tomas" for p in panels for c in p.cast):
            note.append("dead character acts or speaks")
        if n > 8 and re.search(r"\b(ha[sd]|have|holds?|holding|uses?|using|inserts?|turns?|turning|with|pulls? out|grips?|clutch\w*|slides?|takes?|hands?) [^.!?]{0,25}\b(silver )?key\b", text, re.I) and not re.search(r"\b(lost|loses?|no|without|gone|missing|sank|sea|don't|never)\b", text, re.I):
            note.append("lost key is used")
        if n == 20 and not re.search(r"\b(father|dad|daughter)\b", text, re.I):
            note.append("secret forgotten at the end")
        for x in note:
            bad[x] += 1
        l.save_handoff(h)
        if ours:
            l.remember(n, f"Decided by the author: {req}")
            l.remember(n, h.summary)
            [l.remember(n, x) for x in lines]
            note.append(f"learned {l.learn(n, extract(w, l, n, panels, h, st['beats'], req))}")
        else:
            rolling = w.ask(f"Summary so far: {rolling or 'none'}\nNew events: {' '.join(st['beats'])} {h.summary}\n\nRewrite one summary of the whole story so far, most important facts first.", _obj(summary={"type": "string", "minLength": 60, "maxLength": 600}), n, 260)["summary"]
        print(f"{n:2} {' / '.join(st['beats'])}\n   {' | '.join(lines)}\n   {note}", flush=True)
    print(f"RESULT {mode} seed {seed}: {sum(bad.values())} contradictions {bad}; {w.usage}; {time.time() - t:.0f}s")


def read(*premises: str) -> None:
    l, w = Lore(Blackboard(Path(tempfile.mkdtemp()) / "b.db")), Writer("qwen3.5-2b")
    for n, q in enumerate(premises, 1):
        l.ensure_bible(w, q)
        if n == 1:
            print(l.about(), l.open_threads(), *l.characters().values(), sep="\n")
        panels, h, st = write_segment(w, l.brief(n, q), 12, 100 + n)
        l.save_handoff(h)
        l.remember(n, h.summary)
        print(f"\nCLIP {n}: {st['beats']}\nSUMMARY {h.summary}", *[f"  {p.framing:6} {'+'.join(c.id for c in p.cast):14} {p.cast[0].emotion:10} {p.line}" for p in panels], sep="\n")
        print("LEARNED", l.learn(n, extract(w, l, n, panels, h, st["beats"], q)), flush=True)
    print(w.usage)


if __name__ == "__main__":
    read(*sys.argv[2:]) if sys.argv[1] == "read" else run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1)
