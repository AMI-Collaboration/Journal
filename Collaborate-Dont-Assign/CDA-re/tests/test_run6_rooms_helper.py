"""Item places in offers, start_room / end_room, no blank fields, move steps and helper robots.

Run:  python CDA-re/tests/test_run6_rooms_helper.py      (or: pytest CDA-re/tests)
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from core import HELPER_GOAL, EventLog, Offer, Plan, Robot, Step, TaskConfig  # noqa: E402
from llm import MockLLM  # noqa: E402
from render import joint_plan, step_sentence  # noqa: E402
from stage1_offer import make_offer, offer_block  # noqa: E402
from stage2_local_plan import make_plan, read_step, rule_problems  # noqa: E402
from stage3_edge_proposal import candidates_from, run_stage3  # noqa: E402
from stage4_alignment import run_stage4  # noqa: E402

ROOMS = ["kitchen", "living_room", "bedroom"]


def cfg4():
    return TaskConfig("t", "Set up the living room for work.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "light"),
        Robot("R3", "bedroom", True, "light")], ROOMS)


def raw(verb, obj, start, end=None, place="desk", typ="LOCAL", **kw):
    return {"type": typ, "verb": verb, "object": obj, "start_room": start, "end_room": end or start,
            "place": place, **kw}


# ----------------------------------------------------------------------------- 1, 4: offer

def test_offer_items_carry_their_place():
    cfg = cfg4()
    llm = MockLLM(script={"offer:R3": {"reasoning": "r", "can_do": ["pick up laptop"], "need_from_others": [],
                                       "has_items": [{"item": "laptop", "place": "desk"}, "pen @ shelf", "mug"]}})
    log = EventLog()
    offer = asyncio.run(make_offer(cfg, cfg.robots[2], llm, log))
    assert offer.has_items == ["laptop", "pen", "mug"]            # names only: later stages compare names
    assert offer.item_places == {"laptop": "desk", "pen": "shelf"}
    assert [e["item"] for e in log.of("stage1", "item_without_place")] == ["mug"]
    assert "has_items (object @ where it is): laptop @ desk; pen @ shelf; mug" in offer_block(offer, cfg.robots[2])


def test_offer_prompt_asks_for_places_and_for_an_empty_offer_when_unrelated():
    text = open(os.path.join(HERE, "..", "prompts", "offer_system.txt"), encoding="utf-8").read()
    assert '"item"' in text and '"place"' in text
    assert "IF YOUR ROOM HAS NOTHING FOR THIS TASK" in text and "help the other robots" in text


# ----------------------------------------------------------------------------- 2, 3, 7: local plan

def test_start_and_end_room_are_read():
    cfg = cfg4()
    f, flags = read_step(raw("bring", "laptop", "bedroom", "living_room", "living_room"), 0, cfg.robots[2], cfg, 1, 1)
    assert (f["from_room"], f["room"]) == ("bedroom", "living_room") and flags == []
    f, flags = read_step(raw("pick up", "laptop", "bedroom"), 0, cfg.robots[2], cfg, 1, 1)
    assert (f["from_room"], f["room"]) == ("bedroom", "bedroom") and flags == []


def test_blank_fields_are_noted():
    cfg = cfg4()
    f, flags = read_step({"type": "LOCAL", "verb": "pick up", "object": "laptop", "start_room": "bedroom",
                          "end_room": None, "place": None}, 0, cfg.robots[2], cfg, 1, 1)
    assert "end_room is missing" in flags and "place is missing" in flags
    f, flags = read_step({"type": "LOCAL", "verb": "", "object": None, "start_room": "bedroom",
                          "end_room": "bedroom", "place": "desk"}, 0, cfg.robots[2], cfg, 1, 1)
    assert "verb is missing" in flags and "object is missing" in flags


def test_move_step_has_no_object_and_is_not_noted():
    cfg = cfg4()
    for obj in (None, "living_room"):                 # a room written as the object is the destination
        f, flags = read_step(raw("move", obj, "bedroom", "living_room", "living_room"), 0, cfg.robots[2], cfg, 1, 1)
        assert f["objects"] == [] and flags == [], (obj, flags)
    f, flags = read_step(raw("move", "chair", "bedroom"), 0, cfg.robots[2], cfg, 1, 1)
    assert f["objects"] == ["chair"]                  # moving a thing is ordinary work


def _steps(cfg, robot, raws):
    out = []
    for i, r in enumerate(raws):
        f, flags = read_step(r, i, robot, cfg, len(raws), 1)
        out.append(Step(f"{robot.id}-{i + 1}", robot.id, f["type"], f["verb"], ", ".join(f["objects"]), f["room"],
                        f["place"], objects=f["objects"], from_room=f["from_room"], flags=flags))
    return out


def test_a_skipped_move_is_a_rule_problem():
    cfg = cfg4()
    r3 = cfg.robots[2]
    skipped = _steps(cfg, r3, [raw("pick up", "laptop", "bedroom"),
                               raw("bring", "laptop", "bedroom", "living_room", "living_room"),
                               raw("put down", "laptop", "living_room", place="coffee_table"),
                               raw("pick up", "pen", "bedroom")])            # still in the living room
    probs = rule_problems(skipped, r3.room)
    assert [sid for sid, _ in probs] == ["R3-4"] and "move" in probs[0][1] and "living room" in probs[0][1]
    written = skipped[:3] + _steps(cfg, r3, [raw("x", "x", "bedroom")] * 3 + [
        raw("move", None, "living_room", "bedroom", "bedroom"), raw("pick up", "pen", "bedroom")])[3:]
    assert rule_problems(written, r3.room) == []
    jump = _steps(cfg, r3, [raw("pick up", "laptop", "bedroom", "living_room")])   # only move / bring change room
    assert "only" in rule_problems(jump, r3.room)[0][1]


def test_blank_field_makes_the_robot_rewrite_its_plan():
    cfg = cfg4()
    offers = {r.id: Offer(r.id, r.room, r.mobile, r.capability) for r in cfg.robots}
    first = {"goals": ["g"], "steps": [{"type": "LOCAL", "verb": "pick up", "object": "laptop",
                                        "start_room": "bedroom", "end_room": "bedroom", "place": None}]}
    fixed = {"goals": ["g"], "steps": [raw("pick up", "laptop", "bedroom")]}
    llm = MockLLM(script={"plan:R3": first, "plan:R3:fix": fixed})
    log = EventLog()
    plan = asyncio.run(make_plan(cfg, cfg.robots[2], offers, llm, log))
    assert plan.steps[0].place == "desk" and not plan.steps[0].flags
    assert "place is missing" in log.of("stage2", "rule_check")[0]["problems"][0]
    assert "place is missing" in [e for e in llm.io_log if e["key"] == "plan:R3:fix"][0]["user"]


# ----------------------------------------------------------------------------- 5, 6: helper robot

def _helper_case():
    cfg = cfg4()
    offers = {r.id: Offer(r.id, r.room, r.mobile, r.capability) for r in cfg.robots}
    offers["R1"].has_items, offers["R1"].item_places = ["mug"], {"mug": "counter"}
    llm = MockLLM(script={
        "plan:R1": {"goals": ["coffee is in the living room"], "steps": [
            raw("fill", "mug", "kitchen", place="counter", serves=0),
            raw("bring", "mug", "kitchen", "living_room", "living_room", typ="ASK_HELP", after=[0], serves=0)]},
        "plan:R2": {"goals": ["desk is clear"], "steps": [raw("wipe", "desk", "living_room", serves=0)]},
        "plan:R3": {"goals": [], "steps": []},
        "propose:R1": {}, "propose:R2": {},
        "propose:R3": {"volunteer": [{"request": "R1-2", "type": "HELP", "verb": "bring", "object": "mug",
                                      "after": None, "reason": "I have no work of my own"}]},
        "graph": {"select": [{"request": "R1-2", "candidate": "R3-1", "reason": "only candidate"}]},
        "repair": {}})
    log = EventLog()
    plans = {r.id: asyncio.run(make_plan(cfg, r, offers, llm, log)) for r in cfg.robots}
    return cfg, offers, plans, llm, log


def test_robot_without_work_gets_the_helper_goal_and_the_helper_role():
    cfg, offers, plans, llm, log = _helper_case()
    assert plans["R3"].helper and plans["R3"].goals == [HELPER_GOAL]
    assert not plans["R2"].helper
    cands, _ = asyncio.run(run_stage3(cfg, offers, plans, llm, log))
    system = {e["key"]: e["system"] for e in llm.io_log if e["key"].startswith("propose:")}
    assert "YOUR ROLE IN THIS TASK: HELPER" in system["propose:R3"]
    assert "Volunteer for EVERY request" in system["propose:R3"]
    assert "HELPER" not in system["propose:R2"] and "HELPER" not in system["propose:R1"]
    assert [(c.request, c.provider) for c in cands] == [("R1-2", "R3")]


def test_helper_goal_is_not_reported_as_uncovered():
    cfg, offers, plans, llm, log = _helper_case()
    cands, decisions = asyncio.run(run_stage3(cfg, offers, plans, llm, log))
    res = asyncio.run(run_stage4(cfg, plans, cands, decisions, llm, log, offers=offers))
    row = next(c for c in res["coverage"] if c["robot"] == "R3")
    assert row["status"] == "helping" and row["helps"] == ["R3-1"], row
    assert not [u for u in res["uncovered"] if u["robot"] == "R3"]


# ----------------------------------------------------------------------------- 7: move steps downstream

def test_move_steps_are_rendered_and_never_called_duplicates():
    cfg = cfg4()

    def st(i, r, verb, obj, room, place=None, frm=None, after=()):
        return Step(i, r, "LOCAL", verb, obj, room, place, None, list(after), None, 0, from_room=frm or room)

    plans = {"R1": Plan("R1", [], []),
             "R2": Plan("R2", ["g"], [st("R2-1", "R2", "move", "", "kitchen", "kitchen", "living_room"),
                                      st("R2-2", "R2", "wipe", "counter", "kitchen", "counter", after=["R2-1"])]),
             "R3": Plan("R3", ["g"], [st("R3-1", "R3", "move", "", "kitchen", "kitchen", "bedroom"),
                                      st("R3-2", "R3", "clean", "sink", "kitchen", "sink", after=["R3-1"])])}
    assert plans["R2"].steps[0].is_move and not plans["R2"].steps[1].is_move
    llm = MockLLM(script={"graph": {}, "repair": {}})
    res = asyncio.run(run_stage4(cfg, plans, candidates_from(plans), [], llm, EventLog(), offers={}))
    user = [e for e in llm.io_log if e["key"] == "graph"][0]["user"]
    assert "R2-1 LOCAL move  @living_room->kitchen/kitchen" in user
    assert "(move" not in user.split("POSSIBLE DUPLICATES", 1)[1].split("\n\n", 1)[0]
    text, rows = joint_plan(cfg, res)
    by_id = {r["id"]: (r["t"], r["text"]) for r in rows}
    assert by_id["R2-1"][1] == "Move to the kitchen." and by_id["R3-1"][1] == "Move to the kitchen."
    assert by_id["R2-1"][0] < by_id["R2-2"][0] and by_id["R3-1"][0] < by_id["R3-2"][0]


def test_bring_with_a_room_as_its_place_names_the_room_once():
    cfg = cfg4()
    s = Step("R3-1", "R3", "LOCAL", "bring", "laptop", "living_room", "living_room", from_room="bedroom")
    assert step_sentence(s, cfg, {}) == "Bring the laptop to the living room."
    s = Step("R3-2", "R3", "LOCAL", "put_down", "laptop", "living_room", "living_room", from_room="living_room")
    assert step_sentence(s, cfg, {}) == "Put down the laptop in the living room."


# ----------------------------------------------------------------------------- helper's own moves; reach

def reach_case(select):
    cfg = TaskConfig("t", "Pack food and work things in the living room.", 10, [
        Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "light"),
        Robot("R3", "bathroom", True, "heavy")], ["kitchen", "living_room", "bathroom"])
    vol = lambda: {"volunteer": [{"request": "R1-3", "type": "HELP", "verb": "bring", "object": ["bread", "apple"], "after": None, "reason": "helper"},
                                 {"request": "R1-4", "type": "HELP", "verb": "bring", "object": "cup", "after": None, "reason": "helper"}]}
    first = {"goals": ["snack and cup"], "steps": [
        raw("pick up", "bread", "kitchen", place="counter", serves=0), raw("pick up", "apple", "kitchen", place="fridge", serves=0),
        raw("bring", ["bread", "apple"], "kitchen", "living_room", "coffee_table", typ="ASK_HELP", after=[1], serves=0),
        raw("pick up", "cup", "kitchen", place="cabinet", serves=0),
        raw("bring", "cup", "kitchen", "living_room", "coffee_table", typ="ASK_HELP", after=[3], serves=0)]}
    fixed = {"goals": first["goals"], "steps": first["steps"][:3] + [
        raw("bring", "cup", "kitchen", "living_room", "coffee_table", typ="ASK_HELP", serves=0)]}
    llm = MockLLM(script={
        "offer:R1": {"reasoning": "r", "can_do": ["pick up bread", "pick up apple"], "need_from_others": ["take cup out of cabinet"],
                     "has_items": [{"item": "bread", "place": "counter", "reach": True}, {"item": "apple", "place": "fridge", "reach": True},
                                   {"item": "cup", "place": "cabinet", "reach": False}]},
        "offer:R2": {"reasoning": "help", "can_do": [], "need_from_others": [], "has_items": []},
        "offer:R3": {"reasoning": "help", "can_do": [], "need_from_others": [], "has_items": []},
        "plan:R1": first, "plan:R1:fix": fixed,
        "plan:R2": {"goals": ["help other robots"], "steps": []}, "plan:R3": {"goals": ["help other robots"], "steps": []},
        "propose:R1": {}, "propose:R2": vol(), "propose:R3": vol(),
        "graph": {"select": select}, "repair": {}})
    log = EventLog()
    offers = {r.id: asyncio.run(make_offer(cfg, r, llm, log)) for r in cfg.robots}
    plans = {r.id: asyncio.run(make_plan(cfg, r, offers, llm, log)) for r in cfg.robots}
    cands, dec = asyncio.run(run_stage3(cfg, offers, plans, llm, log))
    res = asyncio.run(run_stage4(cfg, plans, cands, dec, llm, log, offers=offers))
    return cfg, offers, plans, res, log, llm


BOTH_R2 = [{"request": "R1-3", "candidate": "R2-1", "reason": "x"}, {"request": "R1-4", "candidate": "R2-2", "reason": "x"}]
SPLIT = [{"request": "R1-3", "candidate": "R2-1", "reason": "x"}, {"request": "R1-4", "candidate": "R3-2", "reason": "x"}]


def test_fixed_robot_cannot_take_an_object_it_does_not_reach():
    cfg, offers, plans, res, log, llm = reach_case(SPLIT)
    assert offers["R1"].out_of_reach == ["cup"] and offers["R2"].out_of_reach == []
    assert "cup @ cabinet (OUT OF REACH of this robot)" in offer_block(offers["R1"], cfg.robots[0])
    assert "out of your reach" in log.of("stage2", "rule_check")[0]["problems"][0]
    assert [(s.type, s.verb, s.object) for s in plans["R1"].steps][3:] == [("ASK_HELP", "bring", "cup")]
    assert not any(s.type == "LOCAL" and "cup" in s.keys for s in plans["R1"].steps)


def test_fixed_robot_cannot_pass_an_object_out_of_its_reach():
    cfg = TaskConfig("t", "x", 10, [Robot("R1", "kitchen", False, "fixed"), Robot("R2", "living_room", True, "light")],
                     ["kitchen", "living_room"])
    offers = {"R1": Offer("R1", "kitchen", False, "fixed", has_items=["cup"], item_places={"cup": "cabinet"},
                          out_of_reach=["cup"]), "R2": Offer("R2", "living_room", True, "light")}
    plans = {"R1": Plan("R1", [], []), "R2": Plan("R2", ["g"], [
        Step("R2-1", "R2", "RECEIVE", "receive", "cup", "kitchen", target="R1", from_room="kitchen")])}
    llm = MockLLM(script={"propose:R2": {}, "propose:R1": {"targeted": [
        {"request": "R2-1", "decision": "YES", "type": "PASS", "verb": "give", "object": "cup", "after": None, "reason": "r"}]}})
    cands, dec = asyncio.run(run_stage3(cfg, offers, plans, llm, EventLog()))
    assert cands == [] and "reach" in [d for d in dec if d["robot"] == "R1"][0]["why"]


def test_helper_walks_takes_carries_and_puts_down():
    cfg, offers, plans, res, log, llm = reach_case(SPLIT)
    text, rows = joint_plan(cfg, res)
    said = {r["id"]: (r["t"], r["text"]) for r in rows}
    t = {k: v[0] for k, v in said.items()}
    # R2: the objects are handed over by R1 (it holds them)
    assert said["R2-1m"][1] == "Move to the kitchen." and "R2-1k" not in said
    assert t["R2-1m"] < t["R2-1h"] == t["R1-3"] < t["R2-1"] < t["R2-1d"]
    assert said["R2-1d"][1] == "Put down the bread and the apple on the coffee table."
    # R3: nobody holds the cup (out of R1's reach), so the helper takes it from its place
    assert said["R3-2k"][1] == "Pick up the cup in the cabinet in the kitchen." and "R3-2h" not in said
    assert t["R3-2m"] < t["R3-2k"] < t["R3-2"] < t["R3-2d"]
    assert res["scenario"].makespan == 5 and not res["held"] and not res["over_hands"]
    assert not {"R2-2", "R2-2m", "R2-2k", "R2-2d", "R3-1", "R3-1m", "R3-1h", "R3-1d"} & set(res["scenario"].alive)


def test_one_helper_does_its_helps_one_after_another():
    cfg, offers, plans, res, log, llm = reach_case(BOTH_R2)
    t = res["scenario"].times
    assert t["R2-1d"] < t["R2-2m"] < t["R2-2k"] < t["R2-2"] < t["R2-2d"], t
    assert res["scenario"].makespan == 9
    user = [e for e in llm.io_log if e["key"] == "graph"][0]["user"]
    # the cost is visible: the default spreads the two requests, and giving both to one robot is shown
    assert "R2-2 by R2 | untargeted | cycle: no | makespan if chosen: 9" in user
    assert "R3-2 by R3 | untargeted | cycle: no | makespan if chosen: 5" in user
    assert "DEFAULT CHOICES (requests spread over the robots that offered help): R1-3 -> R2-1 (R2), R1-4 -> R3-2 (R3) | makespan 5" in user
    assert "if every request it answered goes to R2: makespan 9" in user


def trip_case(objects, select_all="R2", repair=None):
    """R1 (fixed, kitchen) holds the objects and asks for each one separately; R2 and R3 volunteer."""
    cfg = cfg4()
    offers = {"R1": Offer("R1", "kitchen", False, "fixed", has_items=list(objects),
                          item_places={o: "counter" for o in objects}),
              "R2": Offer("R2", "living_room", True, "light"), "R3": Offer("R3", "bedroom", True, "light")}
    n = len(objects)
    steps = [Step(f"R1-{i + 1}", "R1", "LOCAL", "pick_up", o, "kitchen", "counter", serves=0, from_room="kitchen")
             for i, o in enumerate(objects)]
    steps += [Step(f"R1-{n + i + 1}", "R1", "ASK_HELP", "bring", o, "living_room", "coffee_table",
                   after=[f"R1-{i + 1}"], serves=0, from_room="kitchen") for i, o in enumerate(objects)]
    vol = {"volunteer": [{"request": f"R1-{n + i + 1}", "decision": "YES", "type": "HELP", "verb": "bring",
                          "object": o, "after": None, "reason": "helper"} for i, o in enumerate(objects)]}
    plans = {"R1": Plan("R1", ["snack in the living room"], steps),
             "R2": Plan("R2", [HELPER_GOAL], []), "R3": Plan("R3", [HELPER_GOAL], [])}
    k = {"R2": 0, "R3": n}[select_all]
    llm = MockLLM(script={"propose:R1": {}, "propose:R2": vol, "propose:R3": vol, "repair": repair or {}, "graph": {
        "select": [{"request": f"R1-{n + i + 1}", "candidate": f"{select_all}-{i + 1}", "reason": "x"} for i in range(n)]}})
    log = EventLog()
    cands, dec = asyncio.run(run_stage3(cfg, offers, plans, llm, log))
    res = asyncio.run(run_stage4(cfg, plans, cands, dec, llm, log, offers=offers))
    return cfg, res


def test_two_requests_on_the_same_route_are_one_trip():
    """run2 task1 (10:54): "bring bread" and "bring kiwi" asked separately, the helper went twice."""
    cfg, res = trip_case(["bread", "kiwi"])
    text, rows = joint_plan(cfg, res)
    said = [r["text"] for r in rows if r["robot"] == "R2"]
    assert said == ["Move to the kitchen.", "Receive the bread and the kiwi from R1.",
                    "Bring the bread and the kiwi for R1 to the living room.",
                    "Put down the bread and the kiwi on the coffee table."], said
    assert "Give the bread and the kiwi to R2." in [r["text"] for r in rows]
    assert not res["held"] and not res["over_hands"]


def test_a_trip_carries_two_objects_at_most():
    cfg, res = trip_case(["bread", "kiwi"])
    one_trip = res["scenario"].makespan
    cfg, res = trip_case(["bread", "kiwi", "egg"])
    assert res["scenario"].makespan > one_trip
    said = [r["text"] for r in joint_plan(cfg, res)[1] if r["robot"] == "R2"]
    assert said.count("Move to the kitchen.") == 2, said


def test_default_fills_trips_and_spreads_them_over_the_helpers():
    cfg, res = trip_case(["bread", "kiwi", "egg", "apple"])
    g = res["graph"]
    assert g.default_selection() == {"R1-5": "R2-1", "R1-6": "R2-2", "R1-7": "R3-3", "R1-8": "R3-4"}
    assert g.scenario(g.default_selection()).makespan < res["scenario"].makespan


def test_late_plan_is_told_the_faster_spread_and_repair_may_reselect():
    """Everything given to one helper ends after the deadline: code shows the spread that is faster,
    and the repair round may give a decided request to another robot that answered it."""
    cfg, res = trip_case(["bread", "kiwi", "egg", "apple"])                 # Graph LLM: all four to R2
    al_makespan = res["scenario"].makespan
    assert al_makespan > cfg.deadline_min
    cfg, res2 = trip_case(["bread", "kiwi", "egg", "apple"], repair={"select": [
        {"request": "R1-7", "candidate": "R3-3", "reason": "spread"}, {"request": "R1-8", "candidate": "R3-4", "reason": "spread"}]})
    text = [p["text"] for p in res2["repair"]["problems"] if p["kind"] == "deadline"][0]
    assert "with R1-7 -> R3-3, R1-8 -> R3-4 it is" in text, text
    assert res2["scenario"].makespan < al_makespan and res2["scenario"].makespan <= cfg.deadline_min
    assert res2["selection"]["R1-7"] == "R3-3" and not res2["rejected_ops"]


def handover_case(graph):
    """run2 task1 (21:47): R1 picks up bread and tomato, puts the tomato back, picks up lettuce and
    kiwi, then asks for "bread, tomato" and "lettuce, kiwi" to be carried."""
    cfg = cfg4()
    food = ["bread", "tomato", "lettuce", "kiwi"]
    offers = {"R1": Offer("R1", "kitchen", False, "fixed", has_items=food, item_places={o: "counter" for o in food}),
              "R2": Offer("R2", "living_room", True, "light"), "R3": Offer("R3", "bedroom", True, "light")}
    L = lambda i, verb, obj, after: Step(f"R1-{i}", "R1", "LOCAL", verb, obj, "kitchen", "counter", after=after,
                                         serves=0, from_room="kitchen")
    ask = lambda i, obj, after: Step(f"R1-{i}", "R1", "ASK_HELP", "bring", obj, "living_room", "living_room",
                                     after=after, serves=0, from_room="kitchen", objects=obj.split(", "))
    plans = {"R1": Plan("R1", ["snack in the living room"], [
                 L(1, "pick_up", "bread", []), L(2, "pick_up", "tomato", ["R1-1"]), L(3, "put_down", "tomato", ["R1-2"]),
                 L(4, "pick_up", "lettuce", ["R1-3"]), L(5, "pick_up", "kiwi", ["R1-4"]),
                 ask(6, "bread, tomato", ["R1-3"]), ask(7, "lettuce, kiwi", ["R1-5"])]),
             "R2": Plan("R2", [HELPER_GOAL], []), "R3": Plan("R3", [HELPER_GOAL], [])}
    vol = lambda q, obj: {"volunteer": [{"request": q, "decision": "YES", "type": "HELP", "verb": "bring",
                                         "object": obj, "after": None, "reason": "helper"}]}
    llm = MockLLM(script={"propose:R1": {}, "propose:R2": vol("R1-6", "bread, tomato"),
                          "propose:R3": vol("R1-7", "lettuce, kiwi"), "graph": graph, "repair": {}})
    log = EventLog()
    cands, dec = asyncio.run(run_stage3(cfg, offers, plans, llm, log))
    res = asyncio.run(run_stage4(cfg, plans, cands, dec, llm, log, offers=offers))
    return cfg, res


SELECT_BOTH = [{"request": "R1-6", "candidate": "R2-1", "reason": "x"}, {"request": "R1-7", "candidate": "R3-1", "reason": "x"}]


def test_handover_gives_only_what_the_robot_holds():
    """The tomato was put back on the counter: R1 gives the bread, the helper takes the tomato there."""
    cfg, res = handover_case({"select": SELECT_BOTH})
    said = [r["text"] for r in joint_plan(cfg, res)[1]]
    assert "Give the bread to R2." in said and "Receive the bread from R1." in said
    assert "Pick up the tomato on the counter in the kitchen." in said
    assert "Bring the bread and the tomato for R1 to the living room." in said
    assert "Give the lettuce and the kiwi to R3." in said               # both are in R1's hands
    assert not any("Give the bread and the tomato" in x for x in said)
    assert not [p for p in res["repair"]["problems"] if p["kind"] == "not_held"]


def test_handover_follows_a_pick_up_that_left_the_plan():
    """The Graph LLM drops "pick up kiwi": the kiwi stays on the counter, so it is not handed over."""
    cfg, res = handover_case({"select": SELECT_BOTH, "drop": [
        {"step": "R1-5", "kind": "unneeded", "duplicate_of": None, "reason": "x"}]})
    said = [r["text"] for r in joint_plan(cfg, res)[1]]
    assert "Give the lettuce to R3." in said and "Pick up the kiwi on the counter in the kitchen." in said
    assert "Bring the lettuce and the kiwi for R1 to the living room." in said
    assert not [p for p in res["repair"]["problems"] if p["kind"] == "not_held"] and not res["held"]


def test_object_given_after_it_was_put_down_is_reported():
    """A robot's own plan that gives away what it put down is told to the repair round as a fact."""
    cfg = cfg4()
    offers = {"R1": Offer("R1", "kitchen", False, "fixed", has_items=["cup"], item_places={"cup": "counter"}),
              "R2": Offer("R2", "living_room", True, "light"), "R3": Offer("R3", "bedroom", True, "light")}
    plans = {"R1": Plan("R1", ["g"], [
        Step("R1-1", "R1", "LOCAL", "pick_up", "cup", "kitchen", "counter", serves=0, from_room="kitchen"),
        Step("R1-2", "R1", "LOCAL", "put_down", "cup", "kitchen", "counter", after=["R1-1"], serves=0, from_room="kitchen"),
        Step("R1-3", "R1", "LOCAL", "put_down", "cup", "kitchen", "sink", after=["R1-2"], serves=0, from_room="kitchen")]),
        "R2": Plan("R2", [HELPER_GOAL], []), "R3": Plan("R3", [HELPER_GOAL], [])}
    res = asyncio.run(run_stage4(cfg, plans, [], [], MockLLM(script={"graph": {}, "repair": {}}), EventLog(), offers=offers))
    texts = [p["text"] for p in res["repair"]["problems"] if p["kind"] == "not_held"]
    assert len(texts) == 1 and "R1 does not hold the cup then (it let go of it in R1-2)" in texts[0], texts


