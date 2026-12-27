import re
import pytest
from swarm import ROOT
from swarm.blackboard import Blackboard
from swarm.lore import Lore
from swarm.schemas import Fact, StoryStateHandoff
from swarm.storyboard import Writer, alike, beats_schema, extract, finish_panel, gbnf, people, shown, stage, structure, tell, write_segment

QUIET = {"facts": [], "answered": [], "question": ""}


class Fake:
    """Stands in for the model: returns prepared forms in order."""
    kind, usage = "llama", {}

    def __init__(self, *out):
        self.out, self.asked = list(out), []

    def ask(self, user, schema, seed, limit, heat=.75):
        gbnf(schema)
        self.asked.append(user)
        return self.out.pop(0)


def person(name, gender, role):
    return dict(name=name, gender=gender, role=role, job="Clerk", trait="patient", wants="To keep the plant", talks="Short and dry", hair="black", top="green", wears="Work overalls", age="middle-aged", mark="round glasses")


BIBLE = dict(title="Leaf", today="yes", world="A tired office", genre="comedy", logline="Two rivals hide one plant.", questions=["Who sent the plant?", "Why does the boss hate plants?"],
             cast=[person("Asha", "she", "protagonist"), person("Ravi", "he", "antagonist"), person("Mr. Bose", "he", "ally")])



def who(others=(), **names):
    return dict(names={n: {"is": k, "who": n, "gender": g} for n, (k, g) in names.items()}, others=[dict(who=w, gender=g, name=n) for w, g, n in others])


def plan(places, segment=1):
    parts = structure(12 if len(places) == 4 else 6, segment, segment > 1)
    say = ["Asha hides the green plant quickly.", "Ravi drops a brass key loudly.", "Bose shouts about missing money.", "Someone burns every old letter."]
    return dict(answer="The boss lost his garden.", beats={x: dict(event=e, place=p, stage="alley", mood="night") for x, e, p in zip(parts, say, places)}, believed="The plant is safe.", truth="Ravi already took it.", question="Who has it", summary="Asha hides it.")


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
    assert all((ROOT / f"renderer/models/{x.model}.vrm").is_file() and re.fullmatch("#[0-9a-f]{6}", x.tint["hair"]) for x in c.values())
    assert c["asha"].model == "Darkness_Shibu" and {c["ravi"].model, c["bose"].model} == {"HairSample_Male", "Sakurada_Fumiriya"}  # nobody gets the wrong body
    assert lore.about()["title"] == "Leaf" and len(lore.open_threads()) == 2
    lore.ensure_bible(Fake(), "something else")  # a second clip never asks again


def test_a_repeated_name_is_changed_not_dropped(tmp_path):
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(Fake(WHO, {**BIBLE, "cast": [person("Asha", "she", "protagonist"), person("Asha Two", "she", "ally"), person("Ravi", "he", "antagonist")]}), "x")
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
    P = lambda a, l="": dict(actor=a, feels="calm", pose="stand", line=l)
    head = plan(["The tea room", "The road", "The tea room"], 2)
    w = Fake(head, dict(panels=[P(*x) for i in range(3) for x in (("asha", f"Where is it {i}?"), ("bose", f"Not here {i}."))]))
    panels, _, _ = write_segment(w, lore.brief(2, "The key"), 6, 1)
    assert not any(c.id == "ravi" for p in panels for c in p.cast) and not any(p.framing == "clash" for p in panels)


def test_empty_lists_are_allowed_by_the_grammar():
    g = gbnf({"type": "array", "items": {"enum": [1, 2]}, "minItems": 0, "maxItems": 2})
    assert "root ::=" in g and ")? " in g and gbnf(beats_schema(["hook"]))


def test_painter_is_told_who_was_invented_and_where():
    from types import SimpleNamespace as N
    from swarm.lore import describe
    from swarm.schemas import CastMember, PanelBlueprint
    from swarm.visual import Painted
    look = describe(dict(age="old", gender="she", hair="silver", mark="an eye patch"))
    p = PanelBlueprint(index=0, seconds=2, framing="close", location="alley", cast=[CastMember(id="mora", emotion="angry")])
    t = Painted.words(None, p, {"mora": N(look=look, outfit="a patched sailor coat")}, "a floating harbour town")
    assert "an old woman with silver hair and an eye patch, wearing a patched sailor coat" in t and "detailed alley that belongs in a floating harbour town" in t


def test_a_narrated_line_keeps_only_the_speech():
    raw = dict(framing="close", angle="eye", location="street", mood="night", speaker="leo", sfx="none", cast=[dict(id="leo", pose="stand", emotion="calm")], line="Leo grabbed Sarah's arm and whispered, 'Get a hold of yourself,'.")
    assert finish_panel(raw, 0, 1, {"leo"}, None).line == "Get a hold of yourself."


def test_invented_people_do_not_share_a_face_mark(lore):
    marks = [x.look.split(" and ")[-1] for x in lore.characters().values()]
    assert marks[0] == "round glasses" and len(set(marks)) == 3
    assert "\\U0010FFFF" in gbnf(beats_schema(["hook"]))  # English letters only


def test_the_users_own_people_are_used(tmp_path):
    f = Fake(who([("A judge", "he", "Invented"), ("His cat", "he", "मिनी")], José=("character", "he"), Lee=("character", "he")),
             {**BIBLE, "cast": [person(n, "he", r) for n, r in (("José", "protagonist"), ("Lee", "ally"), ("Sam", "antagonist"), ("मिनी", "ally"))]})
    l = Lore(Blackboard(tmp_path / "b.db"))
    l.ensure_bible(f, "José cooks for a judge with मिनी and Lee")
    assert [c.name for c in l.characters().values()] == ["José", "Lee", "Sam", "मिनी"] and "person_d" in l.characters()
    assert "Invented" not in f.asked[1]  # a name the user never wrote


