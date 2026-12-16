"""Cases from the first real runs (2026-12-13, task1 / task4, 4 robots).

- task4: a fixed kitchen robot prepared food, nobody asked for it, so it never reached the guests.
  -> a mobile robot PROPOSES to bring it; code orders "prepare" before "carry".
- task1: "pack food" ran before the food arrived.
  -> the Graph LLM must answer an order check; "first" puts the delivery before the step.
- Stage 1 and 2 keep everything the robot wrote (no removal, no re-asking).

Run:  python CDA-re/tests/test_handover.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import EventLog, Plan, Robot, Step, TaskConfig  # noqa: E402
from llm import MockLLM  # noqa: E402
from render import joint_plan  # noqa: E402
from stage2_local_plan import read_step  # noqa: E402
from stage3_edge_proposal import candidates_from, handle_proposal  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom", "bathroom"]


def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0, **kw):
    return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves, **kw)


# ----------------------------------------------------------------------------- task4-like
def task4_case():
    cfg = TaskConfig("t4", "Five guests are coming. Prepare something to offer them.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "heavy")], ROOMS)
    plans = {
        "R1": Plan("R1", ["snacks are ready for the guests"], [
            st("R1-1", "R1", "LOCAL", "pick_up", "bread", "kitchen"),
            st("R1-2", "R1", "LOCAL", "slice", "bread", "kitchen", after=["R1-1"])]),
        "R2": Plan("R2", ["seating is ready"], [
            st("R2-1", "R2", "LOCAL", "push", "sofa", "living_room")]),
    }
    rec = handle_proposal(cfg, cfg.robot("R2"), plans,
                          {"for": "R1", "goal": 0, "verb": "bring", "object": "bread", "room": "living_room",
                           "place": "coffee_table", "after_step": None, "reason": "guests are in the living room"})
    assert rec["status"] == "accepted", rec
    return cfg, plans


def test_proposal_adopted_and_ordered():
    cfg, plans = task4_case()
    llm = MockLLM(script={"graph": {"adopt": [{"proposal": "R2-2", "adopt": True, "reason": "food must reach guests"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    t = res["scenario"].times
    assert t["R2-2"] > t["R1-2"], t                       # carried only after it was sliced
    assert {"before": "R1-2", "after": "R2-2"} in [{k: o[k] for k in ("before", "after")} for o in res["auto_orders"]]
    assert res["proposals"][0]["adopted"] is True
    text, _ = joint_plan(cfg, res)
    assert "- R2 [HELP] Bring the bread for R1 to the living room." in text, text


def test_proposal_not_adopted_is_reported():
    cfg, plans = task4_case()
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], MockLLM(script={"graph": {}}), EventLog()))
    assert res["proposals"][0]["adopted"] is False and res["proposals"][0]["decided_by"] == "unresolved"
    assert [x["step"] for x in res["not_selected"]] == ["R2-2"]


def test_fixed_robot_cannot_propose_carrying():
    cfg, plans = task4_case()
    rec = handle_proposal(cfg, cfg.robot("R1"), plans,
                          {"for": "R2", "goal": 0, "verb": "bring", "object": "bread", "room": "living_room"})
    assert rec["status"] == "rejected"


# ----------------------------------------------------------------------------- task1-like
def task1_case(check_answer):
    cfg = TaskConfig("t1", "Pack something to eat and put it in the living room.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "light"),
        Robot("R4", "bedroom", True, "light")], ROOMS)
    plans = {
        "R1": Plan("R1", ["food goes to the living room"], [
            st("R1-1", "R1", "LOCAL", "pick_up", "bread", "kitchen"),
            st("R1-2", "R1", "ASK_HELP", "bring", "bread", "living_room", after=["R1-1"])]),
        "R2": Plan("R2", ["living room is ready"], [
            st("R2-1", "R2", "LOCAL", "wipe", "coffee_table", "living_room")]),
        "R4": Plan("R4", ["food is packed"], [
            st("R4-1", "R4", "ASK_HELP", "pack", "food", "living_room", target="R2")]),
    }
    plans["R4"].answers.append(st("R4-2", "R4", "HELP", "bring", "bread", "living_room", target="R1",
                                  serves=None, origin="stage3", answers="R1-2"))
    plans["R2"].answers.append(st("R2-2", "R2", "HELP", "pack", "food", "living_room", target="R4",
                                  serves=None, origin="stage3", answers="R4-1"))
    graph = {"select": [{"request": "R1-2", "candidate": "R4-2"}, {"request": "R4-1", "candidate": "R2-2"}],
             "order_check": [{"check": "C1", "answer": "independent", "reason": "wiping does not need food"},
                             {"check": "C2", "answer": check_answer, "reason": "pack the food after it arrives"}]}
    return cfg, plans, graph


def test_order_check_listed_and_applied():
    cfg, plans, graph = task1_case("first")
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], MockLLM(script={"graph": graph}), EventLog()))
    checks = res["order_checks"]
    assert [(c["id"], c["object"], c["deliveries"], c["step"]) for c in checks] == \
        [("C1", "bread", ["R4-2"], "R2-1"), ("C2", "bread", ["R4-2"], "R2-2")]
    assert [(c["answer"], c["status"]) for c in checks] == [("independent", "applied"), ("first", "applied")]
    t = res["scenario"].times
    assert t["R2-2"] > t["R4-2"], t                       # food is packed after it arrives


def test_order_check_independent_and_unanswered():
    cfg, plans, graph = task1_case("independent")
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], MockLLM(script={"graph": graph}), EventLog()))
    assert next(c for c in res["order_checks"] if c["id"] == "C2")["answer"] == "independent"
    t = res["scenario"].times
    assert t["R2-2"] <= t["R4-2"], t                      # no order: packing is not delayed
    graph.pop("order_check")
    cfg, plans, _ = task1_case("first")
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], MockLLM(script={"graph": graph}), EventLog()))
    assert all(c["status"] == "not answered" for c in res["order_checks"])
    assert any(u["kind"] == "order_check" for u in res["unresolved"])


# ----------------------------------------------------------------------------- Stage 2 keeps everything
def test_stage2_keeps_steps_and_flags():
    cfg = TaskConfig("x", "task", 10, [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "m")], ROOMS)
    r1 = cfg.robot("R1")
    f, flags = read_step({"type": "LOCAL", "verb": "wipe", "object": "table", "room": "living_room",
                          "after": [5], "enables": 3, "target": "R2", "serves": 0}, 0, r1, cfg, 2, 1)
    assert f["type"] == "LOCAL" and f["after"] == [] and f["enables"] is None and f["target"] is None
    assert any("fixed robot working outside" in x for x in flags) and len(flags) == 4, flags
    f, flags = read_step({"type": "PASS", "verb": "give", "object": "cup"}, 1, r1, cfg, 2, 1)
    assert f["type"] == "LOCAL" and any("kept as LOCAL" in x for x in flags)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok  {name}")
