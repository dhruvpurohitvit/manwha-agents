import json
import pytest
from swarm.blackboard import Blackboard
from swarm.lore import Lore
from swarm.schemas import Fact, StoryStateHandoff
from swarm.storyboard import WORDS, Writer, alike, beats_schema, extract, fault, finish_panel, gbnf, people, rhythm, same_place, shown, structure, tell, write_segment

QUIET = {"facts": [], "answered": [], "question": ""}


class Fake:
    """Stands in for the model: returns prepared forms in order."""
    kind, usage, better = "llama", {}, None

    def __init__(self, *out):
        self.out, self.asked = list(out), []

    def ask(self, user, schema, seed, limit, heat=.75):
        gbnf(schema)
        self.asked.append(user)
        if "script doctor" in user:  # hands the draft back, or the prepared rewrite
            keys = list(schema["properties"])
            return dict(zip(keys, self.better or [""] * len(keys)))
        return self.out.pop(0)


def person(name, gender, role, colour="black", job="Clerk"):
    return dict(name=name, gender=gender, role=role, job=job, trait="patient", wants="To keep the plant", talks="Short and dry", age=44, origin="Indian", build={"black": "slim", "red": "heavy"}.get(colour, "lean"), hair="jet-black", cut="short",
                face="Round face, brown eyes", top_colour=colour, top="shirt", legs_colour="navy blue", legs="jeans", shoes_colour="white", shoes="sneakers", badge="office key card")


def panel(who, line, to="Ravi", does="lifts the pot"):
    return dict(who=who, feels="calm", does=does, to=to, line=line)


# Lines that answer each other and never repeat.
TALK = ["Where did you put it?", "Behind your chair, obviously.", "My chair has no behind.", "Then somebody moved the wall.", "Bose measures everything twice.", "He never measured me.", "Give back that brass key.", "It opens nothing you own.",
        "Except the tea cupboard.", "So you do drink tea.", "Only on stolen mornings.", "Friday counts double, then."]

THINGS = "lamp cup rope spoon ladder mirror drum kite brick candle basket whistle".split()
DOES = [f"lifts one {x}" for x in THINGS]


def scene(n=12, a="Asha", b="Ravi"):
    return dict(panels=[panel((a, b)[i % 2], TALK[i], (b, a)[i % 2], DOES[i]) for i in range(n)])


BIBLE = dict(title="Leaf", today="yes", world="A tired office", genre="comedy", logline="Two rivals hide one plant.", questions=["Who sent the plant?", "Why does the boss hate plants?"],
             cast=[person("Asha", "she", "protagonist"), person("Ravi", "he", "antagonist", "red"), person("Mr. Bose", "he", "ally", "grey")])



def who(others=(), **names):
    return dict(names={n: {"is": k, "who": n, "gender": g} for n, (k, g) in names.items()}, others=[dict(who=w, gender=g, name=n) for w, g, n in others])


def plan(places, segment=1):
    parts = structure(12 if len(places) == 4 else 6, segment, segment > 1)
    say = ["Asha hides the green plant quickly.", "Ravi drops a brass key loudly.", "Bose shouts about missing money.", "Someone burns every old letter."]
    return dict(answer="The boss lost his garden.", beats={x: dict(event=e, place=p, mood="night") for x, e, p in zip(parts, say, places)}, truth="Ravi already took it.", question="Who has it", summary="Asha hides it.")


@pytest.fixture(autouse=True)
def one_scene(monkeypatch):
    monkeypatch.setattr("swarm.storyboard.SCENE", 12)  # the stand-in writer answers a clip of 12 panels in one go


WHO = who([("A clerk", "she", "")])


@pytest.fixture
def lore(tmp_path):
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(Fake(WHO, BIBLE), "Two workers hide a plant")
    return l


def test_any_story_gets_its_own_cast(lore):
    c = lore.characters()
    assert set(c) == {"asha", "ravi", "bose"}
    assert len({x.voice for x in c.values()}) == 3
    assert c["asha"].look.startswith("a 44-year-old woman, slim build, Indian") and c["ravi"].outfit == "red shirt, charcoal jeans, white sneakers" and c["bose"].body and c["bose"].face
    assert lore.about()["title"] == "Leaf" and len(lore.open_threads()) == 2
    lore.ensure_bible(Fake(), "something else")  # a second clip never asks again


def test_a_repeated_name_is_changed_not_dropped(tmp_path):
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(Fake(WHO, {**BIBLE, "cast": [person("Asha", "she", "protagonist"), person("Asha Two", "she", "ally", "red"), person("Ravi", "he", "antagonist", "blue")]}), "x")
    assert set(l.characters()) == {"asha", "mira", "ravi"} and l.characters()["mira"].name == "Mira"


def test_without_a_model_the_user_is_told(tmp_path):
    with pytest.raises(RuntimeError, match="bear setup"):
        Lore(Blackboard(tmp_path / "b.db")).ensure_bible(Writer("none"), "x")


def F(s, p, v):
    return {**QUIET, "facts": [dict(subject=s, predicate=p, value=v)]}


