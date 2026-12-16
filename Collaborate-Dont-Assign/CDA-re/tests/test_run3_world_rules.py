"""World rules added after the first full run (2026-12-14). They are part of CDA (the baselines get only
the same inputs and the same output format):
- objects go from robot to robot only by PASS / RECEIVE in one room: when a robot asks for objects it
  still holds to be carried, the helper first RECEIVEs them (the request is shown as PASS), then carries;
- a robot has two hands (at most two objects in one step or one batch);
- an object that is picked up must leave the robot's hands (put down, carried or given).

Run:  python CDA-re/tests/test_run3_world_rules.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import EventLog, Plan, Robot, Step, TaskConfig  # noqa: E402
from graph import PlanGraph, summary_text, traverse  # noqa: E402
from llm import MockLLM  # noqa: E402
from render import joint_plan  # noqa: E402
from stage3_edge_proposal import candidates_from  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom"]


def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0, **kw):
    return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves, **kw)


def snack_case(picked: bool):
    """task1 (run1): fixed R1 picks up bread and apple, then asks someone to bring them."""
    cfg = TaskConfig("t", "Snack in the living room.", 10, [Robot("R1", "kitchen", False, "fixed"),
                                                           Robot("R3", "bathroom", True, "light")],
                     ROOMS + ["bathroom"])
    first = st("R1-1", "R1", "LOCAL", "pick_up" if picked else "slice", ["bread", "apple"], "kitchen", "counter",
               objects=["bread", "apple"])
    plans = {"R1": Plan("R1", ["snack"], [
                 first,
                 st("R1-2", "R1", "ASK_HELP", "bring", ["bread", "apple"], "living_room", after=["R1-1"],
                    objects=["bread", "apple"])]),
             "R3": Plan("R3", [], [])}
    plans["R3"].answers.append(st("R3-1", "R3", "HELP", "bring", ["bread", "apple"], "living_room", target="R1",
                                  origin="stage3", answers="R1-2", serves=None, objects=["bread", "apple"]))
    return cfg, plans


def run(cfg, plans, graph=None):
    llm = MockLLM(script={"graph": graph or {"select": [{"request": "R1-2", "candidate": "R3-1", "reason": "x"}]}})
    return asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))


def test_holder_hands_over_then_helper_carries():
    cfg, plans = snack_case(picked=True)
    res = run(cfg, plans)
    t = res["scenario"].times
    assert res["handovers"] == {"R1-2": "R3-1h"}
    assert t["R1-1"] < t["R1-2"] == t["R3-1h"] < t["R3-1"], t
    text, _ = joint_plan(cfg, res)
    assert "R1 [PASS] Give the bread and the apple to R3." in text, text
    assert "R3 [RECEIVE] Receive the bread and the apple from R1." in text, text
    assert "R3 [HELP] Bring the bread and the apple for R1 to the living room." in text, text
    assert "ASK_HELP" not in text and not res["held"], (text, res["held"])


def test_no_hand_over_when_the_objects_lie_on_the_counter():
    cfg, plans = snack_case(picked=False)
    res = run(cfg, plans)
    text, _ = joint_plan(cfg, res)
    assert res["handovers"] == {} and "R1 [ASK_HELP] Ask R3 to bring" in text, text


def test_hand_over_step_disappears_with_its_answer():
    cfg, plans = snack_case(picked=True)
    res = run(cfg, plans, graph={"select": [{"request": "R1-2", "candidate": None, "reason": "x"}]})
    assert "R3-1h" not in res["scenario"].alive
    assert all(d["step"] != "R3-1h" for d in res["dropped"] + res["not_selected"])


def test_adopted_proposal_also_hands_over():
    """task8 / task10 (run1): R2 proposes to bring what fixed R1 picked up, with no request from R1."""
    cfg, plans = snack_case(picked=True)
    plans["R1"].steps.pop()                                   # no ASK_HELP from R1
    a = plans["R3"].answers[0]
    a.answers, a.proposal, a.for_goal = None, True, 0
    res = run(cfg, plans, graph={"adopt": [{"proposal": "R3-1", "adopt": True, "reason": "x"}]})
    t = res["scenario"].times
    assert res["handovers"] == {"R3-1p": "R3-1h"}, res["handovers"]
    assert t["R1-1"] < t["R3-1p"] == t["R3-1h"] < t["R3-1"], t
    text, _ = joint_plan(cfg, res)
    assert "R1 [PASS] Give the bread and the apple to R3." in text, text
    assert "R3 [RECEIVE] Receive the bread and the apple from R1." in text, text
    assert not res["held"], res["held"]
    res = run(cfg, plans, graph={"adopt": [{"proposal": "R3-1", "adopt": False, "reason": "x"}]})
    assert not {"R3-1p", "R3-1h"} & set(res["scenario"].alive)


def test_object_still_held_at_the_end_is_reported():
    cfg = TaskConfig("t", "Clean up.", 10, [Robot("R3", "bathroom", True, "light")], ROOMS + ["bathroom"])
    plans = {"R3": Plan("R3", ["tidy"], [
        st("R3-1", "R3", "LOCAL", "pick_up", ["towel", "soap"], "bathroom", objects=["towel", "soap"]),
        st("R3-2", "R3", "LOCAL", "put_down", "towel", "bathroom", "rack", after=["R3-1"])])}
    g = PlanGraph(cfg, plans, candidates_from(plans))
    assert "R3 still holds soap (picked up in R3-1)" in summary_text(g, traverse(g, {}))
    res = run(cfg, plans, graph={})
    assert res["held"] == [{"robot": "R3", "step": "R3-1", "objects": ["soap"]}], res["held"]
    assert any(u["kind"] == "held" for u in res["unresolved"])


def test_three_objects_never_batched():
    cfg = TaskConfig("t", "Tidy.", 10, [Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R4": Plan("R4", ["tidy"], [
        st("R4-1", "R4", "LOCAL", "pick_up", ["laptop", "notebook"], "bedroom", objects=["laptop", "notebook"]),
        st("R4-2", "R4", "LOCAL", "pick_up", "pen", "bedroom")])}
    g = PlanGraph(cfg, plans, candidates_from(plans))
    assert traverse(g, {})["batches"] == []


def match_case():
    """task10 (run1): fixed R1 picks up the apple and asks for it to be brought (nobody answered);
    R2 separately proposed to bring the apple for R1."""
    cfg, plans = snack_case(picked=True)
    a = plans["R3"].answers[0]
    a.answers, a.proposal, a.for_goal, a.after = None, True, 0, ["R1-2"]
    return cfg, plans


def test_match_request_with_proposal():
    cfg, plans = match_case()
    from graph import PlanGraph as PG
    assert PG(cfg, plans, candidates_from(plans)).candidates["R1-2"] == []      # no Stage 3 answer
    res = run(cfg, plans, graph={"match": [{"request": "R1-2", "step": "R3-1", "reason": "same carrying"}]})
    t = res["scenario"].times
    assert res["selection"]["R1-2"] == "R3-1" and res["proposals"][0]["adopted"], res["applied_ops"]
    assert res["handovers"] == {"R1-2": "R3-1h"} and "R3-1p" not in res["scenario"].alive, res["handovers"]
    assert t["R1-1"] < t["R1-2"] == t["R3-1h"] < t["R3-1"], t
    text, _ = joint_plan(cfg, res)
    assert "R1 [PASS] Give the bread and the apple to R3." in text, text
    assert "R3 [HELP] Bring the bread and the apple for R1 to the living room." in text, text
    assert not [u for u in res["unresolved"] if u["kind"] == "unmet_request"], res["unresolved"]


def test_match_with_other_objects_is_refused():
    cfg, plans = match_case()
    # names alone may differ (the Graph LLM judges listed candidates), but this one is also in another room
    plans["R3"].answers[0].objects, plans["R3"].answers[0].room = ["towel"], "bedroom"
    res = run(cfg, plans, graph={"match": [{"request": "R1-2", "step": "R3-1", "reason": "x"}]})
    assert any(r["op"] == "match" and r["why"] == "different objects" for r in res["rejected_ops"])
    assert res["selection"]["R1-2"] is None


def test_match_with_another_robots_own_step():
    """R4 asks someone to turn on the lamp in the living room; R2 already plans to do it."""
    cfg = TaskConfig("t", "Lights.", 10, [Robot("R2", "living_room", True, "heavy"),
                                          Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R2": Plan("R2", ["light"], [st("R2-1", "R2", "LOCAL", "turn_on", "lamp", "living_room")]),
             "R4": Plan("R4", ["cozy"], [st("R4-1", "R4", "ASK_HELP", "turn_on", "lamp", "living_room")])}
    res = run(cfg, plans, graph={"match": [{"request": "R4-1", "step": "R2-1", "reason": "x"}]})
    t = res["scenario"].times
    assert t["R4-1"] == t["R2-1"], t
    text, _ = joint_plan(cfg, res)
    assert "R2 [HELP] Turn on the lamp for R4" in text and "R4 [ASK_HELP] Ask R2 to turn on the lamp." in text, text


# ----------------------------------------------------------------------------- run 1 again (2026-12-15)
def movie_case():
    """task5: R2 asks to RECEIVE "snacks", while it already carries R1's bread for R1 (different name)."""
    cfg = TaskConfig("t", "Movie.", 10, [Robot("R1", "kitchen", False, "fixed"),
                                        Robot("R2", "living_room", True, "heavy")], ROOMS)
    plans = {"R1": Plan("R1", ["snack"], [
                 st("R1-1", "R1", "LOCAL", "pick_up", "bread", "kitchen", "counter"),
                 st("R1-2", "R1", "ASK_HELP", "bring", "bread", "living_room", after=["R1-1"])]),
             "R2": Plan("R2", ["snacks ready"], [
                 st("R2-1", "R2", "RECEIVE", "receive", "snacks", "living_room", enables="R2-2"),
                 st("R2-2", "R2", "LOCAL", "put_down", "snacks", "living_room", "coffee_table", after=["R2-1"])])}
    plans["R2"].answers.append(st("R2-3", "R2", "HELP", "bring", "bread", "living_room", target="R1",
                                  origin="stage3", answers="R1-2", serves=None))
    return cfg, plans


