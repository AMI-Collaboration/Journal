"""Repetition seen in the real task1 run (2026-12-13): R4 picked up the laptop, the notebook and the
pen one by one, then put them down one by one.

- Stage 2 may write several objects in one step (object = list).
- Stage 4 lists runs of the same action as BATCH candidates; the Graph LLM decides, code checks.

Run:  python CDA-re/tests/test_batch.py      (or: pytest CDA-re/tests)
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
from stage2_local_plan import read_step  # noqa: E402
from stage3_edge_proposal import candidates_from  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom"]


def st(i, r, typ, verb, obj, room, place=None, target=None, after=(), enables=None, serves=0, **kw):
    return Step(i, r, typ, verb, obj, room, place, target, list(after), enables, serves, **kw)


def desk_case():
    cfg = TaskConfig("t1", "Tidy the desk.", 10, [Robot("R4", "bedroom", True, "light"),
                                                  Robot("R2", "living_room", True, "light")], ROOMS)
    ids = [f"R4-{i}" for i in range(1, 7)]
    objs = ["laptop", "notebook", "pen"]
    steps = [st(ids[k], "R4", "LOCAL", "pick_up", objs[k], "bedroom", "desk") for k in range(3)]
    steps += [st(ids[3 + k], "R4", "LOCAL", "put_down", objs[k], "bedroom", "shelf", after=[ids[k]]) for k in range(3)]
    plans = {"R4": Plan("R4", ["the desk is clear"], steps),
             "R2": Plan("R2", ["the sofa is tidy"], [st("R2-1", "R2", "LOCAL", "fold", "blanket", "living_room")])}
    return cfg, plans


def test_batch_candidates_found():
    cfg, plans = desk_case()
    g = PlanGraph(cfg, plans, candidates_from(plans))
    info = traverse(g, {})
    # a robot has two hands: a batch holds at most two objects (2026-12-14)
    assert [b["steps"] for b in info["batches"]] == [["R4-1", "R4-2"], ["R4-4", "R4-5"]]
    assert "B1: R4-1, R4-2" in summary_text(g, info)


def test_batch_applied_shortens_plan():
    cfg, plans = desk_case()
    llm = MockLLM(script={"graph": {"batch": [{"batch": "B1", "together": True, "reason": "small items"},
                                              {"batch": "B2", "together": True, "reason": "same shelf"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    t = res["scenario"].times
    assert t["R4-1"] == t["R4-2"] < t["R4-3"] < t["R4-4"] == t["R4-5"] < t["R4-6"], t
    assert res["scenario"].makespan == 4
    text, _ = joint_plan(cfg, res)
    assert "Pick up the laptop and the notebook" in text, text
    assert text.count("R4 [LOCAL]") == 4, text


def test_batch_false_or_unanswered_keeps_steps_separate():
    cfg, plans = desk_case()
    llm = MockLLM(script={"graph": {"batch": [{"batch": "B1", "together": False, "reason": "fragile"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert res["scenario"].makespan == 6
    by = {b["batch"]: b["status"] for b in res["batches"]}
    assert by == {"B1": "kept separate", "B2": "not answered"}
    assert {"kind": "batch", "batch": "B2", "why": "not answered"} in res["unresolved"]


def test_batch_rejected_on_cycle():
    cfg, plans = desk_case()
    plans["R4"].steps[1].after = ["R2-1"]      # notebook waits for R2
    plans["R2"].steps[0].after = ["R4-1"]      # R2 waits for the laptop -> batching R4-1 with R4-2 is a cycle
    llm = MockLLM(script={"graph": {"batch": [{"batch": "B1", "together": True, "reason": "x"}]}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog()))
    assert any(r["op"] == "batch" and "cycle" in r["why"] for r in res["rejected_ops"]), res["rejected_ops"]
    assert not res["scenario"].cycle


def test_stage2_reads_object_list():
    cfg, _ = desk_case()
    f, flags = read_step({"type": "LOCAL", "verb": "pick_up", "object": ["laptop", "notebook", "pen"],
                          "room": "bedroom", "serves": 0}, 0, cfg.robot("R4"), cfg, 1, 1)
    assert f["objects"] == ["laptop", "notebook", "pen"], f
    assert flags == ["3 objects in one step, but a robot has two hands (at most 2 objects)"], flags  # kept, flagged


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