def test_learning_over_time(lore):
    now = lambda n: [f"{f.subject} {f.predicate} {f.object}" for f in lore.facts(n)]
    lore.learn(1, F("asha", "has", "the brass key"))
    assert lore.learn(2, F("asha", "has", "brass key")) == []  # known in other words
    lore.learn(3, F("asha", "injury", "Broken wrist"))
    assert "asha injury Broken wrist" in lore.brief(4, "x")["facts"][0]
    lore.learn(5, F("asha", "injury", "healed"))
    lore.learn(6, F("asha", "lost", "Brass key"))
    assert "asha has the brass key" in now(6) and "asha has the brass key" not in now(7) and not any("injury" in x for x in now(6))
    assert lore.learn(7, F("ghost", "has", "a map")) == []
    lore.learn(8, F("ravi", "status", "dead"))
    assert lore.absent(8) == set() and lore.absent(9) == {"ravi"}
    assert lore.learn(9, F("ravi", "status", "alive")) == []
    b = lore.brief(9, "Ravi walks in")
    assert not any(c.startswith("ravi") for c in b["cast"]) and "ravi is dead" in tell(b)
    lore.learn(9, {**QUIET, "answered": ["Who sent the plant?"], "question": "Who has the key now?"})
    assert lore.open_threads() == ["Why does the boss hate plants?", "Who has the key now?"]


def test_what_a_clip_may_change(lore):
    lore.learn(0, F("asha", "has", "The brass key"))
    h = StoryStateHandoff(segment=1, summary="Asha argues with Ravi about the plant.")
    form = lambda: dict(status={"asha": "dead", "bose": "missing", "ravi": "dead"}, items={"x": "no longer"}, new=[dict(subject="ravi", predicate="knows", value="Asha took the plant"), dict(subject="ravi", predicate="injury", value="Shock"), dict(subject="ravi", predicate="has", value="The secret")], answered=[2, 9], question="")
    r = extract(Fake(form()), lore, 1, [], h, ["Asha hides the dead plant."])
    assert [f["predicate"] for f in r["facts"]] == ["knows"] and r["answered"] == []
    r = extract(Fake(form()), lore, 1, [], h, ["Asha dies. Ravi dies. Asha hands over the key."])  # the model may not kill the hero
    assert [(f["subject"], f["predicate"]) for f in r["facts"]][:2] == [("ravi", "status"), ("asha", "lost")]
    r = extract(Fake(form()), lore, 1, [], h, ["Rain."], "Asha loses the brass key. The shelf kills Ravi.")
    lore.learn(1, r)
    assert lore.absent(2) == {"ravi"} and lore.learn(2, F("bose", "has", "The brass key")) == []
    assert "nobody has it" in lore.brief(3, "x")["facts"][0]
    lore.bring_back(3, "Ravi comes back from the dead")
    assert lore.absent(3) == set() and lore.absent(2) == {"ravi"}


@pytest.mark.parametrize("text,dead", [("Viktor kills Tomas on the pier.", {"Tomas"}), ("Tomas is dead.", {"Tomas"}), ("Viktor wants to kill Tomas.", set()), ("Tomas almost dies.", set()), ("Mina sees Viktor's hands on the dead Tomas.", {"Tomas"}), ("The plant died. Tomas laughs.", set())])
def test_who_died(text, dead):
    assert {n for n in ("Viktor", "Tomas", "Mina") if shown(n, "dead", text)} == dead


def test_dead_people_stay_out_and_comedy_has_no_punch(lore):
    lore.add_fact(Fact(subject="ravi", predicate="status", object="dead", since=2))
    w = Fake(plan(["The tea room", "The road", "The tea room"], 2), scene(6, "Asha", "Mr. Bose"))
    w.out[-1]["panels"][1]["does"] = "kicks the desk"
    panels, _, _ = write_segment(w, lore.brief(2, "The key"), 6, 1)
    assert not any(c.id == "ravi" for p in panels for c in p.cast) and not any(p.framing == "action" for p in panels) and panels[1].noise == "THUD"


def test_empty_lists_are_allowed_by_the_grammar():
    g = gbnf({"type": "array", "items": {"enum": [1, 2]}, "minItems": 0, "maxItems": 2})
    assert "root ::=" in g and ")? " in g and gbnf(beats_schema(["hook"]))


def test_a_narrated_line_keeps_only_the_speech():
    raw = dict(framing="close", angle="eye", mood="night", speaker="leo", sfx="none", cast=[dict(id="leo", emotion="calm")], line="Leo grabbed Sarah's arm and whispered, 'Get a hold of yourself,'.")
    assert finish_panel(raw, 0, 1, {"leo"}, None).line == "Get a hold of yourself."


def test_two_people_who_look_the_same_are_invented_again(tmp_path):
    twins = {**BIBLE, "cast": [person("Asha", "she", "protagonist"), person("Ravi", "he", "antagonist"), person("Bose", "he", "ally", "grey")]}
    l, f = Lore(Blackboard(tmp_path / "b.db")), Fake(WHO, twins, BIBLE)
    l.ensure_bible(f, "Two workers hide a plant")
    assert not f.out and len({x.outfit for x in l.characters().values()}) == 3
    assert "\\U0010FFFF" in gbnf(beats_schema(["hook"]))  # English letters only