def test_own_carrying_meets_own_receive():
    cfg, plans = movie_case()
    g = PlanGraph(cfg, plans, candidates_from(plans))
    info = traverse(g, {})
    assert info["match_candidates"] == {"R2-1": ["R2-3"]}, info["match_candidates"]
    assert "- R2-1 (R2 RECEIVE receive snacks @living_room): R2-3" in summary_text(g, info)
    res = run(cfg, plans, graph={"select": [{"request": "R1-2", "candidate": "R2-3", "reason": "x"}],
                                 "match": [{"request": "R2-1", "step": "R2-3", "reason": "snacks = bread"}]})
    t = res["scenario"].times
    assert "R2-2" in res["scenario"].alive and t["R2-2"] > t["R2-3"], t      # put down is kept, after carrying
    assert not res["uncovered"] and not res["rejected_ops"], (res["uncovered"], res["rejected_ops"])


def test_hands_over_the_limit_is_reported():
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "l")], ROOMS)
    plans = {"R1": Plan("R1", ["snack"], [
                 st("R1-1", "R1", "LOCAL", "pick_up", ["apple", "bread"], "kitchen", objects=["apple", "bread"]),
                 st("R1-2", "R1", "LOCAL", "pick_up", ["wine", "mug"], "kitchen", objects=["wine", "mug"]),
                 st("R1-3", "R1", "LOCAL", "put_down", ["apple", "bread", "wine", "mug"], "kitchen", "counter",
                    objects=["apple", "bread", "wine", "mug"])]),
             "R2": Plan("R2", [], [])}
    res = run(cfg, plans, graph={})
    assert res["over_hands"] and res["over_hands"][0]["objects"] == ["apple", "bread", "mug", "wine"], res["over_hands"]
    assert any(u["kind"] == "hands" for u in res["unresolved"])


