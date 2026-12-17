"""One worked example of CDA through all four stages (scripted LLM answers, no API).

Task: take care of the house plants and tidy the living room. R1 is a fixed gripper in the kitchen, R4 is free
(no plant in its room) and carries water, R2 and R3 each water one plant and tidy. It shows what each stage should
hand to the next one: a request answered by the robot that holds the object, a free robot that helps, a step that
repeats its own answer is dropped, a refill after the water was used up is not a duplicate, and the Graph LLM only
chooses among what the robots wrote.

The plan the project is aiming at differs in three places that the code does not produce yet: an explicit
"[HELP] Bring ... for R2 to the living room" line before each PASS, the R1 ASK_HELP earlier than the mug PASS, and
"[HELP] Put down the mug in the kitchen sink for R1".

Run:  python CDA-re/tests/test_ideal_example.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import Robot, TaskConfig
from llm import MockLLM
from pipeline import run_pipeline

ROOMS = ["kitchen", "living_room", "bedroom", "bathroom"]
TASK = ("I am leaving for a week-long trip soon. You have 15 minutes to take care of the house plants "
        "so they do well while I am away, and to tidy the living room.")
CAP_FIXED = "Gripper. A humanoid robot that stands fixed at one spot in its room. It cannot move furniture."
CAP_MOBILE = "Mobile_Light. A humanoid robot that can move between rooms. It cannot move furniture."
cfg = TaskConfig("ideal5", TASK, 15, [
    Robot("R1", "kitchen", False, CAP_FIXED), Robot("R2", "living_room", True, CAP_MOBILE),
    Robot("R3", "bedroom", True, CAP_MOBILE), Robot("R4", "bathroom", True, CAP_MOBILE)], ROOMS)

def st(type_, verb, obj, room=None, place=None, target=None, after=(), enables=None, serves=0):
    return {"type": type_, "verb": verb, "object": obj, "room": room, "place": place, "target": target,
            "after": list(after), "enables": enables, "serves": serves}
S = {}
S["offer:R1"] = {"reasoning": "I am fixed in the kitchen. The windowsill plant is next to the sink and I can reach it; the shelf plant is out of my reach.",
    "can_do": ["fill mug", "water windowsill plant"], "need_from_others": ["water shelf plant"], "has_items": ["mug"]}
S["offer:R2"] = {"reasoning": "The living room has a sofa plant. The laptop is on and on the sofa, the newspaper is on the sofa, the pillow is out of place. I need water for the plant.",
    "can_do": ["water sofa plant", "turn off laptop", "move laptop", "move newspaper"], "need_from_others": ["watering can with water"], "has_items": ["laptop", "newspaper"]}
S["offer:R3"] = {"reasoning": "The bedroom has a nightstand plant that needs water. I can move.",
    "can_do": ["water nightstand plant", "straighten pillow"], "need_from_others": ["cup with water"], "has_items": []}
S["offer:R4"] = {"reasoning": "The bathroom has a sink, a watering can and a cup. No plant here, so I can carry water to others.",
    "can_do": ["fill watering can", "fill cup", "bring watering can", "bring cup"], "need_from_others": [], "has_items": ["watering can", "cup"]}
S["plan:R1"] = {"goals": ["windowsill plant watered", "shelf plant watered"], "steps": [
    st("LOCAL", "fill", "mug", place="sink"),
    st("LOCAL", "water", "windowsill plant", after=[0]),
    st("LOCAL", "fill", "mug", place="sink", after=[1]),
    st("ASK_HELP", "water", "shelf plant", room="kitchen", target="R4", after=[2], serves=1)]}
S["plan:R2"] = {"goals": ["sofa plant watered", "living room tidied"], "steps": [
    st("RECEIVE", "receive", "watering can", target="R4", enables=1),
    st("LOCAL", "water", "sofa plant", after=[0]),
    st("LOCAL", "put down", "watering can", place="coffee table", after=[1]),
    st("LOCAL", "turn off", "laptop", place="sofa", serves=1, after=[2]),
    st("LOCAL", "pick up", ["laptop", "newspaper"], place="sofa", serves=1, after=[3]),
    st("LOCAL", "put down", ["laptop", "newspaper"], place="coffee table", serves=1, after=[4])]}
S["plan:R3"] = {"goals": ["nightstand plant watered", "pillow straightened"], "steps": [
    st("RECEIVE", "receive", "cup", target="R4", enables=1),
    st("LOCAL", "water", "nightstand plant", after=[0]),
    st("LOCAL", "put down", "cup", place="nightstand", after=[1]),
    st("LOCAL", "straighten", "pillow", room="living_room", place="sofa", serves=1, after=[2])]}
S["plan:R4"] = {"goals": ["water carried to the others", "shelf plant watered"], "steps": [
    st("LOCAL", "fill", ["watering can", "cup"], place="sink"),
    st("LOCAL", "pick up", ["watering can", "cup"], after=[0]),
    st("RECEIVE", "receive", "mug", room="kitchen", target="R1", enables=3, after=[1], serves=1),
    st("LOCAL", "water", "shelf plant", room="kitchen", after=[2], serves=1),
    st("LOCAL", "put down", "mug", room="kitchen", place="sink", after=[3], serves=1)]}
S["propose:R1"] = {"targeted": [{"request": "R4-3", "decision": "YES", "type": "PASS", "verb": "give", "object": "mug", "after": 2,
                                 "reason": "I hold the refilled mug and cannot reach the shelf plant."}], "volunteer": [], "propose": []}
S["propose:R2"] = {"targeted": [], "volunteer": [], "propose": []}
S["propose:R3"] = {"targeted": [], "volunteer": [], "propose": []}
S["propose:R4"] = {"targeted": [], "volunteer": [
    {"request": "R2-1", "type": "PASS", "verb": "give", "object": "watering can", "after": 1, "reason": "I hold the filled watering can."},
    {"request": "R3-1", "type": "PASS", "verb": "give", "object": "cup", "after": 1, "reason": "I hold the filled cup."},
    {"request": "R1-4", "type": "HELP", "verb": "water", "object": "shelf plant", "after": 2, "reason": "I can move to the kitchen."}], "propose": []}
S["graph"] = {"select": [{"request": "R4-3", "candidate": "R1-5", "reason": "R1 holds the mug."},
                         {"request": "R2-1", "candidate": "R4-6", "reason": "R4 holds the watering can."},
                         {"request": "R3-1", "candidate": "R4-7", "reason": "R4 holds the cup."},
                         {"request": "R1-4", "candidate": "R4-8", "reason": "R4 is free after the deliveries."}],
  "adopt": [], "merge": [],
  "drop": [{"step": "R4-4", "kind": "duplicate", "duplicate_of": "R4-8", "reason": "R4 watered the shelf plant in its own plan and as the answer; keep the answer."}],
  "order": [{"before": "R2-1", "after": "R3-1", "reason": "R4 visits the living room first, then the bedroom."},
            {"before": "R3-1", "after": "R4-3", "reason": "R4 hands over both vessels before it takes the mug."}],
  "batch": [], "match": [], "order_check": [{"check": f"C{i}", "answer": "independent", "reason": "no dependence."} for i in range(1, 2)]}
S["repair"] = {}

EXPECTED = """### Joint Plan