def test_the_users_own_people_are_used(tmp_path):
    f = Fake(who([("A judge", "he", "Invented"), ("His cat", "he", "मिनी")], José=("character", "he"), Lee=("character", "he")),
             {**BIBLE, "cast": [person(n, "he", r, h) for n, r, h in (("José", "protagonist", "black"), ("Lee", "ally", "red"), ("Sam", "antagonist", "blue"), ("मिनी", "ally", "white"))]})
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(f, "José cooks for a judge with मिनी and Lee")
    assert [c.name for c in l.characters().values()] == ["José", "Lee", "Sam", "मिनी"] and "person_d" in l.characters()
    assert "Invented" not in f.asked[1]  # a name the user never wrote


def test_somebody_new_can_join_later(lore):
    assert lore.join(Fake(), 2, "Asha hides the plant from Ravi") == lore.join(Fake(), 2, "Continue from the last moment.") == []  # nobody new, so the model is not asked
    f = Fake(who(Tomas=("character", "he"), Asha=("character", "she")), person("Tomas", "he", "ally"))
    assert lore.join(f, 2, "Tomas the gardener catches Asha") == ["Tomas"]
    assert set(lore.characters()) == {"asha", "ravi", "bose", "tomas"} and any("Tomas" in c for c in lore.brief(2, "x")["cast"])


def test_cut_text_ends_at_a_whole_part():
    from swarm.lore import whole
    assert whole("A grey coat, long boots, a hat with a br", 40) == "A grey coat, long boots"
    assert whole("one very long phrase without any commas he", 42) == "one very long phrase without any commas"
    assert whole("a red scarf.", 60) == "a red scarf"


def test_an_answer_that_copies_the_instructions_is_asked_again(monkeypatch):
    out = [dict(line="Use he or she as given, Asha."), dict(line="Pick a small brass key now."), dict(line="Asha hides the plant from Ravi.")]
    monkeypatch.setattr(Writer, "_ask", lambda self, *a: out.pop(0))
    w = Writer("none")
    assert w.ask("STORY: Asha hides the plant from Ravi\n\nPick a small brass key", {}, 1, 9)["line"].startswith("Asha") and not out  # story words are fine


def test_shots_vary_and_red_light_is_rare(lore):
    f = Fake(plan(["Noodle kitchen with a red stove", "Kitchen with the red stove", "Harbour road", "The road at the harbour"]), scene())
    for i, x in enumerate(f.out[-1]["panels"]):
        x |= {"feels": "angry", "does": f"throws {THINGS[i]} {THINGS[-i]}s at Ravi"}
    brief = lore.brief(1, "Asha hides the plant")
    brief["series"]["genre"] = "action"
    steps = []
    panels, h, st = write_segment(f, brief, 12, 1, note=steps.append)
    assert steps == ["plan", "dialogue", "shots"] and {p.place for p in panels} == {"Noodle kitchen with a red stove", "Harbour road"} and 0 < sum(p.mood == "menace" for p in panels) <= 2
    assert all(a.framing != b.framing for a, b in zip(panels, panels[1:])) and 0 < sum(p.framing == "action" for p in panels) <= 2
    assert all({c.id for c in p.cast} == {"asha", "ravi"} for p in panels if p.framing == "wide" and "Asha" in p.action and "Ravi" in p.action)
    assert all(p.action.startswith(("Asha ", "Ravi ")) and len(p.action) <= 180 for p in panels) and panels[0].framing == "wide" and panels[0].delivery == "narration"
    assert st["parts"][0] == "hook" and st["parts"][-1] == "cliff" and h.question == "Who has it?" and not h.answered
    assert [p.index for p in panels if p.peak] == [st["parts"].index("reversal") * 3 + 2] and panels[-1].line


def test_every_length_starts_strong_and_never_frames_two_neighbours_alike():
    for n in range(2, 31):
        for k in range(1, 7):
            parts = structure(n, k, k > 1)
            flat = [x for p in rhythm(parts, n, k, k) for x in p]
            assert len(flat) == n and flat[0][0] in ("wide", "extreme_close") and flat[-1][1] == "speaks"
            assert all(a[0] != b[0] for a, b in zip(flat, flat[1:]))


def test_every_later_clip_pays_an_old_question_and_is_built_differently(lore):
    for n in range(3, 31):
        for k in range(1, 5):
            parts = structure(n, k, k > 1)
            assert parts[0] == "hook" and parts[-1] == "cliff" and len(parts) * 2 <= n + 1 and (n < 12 or k == 1 or "payoff" in parts)
    assert len({tuple(structure(24, k, True)) for k in range(3)}) == 3
    lore.save_handoff(StoryStateHandoff(segment=1, summary="Asha hid it."))
    f = Fake(plan(["The road", "The kitchen", "The road", "The kitchen"], 2), scene())
    old = lore.open_threads()
    _, h, st = write_segment(f, lore.brief(2, "Asha runs"), 12, 1)
    assert h.answered == old[0] and "payoff" in st["parts"] and old[0] in f.asked[0]