def test_verb_that_repeats_its_object_is_rendered_once():
    from render import step_sentence
    cfg = TaskConfig("t", "x", 10, [Robot("R3", "bathroom", True, "l")], ROOMS + ["bathroom"])
    assert step_sentence(st("R3-1", "R3", "LOCAL", "check_floor", "floor", "bathroom"), cfg, {}) == "Check the floor."
    assert step_sentence(st("R3-2", "R3", "LOCAL", "make_bed", "bed", "bathroom"), cfg, {}) == "Make the bed."


def test_world_rules_are_part_of_cda_and_time_matches_the_output_format():
    """The world rules belong to CDA (the baselines get only the same inputs and output format).
    Stage 2 and Stage 3 use the same rules, and the time step matches the common output format."""
    __import__("render")                 # puts experiment/ on sys.path
    from joint_plan_format import FORMAT_SPEC
    blocks = []
    for name in ("plan_system", "propose_system"):
        text = open(os.path.join(HERE, "..", "prompts", f"{name}.txt"), encoding="utf-8").read()
        blocks.append(text.split("WORLD RULES (the same for every robot)\n", 1)[1].split("\n\n", 1)[0])
    assert blocks[0] == blocks[1] and "about one minute" in blocks[0]
    assert "about one minute" in FORMAT_SPEC


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
