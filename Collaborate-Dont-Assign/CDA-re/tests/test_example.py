"""Spec appendix E: Stage 4 and rendering on a fixed example (no LLM except a scripted Graph LLM).

Run:  python CDA-re/tests/test_example.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import EventLog, Plan, Robot, Step, TaskConfig  # noqa: E402
from llm import MockLLM  # noqa: E402
from render import joint_plan  # noqa: E402
from stage3_edge_proposal import candidates_from  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

CAP = {"Gripper": "fixed", "Light": "light", "Heavy": "heavy"}

EXPECTED = """### Joint Plan

[t=0]
- R1 [LOCAL] Boil the water.
- R2 [LOCAL] Wipe the coffee table.
- R3 [LOCAL] Make the bed.
- R4 [LOCAL] Clean the sink.

[t=1]
- R1 [LOCAL] Fill the teapot.
- R3 [LOCAL] Fold the blanket.
- R4 [LOCAL] Move to the living room.

[t=2]
- R2 [ASK_HELP] Ask R4 to push the armchair.
- R4 [HELP] Push the armchair for R2 in the living room.

[t=3]
- R1 [PASS] Give the teapot to R2.
- R2 [RECEIVE] Receive the teapot from R1.

[t=4]
- R2 [LOCAL] Put down the teapot on the coffee table."""

GRAPH_LLM = {
    "select": [{"request": "R2-2", "candidate": "R4-2", "reason": "makespan 5 instead of 7"},
               {"request": "R2-3", "candidate": "R1-3", "reason": "only candidate"},
               {"request": "R2-5", "candidate": None, "reason": "no candidate"}],
    "merge": [{"keep": "R2-1", "drop": ["R3-3"], "reason": "same work; R2 is in the living room"}],
    "drop": [], "order": []}


def build():
    cfg = TaskConfig("example", "Guests are coming soon. Tidy the living room and prepare tea.", 10, [
        Robot("R1", "kitchen", False, CAP["Gripper"]),
        Robot("R2", "living_room", True, CAP["Light"]),
        Robot("R3", "bedroom", True, CAP["Heavy"]),
        Robot("R4", "bathroom", True, CAP["Heavy"]),
    ], ["kitchen", "living_room", "bedroom", "bathroom"])

    def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0):
        return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves)

    plans = {
        "R1": Plan("R1", ["tea is ready"], [
            st("R1-1", "R1", "LOCAL", "boil", "water", "kitchen"),
            st("R1-2", "R1", "LOCAL", "fill", "teapot", "kitchen", after=["R1-1"])]),
        "R2": Plan("R2", ["living room is tidy", "tea is on the coffee table"], [
            st("R2-1", "R2", "LOCAL", "wipe", "coffee_table", "living_room"),
            st("R2-2", "R2", "ASK_HELP", "push", "armchair", "living_room", target="R3", after=["R2-1"]),
            st("R2-3", "R2", "RECEIVE", "receive", "teapot", "living_room", target="R1", after=["R2-2"],
               enables="R2-4", serves=1),
            st("R2-4", "R2", "LOCAL", "put_down", "teapot", "living_room", place="coffee_table",
               after=["R2-3"], serves=1),
            st("R2-5", "R2", "RECEIVE", "receive", "cushion", "living_room", after=["R2-4"], enables="R2-6"),
            st("R2-6", "R2", "LOCAL", "put_down", "cushion", "living_room", place="sofa", after=["R2-5"])]),
        "R3": Plan("R3", ["bedroom is tidy"], [
            st("R3-1", "R3", "LOCAL", "make", "bed", "bedroom"),
            st("R3-2", "R3", "LOCAL", "fold", "blanket", "bedroom", after=["R3-1"]),
            st("R3-3", "R3", "LOCAL", "wipe", "coffee_table", "living_room", after=["R3-2"])]),
        "R4": Plan("R4", ["bathroom is clean"], [
            st("R4-1", "R4", "LOCAL", "clean", "sink", "bathroom")]),
    }
    # Stage 3 answers
    plans["R1"].answers.append(Step("R1-3", "R1", "PASS", "give", "teapot", "kitchen", target="R2",
                                    after=["R1-2"], origin="stage3", answers="R2-3", reason="I filled it"))
    plans["R3"].answers.append(Step("R3-4", "R3", "HELP", "push", "armchair", "living_room", target="R2",
                                    after=["R3-2"], origin="stage3", answers="R2-2", reason="I can push"))
    plans["R4"].answers.append(Step("R4-2", "R4", "HELP", "push", "armchair", "living_room", target="R2",
                                    after=["R4-1"], origin="stage3", answers="R2-2", reason="I can push"))
    decisions = [
        {"request": "R2-3", "robot": "R1", "source": "targeted", "decision": "YES", "status": "accepted", "reason": ""},
        {"request": "R2-2", "robot": "R3", "source": "targeted", "decision": "YES", "status": "accepted", "reason": ""},
        {"request": "R2-2", "robot": "R4", "source": "volunteer", "decision": "YES", "status": "accepted", "reason": ""},
    ]
    return cfg, plans, candidates_from(plans), decisions


def run():
    cfg, plans, cands, decisions = build()
    llm = MockLLM(script={"graph": GRAPH_LLM})
    res = asyncio.run(run_stage4(cfg, plans, cands, decisions, llm, EventLog()))
    return cfg, res


def test_traversal():
    _, res = run()
    req = res["traversal"]["requests"]
    ms = {c["candidate"]: c["makespan"] for c in req["R2-2"]["candidates"]}
    assert ms == {"R3-4": 7, "R4-2": 5}, ms      # the helper first walks to the living room (code-made move)
    assert [c["candidate"] for c in req["R2-3"]["candidates"]] == ["R1-3"]
    assert req["R2-3"]["candidates"][0]["targeted"] is True
    assert req["R2-5"]["candidates"] == [] and req["R2-5"]["lost_if_unmet"] == ["R2-6"]
    dups = [d["steps"] for d in res["traversal"]["duplicates"] if d["kind"] == "steps"]
    assert ["R2-1", "R3-3"] in dups, dups


def test_alignment():
    _, res = run()
    sel = {c["request"]: (c["selected"], c["decided_by"]) for c in res["collaborations"]}
    assert sel["R2-2"] == ("R4-2", "graph_llm")
    assert sel["R2-3"] == ("R1-3", "graph_llm")
    assert sel["R2-5"][0] is None
    assert [x["step"] for x in res["not_selected"]] == ["R3-4"]
    dropped = {x["step"]: x for x in res["dropped"]}
    assert set(dropped) == {"R2-5", "R2-6", "R3-3"}, set(dropped)
    assert dropped["R3-3"]["covered_by"] == "R2-1"
    assert res["uncovered"] == []
    assert res["scenario"].makespan == 5
    assert res["rejected_ops"] == []


def test_joint_plan_text():
    cfg, res = run()
    text, _ = joint_plan(cfg, res)
    assert text == EXPECTED, "\n" + text


if __name__ == "__main__":
    for f in (test_traversal, test_alignment, test_joint_plan_text):
        f()
        print(f"ok  {f.__name__}")