def test_people_and_places_follow_the_users_words():
    got = people(Fake(who([("a critic", "he", "critic"), ("Oskar, a chef", "he", "")], Mei=("character", "he"), Oskar=("character", "he"), Norway=("place", "he"))), "Mei hides her pan from Oskar in Norway, and a critic laughs")
    assert [(x["name"], x["gender"]) for x in got] == [("Mei", "she"), ("Oskar", "he"), ("", "he")]



def test_a_clip_opens_with_the_users_sentence_and_uses_the_rest(lore):
    f = Fake(plan(["The road", "The kitchen"] * 2), scene(12, "Asha", "Mr. Bose"))
    got, _, st = write_segment(f, lore.brief(1, "Asha waters a plant. Ravi sells the tractor."), 12, 1)
    assert st["beats"][0] == "Asha waters a plant." and st["beats"][2] == "Ravi sells the tractor." and not f.out
    assert "Ravi already took it." in f.asked[1] and {c.id for p in got for c in p.cast} == {"asha", "bose"}  # names in the form, ids in the panels


def test_nearly_the_same_line_counts_as_the_same():
    assert alike("Stop touching that sugar!", "That's it! Stop touching that sugar!") and not alike("Where is the key?", "The key is in my coat.")


def test_the_victim_is_not_in_the_cast():
    f = who([("The clockmaker", "he", ""), ("the apprentice", "she", "")])
    f["others"][0]["state"], f["others"][1]["state"] = "dead", "alive"
    assert [p["who"] for p in people(Fake(f), "The clockmaker is found dead by the apprentice")] == ["the apprentice"]


def test_the_script_doctor_keeps_only_lines_without_a_fault(lore):
    f = Fake(plan(["The tea room", "The road"] * 2), scene(), scene())
    f.out[1]["panels"][1]["line"] = "Asha hides the green plant quickly."  # the picture already shows it
    f.out[1]["panels"][5]["line"] = " ".join(["word"] * 15)
    f.better = ["", "", "My chair faces north, Ravi.", "Behind your chair, obviously."] + [""] * 8
    panels, _, _ = write_segment(f, lore.brief(1, "Asha hides the green plant."), 12, 1)
    lines = [p.line for p in panels]
    assert "My chair faces north, Ravi." in lines and lines.count("Behind your chair, obviously.") <= 1  # a better line replaces the draft, a repeated one does not
    assert not any("green plant" in x or len(x.split()) > WORDS for x in lines)
    assert "[only says what the picture shows" in f.asked[2] and f"[longer than {WORDS} words]" in f.asked[2]


def test_faults():
    before = [dict(kind="speaks", who="Asha", line="Where is the key?", scene=True)]
    ok = lambda line, who="Ravi", **k: fault(line, who, "Asha", "opens the red box", "Bose shouts about money.", before, **k)
    assert ok("In a safe place, unlike you.") == "" and "before" in ok("Where is the key now?") 
    assert "picture" in ok("Opens the red box!") and "fact" in ok("I have the brass key.", lost=["brass key"]) and "instructions" in ok("Lines name real things from this story.")


def test_a_place_keeps_its_words():
    b = [dict(place=p, mood="day") for p in ("A bakery with a blue door", "the blue door of the bakery.", "Harbour wall", "The bakery, blue door")]
    same_place(b)
    assert [x["place"] for x in b] == ["A bakery with a blue door"] * 2 + ["Harbour wall", "A bakery with a blue door"]


@pytest.mark.parametrize("first,second", [(22, 5), (5, 22), (22, 22), (5, 5)])
def test_part_two_goes_on_from_a_finished_part_one(tmp_path, first, second):
    def go(l, n, size, text):
        parts = structure(size, n, n > 1)
        say = ["Asha hides the green plant quickly.", "Ravi drops a brass key loudly.", "Bose shouts about missing money.", "Someone burns every old letter.", "Asha climbs out the window.", "Ravi counts seven empty jars.", "Bose locks the front gate."]
        head = dict(answer="The boss lost his garden.", truth="Ravi already took it.", beats={x: dict(event=e, place=f"Hall number{i} lamp{i}", mood="day" if n > 1 else "dusk") for i, (x, e) in enumerate(zip(parts, say))}, question=f"Who opened box {n}", summary=f"Asha hides plant {n}.")
        rows = iter([panel("Asha" if i % 2 else "Ravi", f"{a} {b} {i}?" if i % 5 == 0 else f"{a} {b} {i}.", "Ravi" if i % 2 else "Asha", f"moves thing{i} near{i}") for i in range(60) for a, b in [(f"alpha{i}", f"beta{i}")]])

        class Long(Fake):
            def ask(self, user, schema, *a, **k):
                return dict(panels=[next(rows) for _ in schema["properties"]["panels"]["each"]]) if "panels" in schema["properties"] else super().ask(user, schema, *a, **k)
        f = Long(head, head)
        l.join(f, n, text)
        got = write_segment(f, l.brief(n, text), size, 100 + n)
        l.save_handoff(got[1])
        return got[0], f
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(Fake(WHO, BIBLE), "Two workers hide a plant")
    one, _ = go(l, 1, first, "Two workers hide a plant")
    l.learn(1, F("asha", "has", "a brass key"))
    f = l.checkpoint(1, tmp_path / "c.json")
    saved, sheets = f.read_text(encoding="utf8"), l.characters()
    two, w = go(l, 2, second, "Continue from the last moment.")
    assert len(one) == first and len(two) == second and l.characters() == sheets
    assert "asha has a brass key" in w.asked[0] and "Asha hides plant 1." in w.asked[0] and "Continue from" not in " ".join(w.asked)
    assert (two[0].place, two[0].mood) == (one[-1].place, "dusk")
    l.learn(2, {**QUIET, "answered": [l.open_threads()[0]], "facts": F("asha", "lost", "brass key")["facts"]})
    d = json.loads(saved)
    assert l.checkpoint(1, f).read_text(encoding="utf8") == saved == l.checkpoint(1, tmp_path / "again.json").read_text(encoding="utf8")  # later parts change nothing in it
    assert [c["voice"] for c in d["characters"]] == [c.voice for c in sheets.values()] and d["handoff"]["place"] == one[-1].place and len(d["open"]) == 2 and d["facts"][0]["object"] == "a brass key"


