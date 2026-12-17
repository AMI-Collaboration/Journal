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

from core import HANDLING_VERBS, MAX_OBJECTS_IN_HANDS, PICK_VERBS, RELEASE_VERBS, human, PLAN_TYPES, REQUEST_TYPES, EventLog, Offer, Plan, Robot, Step, TaskConfig, as_objects, norm_name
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
                "target": None, "after": [], "enables": None, "serves": None}, ["not a JSON object"]
    typ = str(raw.get("type") or "").strip().upper()
    if typ not in PLAN_TYPES:
        flags.append(f'type "{raw.get("type")}" is not LOCAL/RECEIVE/ASK_HELP; kept as LOCAL')
        typ = "LOCAL"
    verb = norm_name(raw.get("verb"))
    objects = as_objects(raw.get("object") if raw.get("object") is not None else raw.get("objects"))
    if not verb:
        flags.append("verb is missing")
    if not objects:
        flags.append("object is missing")
    if norm_name(verb) in HANDLING_VERBS and len(objects) > MAX_OBJECTS_IN_HANDS:
        flags.append(f"{len(objects)} objects in one step, but a robot has two hands"
                     f" (at most {MAX_OBJECTS_IN_HANDS} objects)")
    vague = [o for o in objects if set(norm_name(o).split("_")) & VAGUE_WORDS]
    if vague:
        flags.append(f"object is a group word, not a real object: {', '.join(vague)}")
    if typ == "RECEIVE":
        verb = "receive"
    room = robot.room if _blank(raw.get("room")) else norm_name(raw.get("room"))
    if room not in cfg.rooms:
        flags.append(f'room "{raw.get("room")}" is not a room of this home')
    if typ == "LOCAL" and not robot.mobile and room != robot.room:
        flags.append(f"capability: fixed robot working outside its room ({room})")
    if typ == "ASK_HELP" and not robot.mobile and room != robot.room and verb != "bring":
        flags.append(f'work in another room ({room}) by a fixed robot: its objects must be carried there'
                     f' ("bring"), but the verb is "{verb}"')
    place = norm_name(raw.get("place")) or None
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
            "after": after, "enables": enables, "serves": serves}, flags


PUT_VERBS = {"put_down", "put", "place", "set", "set_down", "drop", "store", "put_away", "hang", "return"}


def rule_problems(steps: list[Step]) -> list[tuple[str, str]]:
    """World rules a robot's own plan can break by itself, in its own step order:
    (0) one step handles more than two objects (also a request: someone carries them),
    (1) it holds more than two objects at once, (2) it puts down an object that no earlier step of
    its plan picked up, received or made. Returns [(step id, problem text)]."""
    out, held, seen = [], set(), set()
    for k, s in enumerate(steps, 1):
        v = norm_name(s.verb)
        if len(s.keys) > MAX_OBJECTS_IN_HANDS and (v in HANDLING_VERBS or s.type in ("RECEIVE", "ASK_HELP")):
            out.append((s.id, f"step {k - 1} ({s.verb} {s.object}): {len(s.keys)} objects in one step, but a robot "
                              f"has two hands. Split it into steps of at most two objects."))
        if s.type == "RECEIVE" or (s.type == "LOCAL" and v in PICK_VERBS):
            if s.type == "RECEIVE":
                # what I carry for others and no later step of mine uses is handed over (Stage 3) before I receive more
                later = set().union(*(t.keys for t in steps[k:])) if k < len(steps) else set()
                held -= {x for x in held if x not in later}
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
        if s.type == "LOCAL" and v not in HANDLING_VERBS and s.keys and len(held) > 1:
            out.append((s.id, f"step {k - 1} ({s.verb} {s.object}): you hold {len(held)} objects "
                              f"({', '.join(human(x) for x in sorted(held))}) while you work on an object, but you may hold "
                              f"only one then. Put the others down first."))
        seen |= s.keys
    return out


def build_plan(out: dict | None, robot: Robot, cfg: TaskConfig, log: EventLog) -> Plan:
    if out is None:
        return Plan(robot.id)
    goals = out.get("goals") if isinstance(out.get("goals"), list) else []
    goals = [str(g) for g in goals]
    raw_steps = out.get("steps") if isinstance(out.get("steps"), list) else []
    ids = [f"{robot.id}-{i + 1}" for i in range(len(raw_steps))]
    steps = []
    for i, raw in enumerate(raw_steps):
        f, flags = read_step(raw, i, robot, cfg, len(raw_steps), len(goals))
        s = Step(ids[i], robot.id, f["type"], f["verb"], ", ".join(f["objects"]), f["room"], f["place"],
                 f["target"], [ids[a] for a in f["after"]],
                 ids[f["enables"]] if f["enables"] is not None else None,
                 f["serves"], origin="plan", flags=flags, objects=f["objects"])
        steps.append(s)
    return Plan(robot.id, goals, steps)


async def make_plan(cfg: TaskConfig, robot: Robot, offers: dict[str, Offer], llm: BaseLLM,
                    log: EventLog, share_offers: bool = True) -> Plan:
    system = prompt("plan_system", agent=robot.id, room=robot.room, mobility=robot.mobility,
                    capability=robot.capability, rooms=", ".join(cfg.rooms))
    others = "\n\n".join(offer_block(offers[r.id], r, public_only=not share_offers)
                         for r in cfg.robots if r.id != robot.id) or "(none)"
    user = prompt("plan_user", task=cfg.task, rooms=", ".join(cfg.rooms),
                  my_offer=offer_block(offers[robot.id], robot, with_reasoning=True), other_offers=others)
    out = await llm.complete(system, user, key=f"plan:{robot.id}")
    if out is None:
        log.add("stage2", "invalid_json", robot=robot.id, detail="empty plan used")
        return Plan(robot.id)
    plan = build_plan(out, robot, cfg, log)
    probs = rule_problems(plan.steps)
    if probs:
        log.add("stage2", "rule_check", robot=robot.id, problems=[p for _, p in probs])
        fix_user = (user + "\n\nYOUR PLAN BREAKS THE WORLD RULES (steps counted from 0):\n"
                    + "\n".join(f"- {p}" for _, p in probs)
                    + "\n\nYOUR PLAN:\n" + json.dumps(out, ensure_ascii=False)
                    + "\n\nWrite your whole plan again. Fix only these problems and keep everything else.")
        out2 = await llm.complete(system, fix_user, key=f"plan:{robot.id}:fix")
        plan2 = build_plan(out2, robot, cfg, log) if out2 is not None else None
        probs2 = rule_problems(plan2.steps) if plan2 is not None and plan2.steps else None
        if probs2 is not None and len(probs2) < len(probs):
            log.add("stage2", "rule_fix", robot=robot.id, kept="rewrite", remaining=[p for _, p in probs2],
                    first_answer=out)
            plan, probs = plan2, probs2
        else:
            log.add("stage2", "rule_fix", robot=robot.id, kept="first answer",
                    detail="the rewrite did not reduce the problems", rewrite=out2)
        by_id = {s.id: s for s in plan.steps}
        for sid, p in probs:
            by_id[sid].flags.append("world rule: " + p.split(": ", 1)[1])
    for s in plan.steps:
        if s.flags:
            log.add("stage2", "flagged", robot=robot.id, step=s.id, flags=s.flags)
    return plan


async def run_stage2(cfg: TaskConfig, offers: dict[str, Offer], llm: BaseLLM, log: EventLog,
                     share_offers: bool = True) -> dict[str, Plan]:
    plans = await asyncio.gather(*(make_plan(cfg, r, offers, llm, log, share_offers) for r in cfg.robots))
    return {p.robot: p for p in plans}
