"""Stage 2 - Local Plan.

Each robot writes only its own steps (LOCAL / RECEIVE / ASK_HELP). One LLM call per robot, in
parallel. Nothing the robot writes is removed by code: code only turns the output into graph nodes.
World-rule self-check: when code finds that the plan breaks a world rule that only the robot itself
can fix (it holds more than two objects at once, or puts down an object it never picked up,
received or made), the same robot is asked ONCE to rewrite its plan, with the problems listed. The
rewrite is kept only if it has fewer problems; both answers are logged, and problems that remain are
noted in the steps' flags for Stage 4. A reference that cannot be used (an index that does not exist, enables
on a LOCAL step, ...) is ignored and noted in the step's `flags`; a step that seems to break the
robot's capability (a fixed robot working in another room) is kept and flagged, and Stage 4 decides.
"""
from __future__ import annotations

import asyncio
import json

from core import CARRY_VERBS, HANDLING_VERBS, HELPER_GOAL, MAX_OBJECTS_IN_HANDS, MOVE_VERBS, PICK_VERBS, RELEASE_VERBS, human, PLAN_TYPES, REQUEST_TYPES, EventLog, Offer, Plan, Robot, Step, TaskConfig, as_objects, norm_name
from llm import BaseLLM, prompt
from stage1_offer import offer_block


def _as_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        return int(v.strip())
    return None


def _blank(v) -> bool:
    return v in (None, "", "null")


# Group words that name no real object ("personal items", "work essentials"). Only flagged.
VAGUE_WORDS = {"item", "items", "thing", "things", "stuff", "essential", "essentials",
               "belonging", "belongings", "object", "objects", "supplies"}