def test_only_the_users_words_make_somebody_not_human():
    from swarm.lore import describe
    p = person("Pip", "he", "ally")
    assert describe(p | {"job": "A night bus driver"})["look"].startswith("a 44-year-old man, slim build") and describe(p | {"job": "a runaway drone"})["look"].startswith("a drone")


def test_people_who_are_not_in_the_text_are_left_out():
    assert [p["who"] for p in people(Fake(who([("A wise owl", "she", ""), ("night bus driver", "he", ""), ("the same passenger", "she", "")])), "A night bus driver finds that the same passenger gets on at every stop.")] == ["night bus driver", "the same passenger"]


@pytest.mark.parametrize("size", [5, 12, 22])
def test_the_users_people_and_event_are_in_the_first_picture(tmp_path, size):
    text = "A night bus driver finds that the same passenger gets on at every stop."
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(Fake(who([("night bus driver", "he", ""), ("the same passenger", "she", "")]), {**BIBLE, "cast": [person("Jun", "he", "protagonist", "red", "night bus driver"), person("Ara", "she", "antagonist", "black", "the same passenger"), person("Bo", "he", "ally", "grey")]}), text)
    parts = structure(size, 1, False)
    head = dict(truth="Ara died.", beats={x: dict(event=f"Jun{i} counts{i} coins{i}", place="Bus aisle", mood="night") for i, x in enumerate(parts)}, question="Who is she", summary="Jun drives.")
    rows = [panel("Jun" if i % 2 else "Ara", f"{chr(97 + i) * 3} {chr(97 + i) * 4} {chr(97 + i) * 5}.", "Ara" if i % 2 else "Jun", f"kicks {'Ara' if i % 2 else 'Jun'} hard{i} low{i}") for i in range(size)]

    class F2(Fake):
        def ask(self, user, schema, *a, **k):
            return dict(panels=[rows.pop(0) for _ in schema["properties"]["panels"]["each"]]) if "panels" in schema["properties"] else super().ask(user, schema, *a, **k)
    p = write_segment(F2(head, head), l.brief(1, text), size, 1)[0]
    assert "night bus driver Jun" in p[0].action and "passenger Ara" in p[0].action and "every stop" in p[0].action and {c.id for c in p[0].cast} == {"jun", "ara"} and p[0].framing != "action"
    assert not any("kicks" in x.action for x in p)  # a comedy has no brawl


@pytest.mark.parametrize("line,good", [("That's so loud and wet.", 0), ("It's too dark to see!", 0), ("The rain is cold.", 0), ("Turn off your light, I know you.", 1), ("Why is it so quiet, Asha?", 1), ("Give me the ticket.", 1)])
def test_small_talk_needs_a_target(line, good):
    assert (fault(line, "Ravi", "Asha", "", "", []) == "") == bool(good)


def test_an_action_fits_its_framing(lore):
    f = Fake(plan(["The tea room", "The road"] * 2), scene())
    for x in f.out[1]["panels"]:
        x |= {"does": x["does"].replace("lifts one", "walks past the")}
    f.out[1]["panels"][5]["does"] = "pushes a shoulder into the face of Ravi"
    p = write_segment(f, lore.brief(1, "Asha hides the plant"), 12, 1)[0]
    assert "shoulder" not in p[5].action and all(len(x.cast) == 2 for x in p if x.framing == "over_shoulder")
    assert not any(x.framing == "extreme_close" and "walks" in x.action for x in p)


def test_the_grammar_has_no_way_to_write_code():
    ch = next(x for x in gbnf(dict(type="string", minLength=3, maxLength=9)).splitlines() if x.startswith("ch "))
    assert all(x in ch.split("]")[1] + ch.split("]")[2] for x in "_=") and '", "' in ch  # snake_case and 'to'='Ravi' cannot be written