# ----------------------------------------------------------------------------- same kind of object in two rooms

def laptops_case(graph):
    """run2 task1: R2 has a laptop on the living room sofa, R3 has another one on the bedroom desk."""
    cfg = cfg4()
    offers = {"R1": Offer("R1", "kitchen", False, "fixed"),
              "R2": Offer("R2", "living_room", True, "light", has_items=["laptop"], item_places={"laptop": "sofa"}),
              "R3": Offer("R3", "bedroom", True, "light", has_items=["laptop"], item_places={"laptop": "desk"})}
    plans = {"R1": Plan("R1", [HELPER_GOAL], []),
             "R2": Plan("R2", ["g"], [
                 Step("R2-1", "R2", "LOCAL", "pick_up", "laptop", "living_room", "sofa", serves=0, from_room="living_room"),
                 Step("R2-2", "R2", "LOCAL", "put_down", "laptop", "living_room", "coffee_table", after=["R2-1"],
                      serves=0, from_room="living_room")]),
             "R3": Plan("R3", ["g"], [
                 Step("R3-1", "R3", "LOCAL", "pick_up", "laptop", "bedroom", "desk", serves=0, from_room="bedroom"),
                 Step("R3-2", "R3", "LOCAL", "bring", "laptop", "living_room", "living_room", after=["R3-1"],
                      serves=0, from_room="bedroom"),
                 Step("R3-3", "R3", "LOCAL", "put_down", "laptop", "living_room", "sofa", after=["R3-2"],
                      serves=0, from_room="living_room")])}
    llm = MockLLM(script={"graph": graph, "repair": {}})
    res = asyncio.run(run_stage4(cfg, plans, [], [], llm, EventLog(), offers=offers))
    return res, [e for e in llm.io_log if e["key"] == "graph"][0]["user"]