[t=0]
- R1 [LOCAL] Fill the mug at the sink.
- R4 [LOCAL] Fill the watering can and the cup at the sink.

[t=1]
- R1 [LOCAL] Water the windowsill plant.
- R4 [LOCAL] Pick up the watering can and the cup.

[t=2]
- R1 [LOCAL] Fill the mug at the sink.
- R2 [RECEIVE] Receive the watering can from R4.
- R4 [PASS] Give the watering can to R2.

[t=3]
- R2 [LOCAL] Water the sofa plant.
- R3 [RECEIVE] Receive the cup from R4.
- R4 [PASS] Give the cup to R3.

[t=4]
- R1 [PASS] Give the mug to R4.
- R2 [LOCAL] Put down the watering can on the coffee table.
- R3 [LOCAL] Water the nightstand plant.
- R4 [RECEIVE] Receive the mug from R1.

[t=5]
- R1 [ASK_HELP] Ask R4 to water the shelf plant.
- R2 [LOCAL] Turn off the laptop on the sofa.
- R3 [LOCAL] Put down the cup on the nightstand.
- R4 [HELP] Water the shelf plant for R1 in the kitchen.

[t=6]
- R2 [LOCAL] Pick up the laptop and the newspaper on the sofa.
- R3 [LOCAL] Straighten the pillow on the sofa in the living room.
- R4 [LOCAL] Put down the mug at the sink in the kitchen.

[t=7]
- R2 [LOCAL] Put down the laptop and the newspaper on the coffee table."""


def test_ideal_example_gives_the_expected_joint_plan():
    out = asyncio.run(run_pipeline(cfg, MockLLM(script=S), verbose=False))
    assert out["joint_plan_text"].strip() == EXPECTED, out["joint_plan_text"]
    rep = out["report"]
    assert out["graph"]["rejected_ops"] == [], out["graph"]["rejected_ops"]
    assert rep["held"] == [] and rep["over_hands"] == [] and rep["unresolved"] == [] and rep["uncovered"] == []
    assert out["metrics"]["makespan"] <= cfg.deadline_min - 2


if __name__ == "__main__":
    test_ideal_example_gives_the_expected_joint_plan()
    print("ok  test_ideal_example_gives_the_expected_joint_plan")