def test_a_dress_has_no_trousers_and_the_job_shows():
    from swarm.lore import describe
    assert describe(person("Ara", "she", "ally") | {"top": "wool dress", "badge": "ticket punch"})["outfit"] == "black wool dress, white sneakers, ticket punch"


def page_plan():
    return plan(["The tea room"]) | {"beats": {x: dict(event=e, place="The tea room", mood="night") for x, e in zip(structure(5, 1, False), ["Asha hides the green plant.", "Ravi drops a brass key."])}}


def test_a_page_keeps_to_the_people_it_needs(lore):
    f = Fake(page_plan(), scene(5))
    write_segment(f, lore.brief(1, "Asha hides the plant from Ravi"), 5, 1)
    assert "only Asha and Ravi" in f.asked[0] and "HERE: only Asha and Ravi." in f.asked[1]


def test_somebody_must_ask_about_the_strange_thing(lore):
    f = Fake(page_plan(), scene(5))
    write_segment(f, lore.brief(1, "The same plant returns every morning"), 5, 1)
    assert "must be a question to Ravi about this: The same plant returns" in f.asked[2] or "must be a question to Asha about this: The same plant returns" in f.asked[2]


def test_the_dead_one_and_the_new_shape_are_nobody_else():
    from swarm.storyboard import with_names
    b = dict(cast=["a: Jo, he, protagonist. Clockmaker, curious. Wants x"])
    assert with_names("The clockmaker of an island is found dead", b, {"a": "Jo"}) == "The clockmaker of an island is found dead"
    assert with_names("The clockmaker's apprentice opens it", b, {"a": "Jo"}) == "The clockmaker's apprentice opens it" and "clockmaker Jo" in with_names("The clockmaker opens it", b, {"a": "Jo"})
    assert [p["who"] for p in people(Fake(who([("clumsy wizard", "she", ""), ("a goose", "he", ""), ("the king", "he", "")])), "A clumsy wizard turns the king into a goose")] == ["clumsy wizard", "the king"]


def test_the_painters_text_model_writes_when_it_is_there(tmp_path, monkeypatch):
    from swarm import storyboard
    monkeypatch.setattr(storyboard, "MODELS", tmp_path)
    assert Writer("painter").path.parent == tmp_path / "painter" and Writer("none").kind == "template"


def test_things_are_not_cast_and_a_drone_stays_a_drone():
    f = who([("two pastry chefs", "he", ""), ("the wedding cake", "he", "")])
    f["others"][1]["kind"] = "thing"
    assert [p["who"] for p in people(Fake(f), "Two pastry chefs bake the wedding cake")] == ["two pastry chefs"]
    names = who(Aarav=("character", "he"), Pip=("character", "he"), Kesh=("character", "he"))
    assert [p["who"] for p in people(Fake(names), "Aarav and a runaway drone called Pip flee from the raider Kesh")] == ["Aarav", "a runaway drone", "the raider"]


def test_a_colour_is_said_once():
    from swarm.lore import plain
    assert [plain(x) for x in ("white dress", "a fine robe", "short trousers", "goldsmith apron")] == ["dress", "fine robe", "trousers", "goldsmith apron"]


PLAN = """A dark werewolf drama. Kai is 19, tall and strong, with white hair and a scar over one eye. You go creative with the rest.
Chapter 1: Kai wakes in the forest with blood on his hands. His sister Mina is missing.
Chapter two - Mina's phone rings inside the police station, as in chapter 1. Kai breaks in.
And in the third chapter, Kai learns that Mina is the wolf."""


def test_a_long_plan_is_read_chapter_by_chapter():
    from swarm.storyboard import CARRY_ON, is_scene, names_in, read_plan, spread
    notes, ch = read_plan(PLAN)
    assert notes.startswith("A dark") and notes.endswith("the rest.") and [c.split()[0] for c in ch] == ["Kai", "Mina's", "Kai"]
    assert "as in chapter 1. Kai breaks in." in ch[1] and read_plan("okay first chapter I want a duel. Second chapter, he runs")[1] == ["I want a duel.", "He runs"]
    assert read_plan("A nurse finds chapter 7 of her own diary") == ("A nurse finds chapter 7 of her own diary", [])
    assert spread("A b. C d. E f.", 6) == ["A b.", CARRY_ON, "C d.", CARRY_ON, "E f.", CARRY_ON] and spread("A b. C d. E f.", 1) == ["A b. C d. E f."]
    assert is_scene("Kai wakes in the forest with blood on his hands.") and not is_scene("I want something with a werewolf and drama") and not is_scene(PLAN)
    assert {"Kai", "Mina"} <= set(names_in(PLAN))