def test_two_objects_of_one_kind_are_asked_about_not_listed_as_duplicates():
    res, user = laptops_case({})
    assert ("K1: laptop | R2: living_room/sofa -> living_room/coffee_table (R2-1, R2-2) | "
            "R3: bedroom/desk -> living_room/sofa (R3-1, R3-2, R3-3)") in user
    assert "POSSIBLE DUPLICATES\n(none)" in user
    # no answer: both laptops stay, and the check on the finished plan does not call them duplicates
    assert res["copies"][0]["status"] == "not answered" and len(res["scenario"].alive) == 5
    assert not [p for p in res["problems_left"] if p["kind"] == "duplicate"]


def test_task_needs_one_object_then_the_other_robots_whole_chain_leaves():
    res, _ = laptops_case({"copies": [{"check": "K1", "need": "one", "keep": "R2", "reason": "one person"}]})
    assert sorted(res["scenario"].alive) == ["R2-1", "R2-2"] and not res["held"] and not res["rejected_ops"]
    assert res["copies"][0]["removed"] == ["R3-1", "R3-2", "R3-3"]


def test_task_needs_every_object_then_both_stay():
    res, _ = laptops_case({"copies": [{"check": "K1", "need": "all", "keep": None, "reason": "two people"}]})
    assert len(res["scenario"].alive) == 5 and not res["held"]


def test_steps_of_such_objects_are_not_removed_one_by_one():
    """What happened in run2 task1: the put-down was merged and the carry dropped, the pick-up stayed."""
    res, _ = laptops_case({"merge": [{"keep": "R2-1", "drop": ["R3-1"], "reason": "x"},
                                     {"keep": "R2-2", "drop": ["R3-3"], "reason": "x"}],
                           "drop": [{"step": "R3-2", "kind": "unneeded", "duplicate_of": None, "reason": "x"}]})
    assert len(res["rejected_ops"]) == 3 and "copies check K1" in res["rejected_ops"][0]["why"]
    assert len(res["scenario"].alive) == 5 and not res["held"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok ", name)