def read_step(raw, i: int, robot: Robot, cfg: TaskConfig, n_steps: int, n_goals: int) -> tuple[dict, list[str]]:
    """Raw step -> fields for a graph node, plus notes. Spelling is normalized; nothing is dropped."""
    flags = []
    if not isinstance(raw, dict):
        return {"type": "LOCAL", "verb": "", "objects": as_objects(str(raw)), "room": robot.room, "place": None,
                "target": None, "after": [], "enables": None, "serves": None, "from_room": None}, ["not a JSON object"]
    typ = str(raw.get("type") or "").strip().upper()
    if typ not in PLAN_TYPES:
        flags.append(f'type "{raw.get("type")}" is not LOCAL/RECEIVE/ASK_HELP; kept as LOCAL')
        typ = "LOCAL"
    verb = norm_name(raw.get("verb"))
    objects = as_objects(raw.get("object") if raw.get("object") is not None else raw.get("objects"))
    # a "move" step: the robot itself goes to another room; it handles no object
    move = typ == "LOCAL" and verb in MOVE_VERBS and all(norm_name(o) in cfg.rooms for o in objects)
    if move:
        objects = []
    if not verb:
        flags.append("verb is missing")
    if not objects and not move:
        flags.append("object is missing")
    if norm_name(verb) in HANDLING_VERBS and len(objects) > MAX_OBJECTS_IN_HANDS:
        flags.append(f"{len(objects)} objects in one step, but a robot has two hands"
                     f" (at most {MAX_OBJECTS_IN_HANDS} objects)")
    vague = [o for o in objects if set(norm_name(o).split("_")) & VAGUE_WORDS]
    if vague:
        flags.append(f"object is a group word, not a real object: {', '.join(vague)}")
    if typ == "RECEIVE":
        verb = "receive"
    # start_room / end_room. `room` of the node is where the step ends ("bring", "move": the
    # destination). The old format (one "room" field, null = own room) is still read.
    old_format = "start_room" not in raw and "end_room" not in raw and "room" in raw
    if old_format:
        room = robot.room if _blank(raw.get("room")) else norm_name(raw.get("room"))
        from_room = None
        if room not in cfg.rooms:
            flags.append(f'room "{raw.get("room")}" is not a room of this home')
    else:
        start_raw, end_raw = raw.get("start_room"), raw.get("end_room")
        if _blank(start_raw):
            flags.append("start_room is missing")
        if _blank(end_raw):
            flags.append("end_room is missing")
        room = norm_name(end_raw) if not _blank(end_raw) else (
            norm_name(start_raw) if not _blank(start_raw) else robot.room)
        from_room = norm_name(start_raw) if not _blank(start_raw) else room
        if room not in cfg.rooms:
            flags.append(f'end_room "{end_raw}" is not a room of this home')
        if from_room not in cfg.rooms:
            flags.append(f'start_room "{start_raw}" is not a room of this home')
    if typ == "LOCAL" and not robot.mobile and (room != robot.room or (from_room or room) != robot.room):
        flags.append(f"capability: fixed robot working outside its room ({room})")
    if typ == "ASK_HELP" and not robot.mobile and room != robot.room and verb != "bring":
        flags.append(f'work in another room ({room}) by a fixed robot: its objects must be carried there'
                     f' ("bring"), but the verb is "{verb}"')
    place = norm_name(raw.get("place")) or None
    if place in ("null", "none"):
        place = None
    if place is None and not old_format and not move:
        flags.append("place is missing")
    serves = _as_int(raw.get("serves"))
    if serves is not None and not (0 <= serves < n_goals):
        flags.append(f"serves={raw.get('serves')} is not a goal index; ignored")
        serves = None
    after_raw = raw.get("after") or []
    after_raw = after_raw if isinstance(after_raw, list) else [after_raw]
    after = []
    for a in after_raw:
        ai = _as_int(a)
        if ai is None or not (0 <= ai < i):
            flags.append(f"after={a} is not an earlier step; ignored")
        else:
            after.append(ai)
    enables = None
    if not _blank(raw.get("enables")):
        e = _as_int(raw.get("enables"))
        if typ not in REQUEST_TYPES:
            flags.append("enables on a LOCAL step; ignored")
        elif e is None or not (i < e < n_steps):
            flags.append(f"enables={raw.get('enables')} is not a later step; ignored")
        else:
            enables = e
    target = None
    if not _blank(raw.get("target")):
        t = str(raw.get("target")).strip().upper()
        if typ not in REQUEST_TYPES:
            flags.append("target on a LOCAL step; ignored")
        elif t not in cfg.ids or t == robot.id:
            flags.append(f"target={raw.get('target')} is not another robot; ignored")
        else:
            target = t
    return {"type": typ, "verb": verb, "objects": objects, "room": room, "place": place, "target": target,
            "after": after, "enables": enables, "serves": serves, "from_room": from_room}, flags


PUT_VERBS = {"put_down", "put", "place", "set", "set_down", "drop", "store", "put_away", "hang", "return"}