def test_nothing_the_user_wrote_is_cut_off(tmp_path):
    import dataclasses
    from swarm.hardware_profiler import probe
    from swarm.storyboard import read_plan
    from swarm.swarm_runner import Swarm
    s = Swarm(tmp_path, dataclasses.replace(probe("TIER_CPU"), llm="none"), (320, 180))
    assert s.plan("page", PLAN) == {"mode": "page", "first": 1, "last": 3} and [u["first"] for u in s.units] == [1, 2, 3]
    texts = [json.loads(p)["text"] for p, in s.b.con.execute("SELECT payload FROM tasks WHERE kind='lore' ORDER BY segment")]
    assert " ".join(texts) == " ".join(read_plan(PLAN)[1]) and s.lore.about()["notes"].startswith("A dark werewolf")
    long = "Kai walks on. " * 100
    assert s.lore.brief(1, long)["request"] == long
    with pytest.raises(ValueError, match="letters"):
        s.plan("page", "Chapter 1: " + long * 2)
    assert s.plan("arc", "Chapter 1: He runs. Chapter 2: He falls.")["last"] == 3 + 32


def test_the_users_events_and_looks_are_kept_by_code(tmp_path):
    from swarm.blackboard import Blackboard
    from swarm.lore import Lore
    from swarm.schemas import Fact
    from swarm.storyboard import events, own_looks, read_plan
    ch = read_plan(PLAN)[1]
    assert events(ch[0]) == ["Kai wakes in the forest with blood on his hands. His sister Mina is missing."] and events(ch[1]) == ["Mina's phone rings inside the police station.", "Kai breaks in."]
    assert events("I want something with drama. You go creative.") == [] and own_looks("Kai", PLAN) == {"hair": "white", "age": 19, "build": "tall and broad"} and own_looks("Mina", PLAN) == {}
    assert own_looks("Ana", "Ana is brave. She has long, dark green hair. Bo is 40.") == {"hair": "dark green"}
    x = Lore(Blackboard(tmp_path / "b.db"))
    x.save_bible({"title": "T", "characters": [dict(id="mina", name="Mina", role="ally", voice="soft_female")]})
    x.add_fact(Fact(subject="mina", predicate="status", object="missing", since=2))
    x.bring_back(3, "Kai asks where Mina is. Mina's phone rings.")
    assert x.absent(3) == {"mina"}
    x.bring_back(3, "Kai learns that Mina is the wolf.")
    assert not x.absent(3)


def test_names_with_a_hyphen_and_genre_words():
    from swarm.storyboard import distinct, names_in, with_names
    assert names_in("Romance and secrets in Seoul. Ji-ho, 24, a tuner. Sora plays and Ji-ho freezes.") == ["Seoul", "Ji-ho", "Sora"]
    b = dict(cast=["jiho: Ji-ho, he, protagonist. a song writer, shy. Wants x"])
    assert with_names("Kai breaks in.", b, {"jiho": "Ji-ho"}) == "Kai breaks in" and with_names("Ji-ho hides the song writer award", b, {"jiho": "Ji-ho"}).endswith("writer award")
    cast = [dict(person(n, "he", "ally"), hair="black", cut="short") for n in ("A", "B", "C")]
    distinct(cast)
    assert len({c["top_colour"] for c in cast}) == len({c["cut"] for c in cast}) == 3 and all(c["top_colour"] != c["legs_colour"] for c in cast[1:])


def test_a_pronoun_after_the_second_name_is_not_about_the_first():
    f = who([], **{"Ji-ho": ("character", "he"), "Sora": ("character", "she")})
    assert [(p["name"], p["gender"]) for p in people(Fake(f), "Ji-ho, 24, a tuner. Sora is rich. She does not know that he wrote her song.")] == [("Ji-ho", "he"), ("Sora", "she")]


IDEA = "a story of a middle aged woman who is anxious and does not know what to do. one day she meets an angel, a devil and a talking monkey. it makes her more courageous, fearless and with a new purpose in life."


