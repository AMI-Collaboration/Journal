"""Fixes after the run4 results (2026-12-15).
- Stage 2 world-rule self-check: a plan that holds more than two objects at once, or puts down an
  object it never had, is sent back ONCE to the same robot; the rewrite is kept only if it is better.
- Stage 4 verify-and-repair: code checks the aligned plan (same work more than once, objects carried
  that nobody has or makes, hands, held, deadline) and the Graph LLM gets one repair round that may
  only DROP / MERGE / ORDER / MATCH / UNSELECT existing steps.
- Rendering: a verb that already names its object ("place bread on plate") names it once.

Run:  python CDA-re/tests/test_run5_repair.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import EventLog, Offer, Plan, Robot, Step, TaskConfig  # noqa: E402
from llm import MockLLM  # noqa: E402
from render import joint_plan, step_sentence  # noqa: E402
from stage2_local_plan import make_plan, rule_problems  # noqa: E402
from stage3_edge_proposal import candidates_from  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom"]


def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0, **kw):
    return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves, **kw)


# ----------------------------------------------------------------------------- Stage 2 self-check
def test_rule_problems_hands_and_put_down_without_pick():
    s = lambda i, v, o: st(f"R4-{i}", "R4", "LOCAL", v, ", ".join(o), "bedroom", objects=o)
    probs = rule_problems([s(1, "pick_up", ["dumbbell", "racket"]), s(2, "pick_up", ["ball"]),
                           s(3, "put_down", ["water bottle"])])
    assert [p[0] for p in probs] == ["R4-2", "R4-3"], probs
    assert "two hands" in probs[0][1] and "never picked up" in probs[1][1]
    ok = [s(1, "fill", ["mug"]), s(2, "put_down", ["mug"]), s(3, "pick_up", ["a", "b"]), s(4, "bring", ["a", "b"])]
    assert rule_problems(ok) == []


def test_working_on_an_object_needs_a_single_held_object():
    s = lambda i, v, o: st(f"R4-{i}", "R4", "LOCAL", v, ", ".join(o), "bedroom", objects=o)
    bad = [s(1, "pick_up", ["watering can", "cup"]), s(2, "water", ["plant"])]
    probs = rule_problems(bad)
    assert [p[0] for p in probs] == ["R4-2"] and "only one" in probs[0][1], probs
    ok = [s(1, "pick_up", ["watering can", "cup"]), s(2, "put_down", ["cup"]), s(3, "water", ["plant"])]
    assert rule_problems(ok) == []


def _plan_case(fix):
    cfg = TaskConfig("t", "Workout.", 10, [Robot("R4", "bedroom", True, "light")], ROOMS)
    offers = {"R4": Offer("R4", "bedroom", True, "light", ["pick up dumbbell"], [], ["dumbbell", "racket", "ball"])}
    bad = {"goals": ["gear"], "steps": [
        {"type": "LOCAL", "verb": "pick up", "object": ["dumbbell", "racket"]},
        {"type": "LOCAL", "verb": "pick up", "object": "ball"},
        {"type": "LOCAL", "verb": "bring", "object": ["dumbbell", "racket"], "room": "living_room"},
        {"type": "LOCAL", "verb": "bring", "object": "ball", "room": "living_room"}]}
    llm = MockLLM(script={"plan:R4": bad, "plan:R4:fix": fix})
    log = EventLog()
    return asyncio.run(make_plan(cfg, cfg.robots[0], offers, llm, log)), log


def test_stage2_rewrite_is_kept_when_it_fixes_the_rule():
    good = {"goals": ["gear"], "steps": [
        {"type": "LOCAL", "verb": "pick up", "object": ["dumbbell", "racket"]},
        {"type": "LOCAL", "verb": "bring", "object": ["dumbbell", "racket"], "room": "living_room"},
        {"type": "LOCAL", "verb": "pick up", "object": "ball"},
        {"type": "LOCAL", "verb": "bring", "object": "ball", "room": "living_room"}]}
    plan, log = _plan_case(good)
    assert [s.verb for s in plan.steps] == ["pick_up", "bring", "pick_up", "bring"]
    assert not any(s.flags for s in plan.steps)
    assert [e["kept"] for e in log.of("stage2", "rule_fix")] == ["rewrite"]


def test_stage2_first_answer_is_kept_and_flagged_when_the_rewrite_is_not_better():
    plan, log = _plan_case({"goals": [], "steps": []})
    assert plan.steps[1].verb == "pick_up" and any("world rule" in f for f in plan.steps[1].flags)
    assert [e["kept"] for e in log.of("stage2", "rule_fix")] == ["first answer"]


# ----------------------------------------------------------------------------- Stage 4 repair
def workspace_case():
    """task10 (run4): R2 (living room) and R4 (bedroom) both set up a workspace; R4 brings a drink
    that nobody has or makes; deadline 3 steps."""
    cfg = TaskConfig("t", "Set up my workspace and bring me a drink.", 3,
                     [Robot("R2", "living_room", True, "light"), Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R2": Plan("R2", ["desk", "drink"], [
                 st("R2-1", "R2", "LOCAL", "clear", "desk", "living_room"),
                 st("R2-2", "R2", "LOCAL", "turn_on", "lamp", "living_room"),
                 st("R2-3", "R2", "LOCAL", "close", "door", "living_room"),
                 st("R2-4", "R2", "ASK_HELP", "bring", "drink", "living_room", serves=1)]),
             "R4": Plan("R4", ["desk"], [
                 st("R4-1", "R4", "LOCAL", "clear", "desk", "bedroom"),
                 st("R4-2", "R4", "LOCAL", "turn_on", "lamp", "bedroom")])}
    plans["R4"].answers.append(st("R4-3", "R4", "HELP", "bring", "drink", "living_room", target="R2",
                                  origin="stage3", answers="R2-4", serves=None))
    offers = {"R2": Offer("R2", "living_room", True, "light", ["clear desk", "turn on lamp"], [], ["lamp"]),
              "R4": Offer("R4", "bedroom", True, "light", ["clear desk"], [], ["book"])}
    return cfg, plans, offers


def _run(cfg, plans, offers, repair):
    llm = MockLLM(script={"graph": {"select": [{"request": "R2-4", "candidate": "R4-3", "reason": "x"}]},
                          "repair": repair})
    return asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog(), offers=offers))


def test_repair_finds_duplicates_missing_source_and_deadline():
    cfg, plans, offers = workspace_case()
    res = _run(cfg, plans, offers, {})
    kinds = sorted({p["kind"] for p in res["repair"]["problems"]})
    assert kinds == ["deadline", "duplicate", "no_source"], res["repair"]["problems"]
    dup = [p["steps"] for p in res["repair"]["problems"] if p["kind"] == "duplicate"]
    assert ["R2-1", "R4-1"] in dup and ["R2-2", "R4-2"] in dup, dup
    assert {u["kind"] for u in res["unresolved"]} >= {"duplicate", "no_source"}


def test_repair_operations_are_verified_and_applied():
    cfg, plans, offers = workspace_case()
    res = _run(cfg, plans, offers, {
        "drop": [{"step": "R4-1", "kind": "unneeded", "reason": "one workspace"},
                 {"step": "R4-2", "kind": "unneeded", "reason": "one workspace"},
                 {"step": "R2-1", "kind": "duplicate", "duplicate_of": "R4-1", "reason": "different room"}],
        "unselect": [{"step": "R4-3", "reason": "nobody has a drink"}]})
    alive = set(res["scenario"].alive)
    assert {"R2-1", "R2-2", "R2-3"} <= alive and not {"R4-1", "R4-2", "R4-3"} & alive, alive
    rep = [a for a in res["applied_ops"] if a.get("round") == "repair"]
    assert {a["op"] for a in rep} == {"drop", "unselect"} and len(rep) == 3, rep
    assert any(r["op"] == "drop" and r["input"]["step"] == "R2-1" for r in res["rejected_ops"])
    assert not [p for p in res["problems_left"] if p["kind"] in ("duplicate", "no_source")], res["problems_left"]
    text, _ = joint_plan(cfg, res)
    assert "R4" not in text.split("### Joint Plan", 1)[1], text


def test_no_repair_call_without_problems():
    cfg = TaskConfig("t", "Wipe.", 10, [Robot("R1", "kitchen", False, "fixed")], ROOMS)
    plans = {"R1": Plan("R1", ["clean"], [st("R1-1", "R1", "LOCAL", "wipe", "counter", "kitchen")])}
    llm = MockLLM(script={"graph": {}})
    res = asyncio.run(run_stage4(cfg, plans, [], [], llm, EventLog()))
    assert res["repair"]["problems"] == [] and res["repair"]["llm_output"] is None


# ----------------------------------------------------------------------------- rendering
def test_verb_that_names_its_object_inside_is_rendered_once():
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed")], ROOMS)
    s = st("R1-2", "R1", "LOCAL", "place_bread_on_plate", "bread", "kitchen", "counter")
    assert step_sentence(s, cfg, {}) == "Place the bread on plate on the counter.", step_sentence(s, cfg, {})


# ----------------------------------------------------------------------------- run6 fixes
def test_one_step_with_more_than_two_objects_is_a_rule_problem():
    s = st("R1-1", "R1", "ASK_HELP", "bring", "coffee, bread, apple, egg", "living_room",
           objects=["coffee", "bread", "apple", "egg"])
    probs = rule_problems([s])
    assert probs and "4 objects in one step" in probs[0][1], probs


def drink_case():
    """task9 (run5): R1 hands the mug to R4, who brings it to the bedroom; R2 also asks for a
    "warm drink" that R3 brings - the same thing under another name."""
    cfg = TaskConfig("t", "Bring me something warm to drink.", 10,
                     [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "bedroom", True, "light"),
                      Robot("R3", "living_room", True, "light"), Robot("R4", "bathroom", True, "light")], ROOMS + ["bathroom"])
    plans = {"R1": Plan("R1", ["drink"], [st("R1-1", "R1", "LOCAL", "fill", "mug", "kitchen"),
                                           st("R1-2", "R1", "ASK_HELP", "bring", "mug", "bedroom", after=["R1-1"])]),
             "R2": Plan("R2", ["drink"], [st("R2-1", "R2", "RECEIVE", "receive", "warm drink", "bedroom", enables="R2-2"),
                                           st("R2-2", "R2", "LOCAL", "put_down", "warm drink", "bedroom", "nightstand")]),
             "R3": Plan("R3", [], []), "R4": Plan("R4", [], [])}
    plans["R4"].answers.append(st("R4-1", "R4", "HELP", "bring", "mug", "bedroom", target="R1", origin="stage3",
                                  answers="R1-2", serves=None))
    plans["R3"].answers.append(st("R3-1", "R3", "PASS", "give", "warm drink", "bedroom", target="R2", origin="stage3",
                                  answers="R2-1", serves=None))
    offers = {"R1": Offer("R1", "kitchen", False, "fixed", ["fill mug", "make warm drink"], [], ["mug"])}
    return cfg, plans, offers


def test_same_thing_under_two_names_is_shown_and_unselect_removes_its_own_steps():
    cfg, plans, offers = drink_case()
    graph = {"select": [{"request": "R1-2", "candidate": "R4-1", "reason": "x"},
                        {"request": "R2-1", "candidate": "R3-1", "reason": "x"}]}
    llm = MockLLM(script={"graph": graph, "repair": {"unselect": [{"step": "R2-1", "reason": "the mug is the warm drink"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog(), offers=offers))
    arr = [p for p in res["repair"]["problems"] if p["kind"] == "arrivals"]
    assert arr and set(arr[0]["steps"]) >= {"R4-1"}, res["repair"]["problems"]
    alive = set(res["scenario"].alive)
    assert "R4-1" in alive and not {"R2-1", "R2-2", "R3-1"} & alive, alive
    un = [a for a in res["applied_ops"] if a["op"] == "unselect"]
    assert un and un[0]["also_removed"] == ["R2-2"], un


def test_repair_selects_an_answer_nobody_chose():
    cfg, plans, offers = drink_case()
    llm = MockLLM(script={"graph": {"select": [{"request": "R2-1", "candidate": "R3-1", "reason": "x"}]},
                          "repair": {"select": [{"request": "R1-2", "candidate": "R4-1", "reason": "the drink is needed"},
                                                {"request": "R2-1", "candidate": None, "reason": "flip"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog(), offers=offers))
    assert any(p["kind"] == "unmet" and p["steps"] == ["R1-2"] for p in res["repair"]["problems"])
    assert res["selection"]["R1-2"] == "R4-1" and "R4-1" in res["scenario"].alive
    assert res["selection"]["R2-1"] == "R3-1"          # a decided request is not changed by repair select


def test_place_phrases():
    cfg = TaskConfig("t", "x", 10, [Robot("R2", "living_room", True, "light")], ROOMS)
    say = lambda v, o, pl: step_sentence(st("R2-1", "R2", "LOCAL", v, o, "living_room", pl), cfg, {})
    assert say("move", "dining chairs", "away_from_table") == "Move the dining chairs away from table."
    assert say("move", "sofa", "living_room") == "Move the sofa in the living room."
    assert say("put_down", "plate", "coffee_table") == "Put down the plate on the coffee table."


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