def rule_problems(steps: list[Step], home: str | None = None) -> list[tuple[str, str]]:
    """World rules a robot's own plan can break by itself, in its own step order:
    (0) one step handles more than two objects (also a request: someone carries them),
    (1) it holds more than two objects at once, (2) it puts down an object that no earlier step of
    its plan picked up, received or made, (3) with `home` (the robot's own room): a step starts in
    a room the robot is not in (a move between rooms was not written), or a step other than
    "move" / "bring" changes room. Returns [(step id, problem text)]."""
    out, held, seen = [], set(), set()
    here = home
    for k, s in enumerate(steps, 1):
        v = norm_name(s.verb)
        if home and s.from_room and s.type != "ASK_HELP":      # ASK_HELP is done by the helper
            what = f"step {k - 1} ({s.verb} {s.object})".replace(" )", ")")
            if s.from_room != here:
                out.append((s.id, f"{what}: your earlier steps leave you in the {human(here)}, but this step "
                                  f"starts in the {human(s.from_room)}. Write a LOCAL \"move\" step before it "
                                  f"(start_room {here}, end_room {s.from_room}), or correct start_room."))
            elif s.from_room != s.room and not (s.is_move or v in CARRY_VERBS):
                out.append((s.id, f"{what}: start_room and end_room differ, but only \"move\" and \"bring\" "
                                  f"change the room. Write a \"move\" step first, then this step with the "
                                  f"same start_room and end_room."))
            here = s.room
        if len(s.keys) > MAX_OBJECTS_IN_HANDS and (v in HANDLING_VERBS or s.type in ("RECEIVE", "ASK_HELP")):
            out.append((s.id, f"step {k - 1} ({s.verb} {s.object}): {len(s.keys)} objects in one step, but a robot "
                              f"has two hands. Split it into steps of at most two objects."))
        if s.type == "RECEIVE" or (s.type == "LOCAL" and v in PICK_VERBS):
            held |= s.keys
            if len(held) > MAX_OBJECTS_IN_HANDS:
                out.append((s.id, f"step {k - 1} ({s.verb} {s.object}): you would hold {len(held)} objects "
                                  f"({', '.join(human(x) for x in sorted(held))}), but you have two hands. Put down or carry "
                                  f"objects before you pick up more."))
        elif s.type == "LOCAL" and v in PUT_VERBS:
            missing = s.keys - held - seen
            if missing:
                out.append((s.id, f"step {k - 1} ({s.verb} {s.object}): you never picked up, received or made "
                                  f"{', '.join(human(x) for x in sorted(missing))}. Pick it up first or remove the step."))
            held -= s.keys
        elif v in RELEASE_VERBS or (s.type == "ASK_HELP" and v == "bring"):
            held -= s.keys
        seen |= s.keys
    return out


def reach_problems(steps: list[Step], offer: Offer | None) -> list[tuple[str, str]]:
    """A fixed robot's own step that handles an object it said it cannot reach (hidden in a place
    it does not see from its spot). Returns [(step id, problem text)]."""
    far = {norm_name(x): x for x in (offer.out_of_reach if offer else [])}
    out = []
    for k, s in enumerate(steps):
        hit = sorted(s.keys & set(far))
        if not hit or s.type == "ASK_HELP":
            continue
        names = ", ".join(human(x) for x in hit)
        where = offer.item_places.get(far[hit[0]]) or "a place you cannot see"
        out.append((s.id, f"step {k} ({s.verb} {s.object}): {names} is out of your reach (it is in the {where}, "
                          f"which you cannot see from your spot), so you cannot handle it. Remove this step. If the "
                          f"task needs it, write one ASK_HELP \"bring\" step for it (start_room = your room, "
                          f"end_room = where it must go): the helper takes it from the {where}."))
    return out


REQUIRED_NOTES = ("verb is missing", "object is missing", "start_room is missing", "end_room is missing",
                  "place is missing")


def missing_problems(steps: list[Step]) -> list[tuple[str, str]]:
    """Required fields left blank (type, verb, object, start_room, end_room, place), from the notes
    that read_step wrote. Returns [(step id, problem text)]."""
    out = []
    for k, s in enumerate(steps):
        for f in s.flags:
            if f in REQUIRED_NOTES or f.startswith("type "):
                what = f"step {k} ({s.verb} {s.object})".replace(" )", ")").replace("( ", "(")
                out.append((s.id, f"{what}: {f}. No field may be blank: fill it in."))
    return out


