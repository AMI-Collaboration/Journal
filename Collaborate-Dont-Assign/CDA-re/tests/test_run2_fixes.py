"""Fixes from the second real run (2026-12-13 21:30, task1 / task4).

- An object list written as one string ("bread, apple, tomato, egg") is several objects.
- A DROP that would also remove later steps (R4 "move to" -> put down -> give ...) is refused.
- The same object moved by two steps (R3 brings the plate, R1 gives the plate) is listed as a conflict.

Run:  python CDA-re/tests/test_run2_fixes.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import EventLog, Plan, Robot, Step, TaskConfig, as_objects  # noqa: E402
from graph import PlanGraph, summary_text, traverse  # noqa: E402
from llm import MockLLM  # noqa: E402
from stage3_edge_proposal import candidates_from  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom"]


def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0, **kw):
    return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves, **kw)


def test_object_list_in_one_string():
    assert as_objects("bread, apple, tomato and egg") == ["bread", "apple", "tomato", "egg"]
    assert as_objects(["laptop", "pen"]) == ["laptop", "pen"]
    assert as_objects("wine bottle") == ["wine bottle"]


def test_drop_keeps_steps_that_only_come_after_it():
    """Dropping R4's empty "move to" step keeps put down (it only came after it) instead of
    removing the whole chain; put down now waits for pick up."""
    cfg = TaskConfig("t", "Move the laptop to the living room.", 10, [Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R4": Plan("R4", ["laptop is in the living room"], [
        st("R4-1", "R4", "LOCAL", "pick_up", "laptop", "bedroom"),
        st("R4-2", "R4", "LOCAL", "move_to", "", "living_room", after=["R4-1"], flags=["object is missing"]),
        st("R4-3", "R4", "LOCAL", "put_down", "laptop", "living_room", after=["R4-2"])])}
    llm = MockLLM(script={"graph": {"drop": [{"step": "R4-2", "kind": "unneeded", "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    alive, t = res["scenario"].alive, res["scenario"].times
    assert "R4-2" not in alive and "R4-3" in alive and t["R4-3"] > t["R4-1"], (alive, t)
    assert not res["rejected_ops"]


def test_drop_that_removes_needed_steps_is_refused():
    """Dropping a request that another step needs (enables) would remove that step too: refused."""
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "l")], ROOMS)
    plans = {"R1": Plan("R1", ["bread"], [st("R1-1", "R1", "LOCAL", "slice", "bread", "kitchen")]),
             "R2": Plan("R2", ["eat"], [
                 st("R2-1", "R2", "RECEIVE", "receive", "bread", "living_room", target="R1", enables="R2-2"),
                 st("R2-2", "R2", "LOCAL", "put_down", "bread", "living_room", after=["R2-1"])])}
    plans["R1"].answers.append(st("R1-2", "R1", "PASS", "give", "bread", "kitchen", target="R2",
                                  after=["R1-1"], origin="stage3", answers="R2-1", serves=None))
    llm = MockLLM(script={"graph": {"select": [{"request": "R2-1", "candidate": "R1-2", "reason": "x"}],
                                    "drop": [{"step": "R2-1", "kind": "unneeded", "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert any(r["op"] == "drop" and "would also remove R2-2" in r["why"] for r in res["rejected_ops"]), res["rejected_ops"]


def test_fixed_robot_working_elsewhere_is_dropped_by_rule():
    """task1 (22:10): fixed R1 'put down bread in the living room', then PASS bread after it."""
    cfg = TaskConfig("t", "Snack in the living room.", 10, [Robot("R1", "kitchen", False, "fixed"),
                                                           Robot("R2", "living_room", True, "light")], ROOMS)
    plans = {"R1": Plan("R1", ["snack"], [
                 st("R1-1", "R1", "LOCAL", "pick_up", "bread", "kitchen"),
                 st("R1-2", "R1", "LOCAL", "put_down", "bread", "living_room", after=["R1-1"],
                    flags=["capability: fixed robot working outside its room (living_room)"])]),
             "R2": Plan("R2", ["snack"], [
                 st("R2-1", "R2", "RECEIVE", "receive", "bread", "living_room", target="R1", enables="R2-2"),
                 st("R2-2", "R2", "LOCAL", "put_down", "bread", "living_room", "coffee_table", after=["R2-1"])])}
    plans["R1"].answers.append(st("R1-3", "R1", "PASS", "give", "bread", "kitchen", target="R2",
                                  after=["R1-2"], origin="stage3", answers="R2-1", serves=None))
    llm = MockLLM(script={"graph": {"select": [{"request": "R2-1", "candidate": "R1-3", "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    alive, t = res["scenario"].alive, res["scenario"].times
    assert "R1-2" not in alive and {"R1-3", "R2-2"} <= set(alive), alive
    assert t["R1-3"] > t["R1-1"] and t["R2-2"] > t["R1-3"], t
    assert any(d["step"] == "R1-2" and "by rule" in d["why"] for d in res["dropped"]), res["dropped"]


def test_duplicate_drop_across_rooms_is_refused():
    cfg = TaskConfig("t", "Lights.", 10, [Robot("R2", "living_room", True, "heavy"),
                                          Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R2": Plan("R2", ["light"], [st("R2-1", "R2", "LOCAL", "turn_on", "lamp", "living_room")]),
             "R4": Plan("R4", ["light"], [st("R4-1", "R4", "LOCAL", "turn_on", "lamp", "bedroom")])}
    llm = MockLLM(script={"graph": {"drop": [{"step": "R4-1", "kind": "duplicate", "duplicate_of": "R2-1",
                                              "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert "R4-1" in res["scenario"].alive


def test_object_moved_twice_is_a_conflict():
    cfg = TaskConfig("t", "Bring the plate to the living room.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "kitchen", True, "light"),
        Robot("R3", "bathroom", True, "light")], ROOMS + ["bathroom"])
    plans = {
        "R1": Plan("R1", ["plate is in the living room"], [
            st("R1-1", "R1", "LOCAL", "put_down", "plate", "kitchen", "counter"),
            st("R1-2", "R1", "ASK_HELP", "bring", "plate", "living_room", after=["R1-1"])]),
        "R2": Plan("R2", ["get the plate"], [
            st("R2-1", "R2", "RECEIVE", "receive", "plate", "kitchen", target="R1", enables=None)]),
        "R3": Plan("R3", ["help"], []),
    }
    plans["R1"].answers.append(st("R1-3", "R1", "PASS", "give", "plate", "kitchen", target="R2",
                                  origin="stage3", answers="R2-1", serves=None))
    plans["R3"].answers.append(st("R3-1", "R3", "HELP", "bring", "plate", "living_room", target="R1",
                                  origin="stage3", answers="R1-2", serves=None))
    g = PlanGraph(cfg, plans, candidates_from(plans))
    info = traverse(g, {})
    text = summary_text(g, info)
    assert "plate moved more than once (keep one): R" in text, text


# ----------------------------------------------------------------------------- third real run (21:37)
def own_dup_case():
    cfg = TaskConfig("t", "Gather the work things in the living room.", 10, [
        Robot("R2", "living_room", True, "light"), Robot("R3", "bathroom", True, "heavy")], ROOMS + ["bathroom"])
    plans = {
        "R2": Plan("R2", ["towel is in the living room"], [
            st("R2-1", "R2", "ASK_HELP", "move", "towel", "living_room", target="R3")]),
        "R3": Plan("R3", ["move the towel"], [st("R3-1", "R3", "LOCAL", "move", "towel", "living_room")]),
    }
    plans["R3"].answers.append(st("R3-2", "R3", "HELP", "move", "towel", "living_room", target="R2",
                                  after=["R3-1"], origin="stage3", answers="R2-1", serves=None))
    return cfg, plans


def test_same_robot_same_work_is_a_duplicate_and_can_be_dropped():
    cfg, plans = own_dup_case()
    g = PlanGraph(cfg, plans, candidates_from(plans))
    text = summary_text(g, traverse(g, {}))
    assert "R3-1 (move towel) | R3-2 (move towel, answer to R2-1) - same robot, same work" in text, text
    llm = MockLLM(script={"graph": {"select": [{"request": "R2-1", "candidate": "R3-2", "reason": "x"}],
                                    "drop": [{"step": "R3-1", "kind": "duplicate", "duplicate_of": "R3-2",
                                              "reason": "same work"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert "R3-1" not in res["scenario"].alive and "R3-2" in res["scenario"].alive
    assert not res["rejected_ops"] and not res["uncovered"], (res["rejected_ops"], res["uncovered"])


def test_drop_of_unadopted_proposal_is_not_an_error():
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "l")], ROOMS)
    plans = {"R1": Plan("R1", ["bread is ready"], [st("R1-1", "R1", "LOCAL", "slice", "bread", "kitchen")]),
             "R2": Plan("R2", ["sofa"], [st("R2-1", "R2", "LOCAL", "push", "sofa", "living_room")])}
    plans["R2"].answers.append(st("R2-2", "R2", "HELP", "bring", "bread", "living_room", target="R1",
                                  origin="stage3", proposal=True, for_goal=0, serves=None))
    llm = MockLLM(script={"graph": {"adopt": [{"proposal": "R2-2", "adopt": False, "reason": "x"}],
                                    "drop": [{"step": "R2-2", "kind": "duplicate", "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert not res["rejected_ops"], res["rejected_ops"]
    assert res["proposals"][0]["adopted"] is False


def test_group_word_object_is_flagged_not_removed():
    from stage2_local_plan import read_step
    cfg, _ = own_dup_case()
    f, flags = read_step({"type": "LOCAL", "verb": "move", "object": "personal items", "room": "living_room",
                          "serves": 0}, 0, cfg.robot("R3"), cfg, 1, 1)
    assert f["objects"] == ["personal items"] and any("group word" in x for x in flags), flags


# ----------------------------------------------------------------------------- fourth real run (21:51)
def test_proposal_with_other_names_waits_for_the_goal_work():
    """R2 proposed to bring "snacks, drinks" for R1 goal 0, while R1 made bread and wine."""
    cfg = TaskConfig("t", "Prepare something for the guests.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "heavy")], ROOMS)
    plans = {"R1": Plan("R1", ["snacks and drinks are ready"], [
                 st("R1-1", "R1", "LOCAL", "slice", "bread", "kitchen"),
                 st("R1-2", "R1", "LOCAL", "pour from", "wine bottle", "kitchen")]),
             "R2": Plan("R2", ["seating"], [st("R2-1", "R2", "LOCAL", "arrange", "chairs", "living_room")])}
    plans["R2"].answers.append(st("R2-2", "R2", "HELP", "bring", ["snacks", "drinks"], "living_room", target="R1",
                                  origin="stage3", proposal=True, for_goal=0, serves=None,
                                  objects=["snacks", "drinks"]))
    llm = MockLLM(script={"graph": {"adopt": [{"proposal": "R2-2", "adopt": True, "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    t = res["scenario"].times
    assert t["R2-2"] > t["R1-1"] and t["R2-2"] > t["R1-2"], t
    assert len(res["auto_orders"]) == 2, res["auto_orders"]


def test_usage_by_stage():
    from llm import BaseLLM
    llm = BaseLLM()
    llm._count_tokens("offer:R1", 100, 10)
    llm._count_tokens("graph", 50, 5)
    u = llm.usage()
    assert u["total_tokens"] == 165
    assert u["by_stage"]["stage1"]["prompt_tokens"] == 100 and u["by_stage"]["stage4"]["completion_tokens"] == 5


# ----------------------------------------------------------------------------- fifth real run (22:00)
def test_order_check_with_own_delivery_is_applied():
    """R2 brings a chair (answer to R4), then R2 arranges chairs: "first" must order R2's own steps."""
    cfg = TaskConfig("t", "Seats for guests.", 10, [Robot("R2", "living_room", True, "heavy"),
                                                    Robot("R3", "kitchen", True, "heavy"),
                                                    Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R2": Plan("R2", ["seating"], [st("R2-1", "R2", "LOCAL", "arrange", "chairs", "living_room")]),
             "R4": Plan("R4", ["offer a chair"], [
                 st("R4-1", "R4", "LOCAL", "pick_up", "chair", "bedroom"),
                 st("R4-2", "R4", "ASK_HELP", "bring", "chair", "living_room", target="R2", after=["R4-1"])])}
    plans["R2"].answers.append(st("R2-2", "R2", "HELP", "bring", "chair", "living_room", target="R4",
                                  origin="stage3", answers="R4-2", serves=None))
    plans["R3"] = Plan("R3", [], [])                     # a second carrier makes it a real question
    plans["R3"].answers.append(st("R3-1", "R3", "HELP", "bring", "chair", "living_room", target="R4",
                                  origin="stage3", answers="R4-2", serves=None))
    g = PlanGraph(cfg, plans, candidates_from(plans))
    checks = traverse(g, {})["order_checks"]
    cid = next(c["id"] for c in checks if c["step"] == "R2-1")
    llm = MockLLM(script={"graph": {"select": [{"request": "R4-2", "candidate": "R2-2", "reason": "x"}],
                                    "order_check": [{"check": cid, "answer": "first", "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    t = res["scenario"].times
    assert t["R2-1"] > t["R2-2"], t
    assert ("R2-2", "R2-1") in res["orders"]


def test_wiping_is_never_a_batch_candidate():
    cfg = TaskConfig("t", "Clean.", 10, [Robot("R3", "bathroom", True, "light")], ROOMS + ["bathroom"])
    plans = {"R3": Plan("R3", ["clean"], [st(f"R3-{i}", "R3", "LOCAL", "wipe", o, "bathroom")
                                          for i, o in enumerate(["sink", "bathtub", "mirror"], 1)])}
    g = PlanGraph(cfg, plans, candidates_from(plans))
    assert traverse(g, {})["batches"] == []


def test_merge_across_rooms_is_refused():
    cfg = TaskConfig("t", "Lights.", 10, [Robot("R2", "living_room", True, "heavy"),
                                          Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {"R2": Plan("R2", ["light"], [st("R2-1", "R2", "LOCAL", "turn_on", "lamp", "living_room")]),
             "R4": Plan("R4", ["light"], [st("R4-1", "R4", "LOCAL", "turn_on", "lamp", "bedroom")])}
    llm = MockLLM(script={"graph": {"merge": [{"keep": "R2-1", "drop": ["R4-1"], "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert "R4-1" in res["scenario"].alive
    assert any(r["op"] == "merge" and "different rooms" in r["why"] for r in res["rejected_ops"])


def test_fixed_robot_asking_put_down_elsewhere_is_flagged():
    from stage2_local_plan import read_step
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed")], ROOMS)
    f, flags = read_step({"type": "ASK_HELP", "verb": "put down", "object": ["bread", "apple"],
                          "room": "living_room", "serves": 0}, 0, cfg.robot("R1"), cfg, 1, 1)
    assert any('"bring"' in x for x in flags), flags


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