def test_somebody_new_can_join_later(lore):
    assert lore.join(Fake(), 2, "Asha hides the plant from Ravi") == []  # nobody new, so the model is not asked
    f = Fake(who(Tomas=("character", "he"), Asha=("character", "she")), person("Tomas", "he", "ally"))
    assert lore.join(f, 2, "Tomas the gardener catches Asha") == ["Tomas"]
    assert set(lore.characters()) == {"asha", "ravi", "bose", "tomas"} and any("Tomas" in c for c in lore.brief(2, "x")["cast"])


def test_cut_text_ends_at_a_whole_part():
    from swarm.lore import whole
    assert whole("A grey coat, long boots, a hat with a br", 40) == "A grey coat, long boots"
    assert whole("one very long phrase without any commas he", 42) == "one very long phrase without any commas"
    assert whole("a red scarf.", 60) == "a red scarf"


def test_an_answer_that_copies_the_instructions_is_asked_again(monkeypatch):
    out = [dict(line="Lines name real things from this story, Asha."), dict(line="Pick a small brass key now."), dict(line="Asha hides the plant from Ravi.")]
    monkeypatch.setattr(Writer, "_ask", lambda self, *a: out.pop(0))
    w = Writer("none")
    assert w.ask("STORY: Asha hides the plant from Ravi\n\nPick a small brass key", {}, 1, 9)["line"].startswith("Asha") and not out  # story words are fine


def test_a_clip_does_not_stay_in_one_set_or_all_red(lore):
    P = dict(actor="asha", feels="angry", pose="stand")
    f = Fake(plan(["Noodle kitchen"] * 4), plan(["Noodle kitchen", "The kitchen", "Harbour road", "The kitchen"]), dict(panels=[{**P, "to": "Ravi", "line": f"Line {i} {k}."} for k in "abcd" for i in range(3)]))
    brief = lore.brief(1, "Asha hides the plant")
    brief["series"]["genre"] = "action"
    panels, h, st = write_segment(f, brief, 12, 1)
    assert {p.location for p in panels} == {"bedroom", "street"} and sum(p.mood == "menace" for p in panels) == 2
    assert st["parts"][0] == "hook" and st["parts"][-1] == "cliff" and h.question == "Who has it?" and not h.answered
    assert [p.index for p in panels if p.peak] == [st["parts"].index("reversal") * 3 + 2] and panels[-1].line


def test_every_later_clip_pays_an_old_question_and_is_built_differently(lore):
    for n in range(3, 31):
        for k in range(1, 5):
            parts = structure(n, k, k > 1)
            assert parts[0] == "hook" and parts[-1] == "cliff" and len(parts) * 2 <= n + 1 and (n < 12 or k == 1 or "payoff" in parts)
    assert len({tuple(structure(24, k, True)) for k in range(3)}) == 3
    lore.save_handoff(StoryStateHandoff(segment=1, summary="Asha hid it."))
    f = Fake(plan(["The road", "The kitchen", "The road", "The kitchen"], 2), dict(panels=[dict(actor="asha", feels="calm", pose="stand", line=f"Line {i} {k}.") for k in "abcd" for i in range(3)]))
    old = lore.open_threads()
    _, h, st = write_segment(f, lore.brief(2, "Asha runs"), 12, 1)
    assert h.answered == old[0] and "payoff" in st["parts"] and old[0] in f.asked[0]


def test_people_and_places_follow_the_users_words():
    got = people(Fake(who([("a critic", "he", "critic"), ("Oskar, a chef", "he", "")], Mei=("character", "he"), Oskar=("character", "he"), Norway=("place", "he"))), "Mei hides her pan from Oskar in Norway, and a critic laughs")
    assert [(x["name"], x["gender"]) for x in got] == [("Mei", "she"), ("Oskar", "he"), ("", "he")]
    assert stage("The rooftop of the flower shop", "alley") == "rooftop" and stage("Mei's table", "alley") == "alley"


def test_a_clip_opens_with_the_users_sentence_and_uses_the_rest(lore):
    off, on = plan(["The road", "The kitchen"] * 2), plan(["The road", "The kitchen"] * 2)
    on["beats"]["cliff"]["event"] = "Ravi sells the tractor to Bose."
    panels = dict(panels=[dict(actor="Asha", to="Mr. Bose", feels="calm", pose="stand", line=f"Line {i} {k}.") for k in "abcd" for i in range(3)])
    f = Fake(off, on, panels)
    got, _, st = write_segment(f, lore.brief(1, "Asha waters a plant. Ravi sells the tractor."), 12, 1)
    assert st["beats"][0] == "Asha waters a plant." and "tractor" in st["beats"][-1] and not f.out
    assert "Ravi already took it." in f.asked[-1] and {c.id for p in got for c in p.cast} == {"asha", "bose"}  # names in the form, ids in the panels


def test_nearly_the_same_line_counts_as_the_same():
    assert alike("Stop touching that sugar!", "That's it! Stop touching that sugar!") and not alike("Where is the key?", "The key is in my coat.")


def test_the_victim_is_not_in_the_cast():
    f = who([("The clockmaker", "he", ""), ("the apprentice", "she", "")])
    f["others"][0]["state"], f["others"][1]["state"] = "dead", "alive"
    assert [p["who"] for p in people(Fake(f), "The clockmaker is found dead by the apprentice")] == ["the apprentice"]