def build_plan(out: dict | None, robot: Robot, cfg: TaskConfig, log: EventLog) -> Plan:
    if out is None:
        return Plan(robot.id)
    goals = out.get("goals") if isinstance(out.get("goals"), list) else []
    goals = [str(g) for g in goals]
    raw_steps = out.get("steps") if isinstance(out.get("steps"), list) else []
    if not raw_steps and not goals:       # no work of its own: its goal is to help (Stage 3)
        goals = [HELPER_GOAL]
        log.add("stage2", "helper_goal_added", robot=robot.id)
    ids = [f"{robot.id}-{i + 1}" for i in range(len(raw_steps))]
    steps = []
    for i, raw in enumerate(raw_steps):
        f, flags = read_step(raw, i, robot, cfg, len(raw_steps), len(goals))
        s = Step(ids[i], robot.id, f["type"], f["verb"], ", ".join(f["objects"]), f["room"], f["place"],
                 f["target"], [ids[a] for a in f["after"]],
                 ids[f["enables"]] if f["enables"] is not None else None,
                 f["serves"], origin="plan", flags=flags, objects=f["objects"], from_room=f["from_room"])
        steps.append(s)
    return Plan(robot.id, goals, steps)


async def make_plan(cfg: TaskConfig, robot: Robot, offers: dict[str, Offer], llm: BaseLLM,
                    log: EventLog, share_offers: bool = True) -> Plan:
    system = prompt("plan_system", agent=robot.id, room=robot.room, mobility=robot.mobility,
                    capability=robot.capability, rooms=", ".join(cfg.rooms))
    others = "\n\n".join(offer_block(offers[r.id], r, public_only=not share_offers)
                         for r in cfg.robots if r.id != robot.id) or "(none)"
    user = prompt("plan_user", task=cfg.task, main_room=cfg.main_room_line, rooms=", ".join(cfg.rooms),
                  my_offer=offer_block(offers[robot.id], robot, with_reasoning=True), other_offers=others)
    out = await llm.complete(system, user, key=f"plan:{robot.id}")
    if out is None:
        log.add("stage2", "invalid_json", robot=robot.id, detail="empty plan used")
        return Plan(robot.id)
    plan = build_plan(out, robot, cfg, log)

    def check(p: Plan) -> list[tuple[str, str]]:
        return (rule_problems(p.steps, robot.room) + missing_problems(p.steps)
                + reach_problems(p.steps, offers.get(robot.id)))

    probs = check(plan)
    if probs:
        log.add("stage2", "rule_check", robot=robot.id, problems=[p for _, p in probs])
        fix_user = (user + "\n\nYOUR PLAN BREAKS THE RULES (steps counted from 0):\n"
                    + "\n".join(f"- {p}" for _, p in probs)
                    + "\n\nYOUR PLAN:\n" + json.dumps(out, ensure_ascii=False)
                    + "\n\nWrite your whole plan again. Fix only these problems and keep everything else.")
        out2 = await llm.complete(system, fix_user, key=f"plan:{robot.id}:fix")
        plan2 = build_plan(out2, robot, cfg, log) if out2 is not None else None
        probs2 = check(plan2) if plan2 is not None and plan2.steps else None
        if probs2 is not None and len(probs2) < len(probs):
            log.add("stage2", "rule_fix", robot=robot.id, kept="rewrite", remaining=[p for _, p in probs2],
                    first_answer=out)
            plan, probs = plan2, probs2
        else:
            log.add("stage2", "rule_fix", robot=robot.id, kept="first answer",
                    detail="the rewrite did not reduce the problems", rewrite=out2)
        by_id = {s.id: s for s in plan.steps}
        for sid, p in rule_problems(plan.steps, robot.room):     # blank fields are already noted
            by_id[sid].flags.append("world rule: " + p.split(": ", 1)[1])
        for sid, p in reach_problems(plan.steps, offers.get(robot.id)):
            by_id[sid].flags.append("capability: " + p.split(": ", 1)[1].split(" Remove this step")[0])
    for s in plan.steps:
        if s.flags:
            log.add("stage2", "flagged", robot=robot.id, step=s.id, flags=s.flags)
    return plan


async def run_stage2(cfg: TaskConfig, offers: dict[str, Offer], llm: BaseLLM, log: EventLog,
                     share_offers: bool = True) -> dict[str, Plan]:
    plans = await asyncio.gather(*(make_plan(cfg, r, offers, llm, log, share_offers) for r in cfg.robots))
    return {p.robot: p for p in plans}