def test_a_whole_idea_is_told_not_pasted_into_one_picture(tmp_path):
    from swarm.storyboard import is_pitch
    assert is_pitch(IDEA) and not is_pitch("A night bus driver notices the same passenger gets on at every stop.") and not is_pitch("Kai breaks in.")
    l = Lore(Blackboard(tmp_path / "b.db"))
    cast = [person("Dora", "she", "protagonist", job="a middle aged woman"), person("Rafe", "he", "ally", "red", "an angel"), person("Luc", "he", "antagonist", "grey", "a devil"), person("Bongo", "he", "ally", "teal", "a talking monkey") | {"build": "stocky"}]
    l.ensure_bible(Fake(who([("a middle aged woman", "she", ""), ("an angel", "he", ""), ("a devil", "he", ""), ("a talking monkey", "he", "")]), {**BIBLE, "cast": cast}), IDEA)
    parts = structure(22, 1, False)
    say = ["Dora stares at a photo on her couch.", "Rafe opens the front door with a lantern.", "Luc offers Dora a black pill.", "Bongo pulls Dora towards the garden.", "Dora stands alone between two gates.", "Dora throws the black pill away.", "Dora walks into the bright street."]
    head = dict(weak="At first Dora does not dare to open the blue letter.", story="Dora is lost. Rafe finds her.", beats={x: dict(event=e, place="Her room" if i < 4 else "Garden gates", mood="day") for i, (x, e) in enumerate(zip(parts, say))}, question="Who sent Rafe", summary="Dora is brave.")
    rows = iter([(f"alpha{i} beta{i} gamma{i}.", f"moves thing{i} near{i}") for i in range(60)])

    class Free(Fake):
        def ask(self, user, schema, *a, **k):
            if "panels" not in schema["properties"]:
                return super().ask(user, schema, *a, **k)
            self.asked.append(user)
            pick = lambda x: x["properties"]["who"]["enum"]
            return dict(panels=[dict(who=pick(x)[0], feels="calm", to=pick(x)[-1], line=t, does=d) for x, (t, d) in zip(schema["properties"]["panels"]["each"], rows)])
    f = Free(head, head)
    got, _, st = write_segment(f, l.brief(1, IDEA), 22, 1)
    assert not any("courageous" in p.action or "angel" in p.action for p in got) and st["beats"] == say  # the wish is no picture
    assert [c.id for c in got[0].cast] == ["dora"] and got[0].delivery == "narration" and got[0].line.startswith("Dora")
    assert all(x in f.asked[0] for x in ("Here Rafe comes in", "Here Luc comes in", "Here Bongo comes in")) and "TRUTH" not in f.asked[0]
    scene1 = next(x for x in f.asked if "Write these" in x)
    assert "does not dare to open the blue letter" in scene1 and "Stop at the worst moment" not in "".join(f.asked) and "WHOLE STORY: Dora is lost." in scene1 and "The reader does not know yet:" in scene1 and "ALREADY SHOWN: Dora stares" in f.asked[-1]
    assert got[-1].cast[0].id == "dora"  # she has the last picture
    text = " ".join(p.line for p in got)
    assert "Rafe, an angel." in text and "Luc, a devil." in text and "Bongo, a talking monkey." in text  # everybody is introduced
    seen = [next(i for i, p in enumerate(got) if any(c.id == x for c in p.cast)) for x in ("dora", "rafe", "luc", "bongo")]
    assert seen == sorted(seen) and len(set(seen)) == 4  # one after another


def test_a_new_place_is_announced_in_a_long_part():
    from swarm.storyboard import captions
    b, talk = [dict(place=x) for x in ("Room", "Room", "Street")], [("close", "speaks"), ("medium", "speaks"), ("wide", "silent"), ("close", "speaks")]
    kinds = lambda shots: [x[0][1] for x in captions(b, shots)]
    assert kinds([list(talk) for _ in b]) == ["speaks", "speaks", "tells"] and kinds([talk[:2] for _ in b]) == ["speaks"] * 3


def test_only_people_of_the_event_are_in_its_picture():
    from swarm.storyboard import around
    b, plan = dict(cast=[]), dict(first=dict(a="Asha", r="Ravi", b="Bose"), hero="Asha")
    assert around("Ravi drops a key.", b, plan) == ["Ravi", "Asha"] and around("Asha runs.", b, plan, ["Bose", "Ravi"]) == ["Asha", "Bose"]


def test_a_bubble_never_narrates_its_own_speaker():
    from swarm.storyboard import fault
    bad = lambda line: "narrator" in fault(line, "Dora", "Ethan", "sits down", "Dora meets Ethan.", [])
    assert bad("Dora looks at Ethan, unsure but curious.") and not bad("I'm Dora. Why did you follow me, Ethan?")


def test_everybody_of_a_whole_idea_gets_an_own_beat():
    from swarm.storyboard import plot
    names = ["Rafe", "Luc", "Ethan", "Gregor", "Bongo"]
    cast = ["dora: Dora, she, protagonist. a woman, shy. Wants rest"] + [f"{x.lower()}: {x}, he, {'antagonist' if x == 'Luc' else 'ally'}. {j}, calm. Wants work" for x, j in zip(names, ("an angel", "a devil", "a lawyer", "a doctor", "a talking monkey"))]
    seen = []

    class Look(Fake):
        def ask(self, user, schema, *a, **k):
            seen.append((user, schema))
            raise RuntimeError
    b = dict(cast=cast, segment=1, previous=None, threads=[], request="a story of a shy woman who meets an angel, a devil, a lawyer, a doctor and a talking monkey. it makes her more courageous", series=dict(title="T", genre="drama", logline="A change."), facts=[], memories=[], absent=[], world="", today=True)
    try:
        plot(Look(), b, 22, 1)
    except RuntimeError:
        pass
    beats = seen[0][1]["properties"]["beats"]["properties"]
    who_enters = [x["properties"]["event"]["starts"] for x in beats.values()][1:6]
    assert who_enters == [["Rafe"], ["Ethan"], ["Gregor"], ["Bongo"], ["Luc"]]  # in the user's order, the troublemaker last


def test_the_first_words_of_an_opening_are_a_question():
    from swarm.storyboard import ASKS, shot_schema, tidy
    lines = [x["properties"].get("line", {}).get("starts") for x in shot_schema([("wide", "silent"), ("close", "speaks"), ("medium", "speaks")], [["Asha", "Ravi"]] * 3, asks=True)["properties"]["panels"]["each"]]
    assert lines == [None, ASKS["starts"], None] and tidy("Why do you get on at every stop", "Asha") == "Why do you get on at every stop?" and tidy("What a day.", "Asha") == "What a day."
