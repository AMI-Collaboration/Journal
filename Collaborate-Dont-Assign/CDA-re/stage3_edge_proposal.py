"""Stage 3 - Edge Proposal.

Every RECEIVE / ASK_HELP from Stage 2 is a request. Each robot sees the requests addressed to it
(it must answer YES or NO to each) and the other requests (it may volunteer). A YES or a volunteer
adds ONE answer step (PASS / HELP) to that robot and becomes a candidate edge.
A robot may also PROPOSE a step that nobody asked for, when another robot's goal clearly needs it
(for example bringing food that a fixed robot prepared to the room where it is needed). A proposal
is the robot's own step (a HELP for that goal), so nobody is assigned. Stage 4 chooses among
candidates and decides which proposals to adopt. One LLM call per robot, in parallel.
"""
from __future__ import annotations

import asyncio

from core import ANSWER_OF, Candidate, EventLog, Offer, Plan, Robot, Step, TaskConfig, as_objects, norm_name, robot_number
from llm import BaseLLM, prompt
from stage1_offer import offer_block


# ----------------------------------------------------------------------------- shared rules
def requests_of(plans: dict[str, Plan]) -> list[Step]:
    return [s for p in plans.values() for s in p.steps if s.is_request]


def answer_allowed(cfg: TaskConfig, provider: Robot, request: Step) -> tuple[bool, str]:
    """Mobility is the only capability that code checks."""
    requester = cfg.robot(request.robot)
    if provider.id == requester.id:
        return False, "a robot cannot answer its own request"
    if request.type == "ASK_HELP":
        if request.verb == "bring" and not provider.mobile:
            return False, "a fixed robot cannot carry an object to another room"
        if request.room != provider.room and not provider.mobile:
            return False, f"a fixed robot cannot help in another room ({request.room})"
    else:   # RECEIVE -> PASS
        if not provider.mobile and not requester.mobile and provider.room != requester.room:
            return False, "two fixed robots in different rooms cannot hand over an object"
    return True, ""


def answer_room(cfg: TaskConfig, provider: Robot, request: Step) -> str:
    if request.type == "ASK_HELP":
        return request.room
    return request.room if provider.mobile else provider.room


def make_answer(plan: Plan, provider: Robot, request: Step, after: str | None, obj,
                reason: str, cfg: TaskConfig) -> Step:
    n = len(plan.steps) + len(plan.answers) + 1
    typ = ANSWER_OF[request.type]
    verb = "give" if typ == "PASS" else request.verb
    objects = as_objects(obj) if (typ == "PASS" and as_objects(obj)) else list(request.objects)
    return Step(f"{provider.id}-{n}", provider.id, typ, verb, ", ".join(objects), answer_room(cfg, provider, request),
                place=request.place if typ == "HELP" else None, target=request.robot,
                after=[after] if after else [], origin="stage3", answers=request.id, reason=reason,
                objects=objects)


# ----------------------------------------------------------------------------- prompt text
def _loc(s: Step) -> str:
    """@room/place; a step that changes room ("move", "bring") is written @start_room->end_room."""
    rooms = f"{s.from_room}->{s.room}" if s.from_room and s.from_room != s.room else s.room
    return f"@{rooms}" + (f"/{s.place}" if s.place else "")


def request_line(cfg: TaskConfig, s: Step, plans: dict[str, Plan]) -> str:
    r = cfg.robot(s.robot)
    needed = "-"
    if s.enables:
        e = next((x for x in plans[s.robot].steps if x.id == s.enables), None)
        needed = f"{e.verb} {e.object}" if e else "-"
    return (f"{s.id} | from {s.robot} ({r.room}, {r.mobility_tag}) | {s.type} {s.verb} {s.object} "
            f"{_loc(s)} | needed for: {needed}")


def steps_lines(plan: Plan) -> str:
    return "\n".join(f"{i}: {s.type} {s.verb} {s.object} {_loc(s)}" for i, s in enumerate(plan.steps)) or "(none)"


def other_steps_text(cfg: TaskConfig, plans: dict[str, Plan], me: str) -> str:
    rows = []
    for rid in sorted(plans, key=robot_number):
        if rid == me:
            continue
        r = cfg.robot(rid)
        goals = "; ".join(f"[{i}] {g}" for i, g in enumerate(plans[rid].goals)) or "(none)"
        rows.append(f"{rid} ({r.room}, {r.mobility_tag}) goals: {goals}")
        rows += [f"  {s.id} {s.type} {s.verb} {s.object} {_loc(s)}" for s in plans[rid].steps] or ["  (no steps)"]
    return "\n".join(rows) or "(none)"


# A robot that wrote no steps in Stage 2 (goal "help other robots") gets this block in its prompt.
HELPER_ROLE = """
YOUR ROLE IN THIS TASK: HELPER
You have no steps of your own for this task: your goal is to help the other robots. Be active.
- Volunteer for EVERY request in OTHER REQUESTS that passes the checks below, even if it is
  addressed to another robot. For you this replaces "If unsure, do not volunteer".
- Then read every other robot's goals and steps, and propose every step that a goal still needs
  and nobody does: carrying a prepared object to the room where it is needed, or doing work in a
  room for a robot that cannot go there.
- Work that is already written as a request is answered (targeted or volunteer), not proposed again.
Return nothing only when no request and no goal passes the checks.
"""


# ----------------------------------------------------------------------------- one robot
async def propose(cfg: TaskConfig, robot: Robot, offers: dict[str, Offer], plans: dict[str, Plan],
                  llm: BaseLLM, log: EventLog) -> list[dict]:
    """Returns decision records: {request, robot, decision, source, reason, answer?, status, why?}."""
    reqs = [q for q in requests_of(plans) if q.robot != robot.id]
    addressed = [q for q in reqs if q.target == robot.id]
    others = [q for q in reqs if q.target != robot.id]
    system = prompt("propose_system", agent=robot.id, room=robot.room, mobility=robot.mobility,
                    capability=robot.capability, role=HELPER_ROLE if plans[robot.id].helper else "")
    user = prompt("propose_user", task=cfg.task, rooms=", ".join(cfg.rooms),
                  my_offer=offer_block(offers[robot.id], robot),
                  my_steps=steps_lines(plans[robot.id]),
                  targeted_requests="\n".join(request_line(cfg, q, plans) for q in addressed) or "(none)",
                  other_requests="\n".join(request_line(cfg, q, plans) for q in others) or "(none)",
                  other_steps=other_steps_text(cfg, plans, robot.id))
    out = await llm.complete(system, user, key=f"propose:{robot.id}")
    if out is None:
        log.add("stage3", "invalid_json", robot=robot.id)
        out = {}
    by_id = {q.id: q for q in reqs}
    records, seen = [], set()

    def handle(a: dict, source: str):
        rid = str(a.get("request") or "").strip().upper()
        decision = "YES" if source == "volunteer" else str(a.get("decision") or "").strip().upper()
        rec = {"request": rid, "robot": robot.id, "source": source, "decision": decision,
               "reason": str(a.get("reason") or "")}
        if rid not in by_id:
            rec.update(status="rejected", why="unknown request id or own request")
        elif rid in seen:
            rec.update(status="rejected", why="duplicate answer to the same request")
        elif decision not in ("YES", "NO"):
            rec.update(status="rejected", why="decision must be YES or NO")
        else:
            seen.add(rid)
            if decision == "NO":
                rec.update(status="no")
            else:
                q = by_id[rid]
                typ = str(a.get("type") or "").strip().upper()
                ok, why = answer_allowed(cfg, robot, q)
                after_i = a.get("after")
                after_id = None
                steps = plans[robot.id].steps
                if after_i not in (None, "", "null"):
                    try:
                        after_id = steps[int(after_i)].id
                    except (ValueError, TypeError, IndexError):
                        ok, why = False, f"after={after_i} is not an index of your steps"
                if typ != ANSWER_OF[q.type]:
                    ok, why = False, f"{q.type} must be answered with {ANSWER_OF[q.type]}"
                far = {norm_name(x) for x in offers[robot.id].out_of_reach} if robot.id in offers else set()
                if typ == "PASS" and far & ({norm_name(o) for o in as_objects(a.get("object"))} | q.keys):
                    ok, why = False, "the object is out of this fixed robot's reach; it cannot hand it over"
                if not ok:
                    rec.update(status="rejected", why=why)
                else:
                    step = make_answer(plans[robot.id], robot, q, after_id, a.get("object"), rec["reason"], cfg)
                    plans[robot.id].answers.append(step)
                    rec.update(status="accepted", answer=step.id)
        records.append(rec)

    for a in out.get("targeted") or []:
        if isinstance(a, dict):
            handle(a, "targeted")
    for a in out.get("volunteer") or []:
        if isinstance(a, dict):
            handle(a, "volunteer")
    for a in out.get("propose") or []:
        if isinstance(a, dict):
            records.append(handle_proposal(cfg, robot, plans, a))
    for q in addressed:          # addressed requests that got no answer
        if q.id not in seen:
            records.append({"request": q.id, "robot": robot.id, "source": "targeted", "decision": "NO",
                            "reason": "no answer", "status": "no"})
    for r in records:
        if r["status"] == "rejected":
            log.add("stage3", "answer_rejected", **{k: r.get(k) for k in ("request", "robot", "source", "why")})
    return records


def handle_proposal(cfg: TaskConfig, robot: Robot, plans: dict[str, Plan], a: dict) -> dict:
    """A step proposed without a request, for another robot's goal. Kept as the proposer's HELP step."""
    who = str(a.get("for") or "").strip().upper()
    rec = {"request": None, "robot": robot.id, "source": "proposal", "decision": "YES",
           "reason": str(a.get("reason") or ""), "for": who}
    verb, objects = norm_name(a.get("verb")), as_objects(a.get("object"))
    room = norm_name(a.get("room")) if a.get("room") not in (None, "", "null") else robot.room
    goal = a.get("goal")
    goal = goal if isinstance(goal, int) and not isinstance(goal, bool) else None
    if who not in plans or who == robot.id:
        rec.update(status="rejected", why="'for' must be another robot")
    elif not verb or not objects:
        rec.update(status="rejected", why="verb and object are required")
    elif room not in cfg.rooms:
        rec.update(status="rejected", why=f"room {a.get('room')} is not a room of this home")
    elif not robot.mobile and (room != robot.room or verb == "bring"):
        rec.update(status="rejected", why="a fixed robot cannot work in another room or carry objects")
    else:
        if goal is not None and not (0 <= goal < len(plans[who].goals)):
            goal = None
        all_ids = {s.id for p in plans.values() for s in p.steps}
        after = str(a.get("after_step") or "").strip().upper()
        n = len(plans[robot.id].steps) + len(plans[robot.id].answers) + 1
        step = Step(f"{robot.id}-{n}", robot.id, "HELP", verb, ", ".join(objects), room,
                    place=(norm_name(a.get("place")) if norm_name(a.get("place")) not in ("null", "none") else None) or None,
                    target=who,
                    after=[after] if after in all_ids else [], origin="stage3", reason=rec["reason"],
                    proposal=True, for_goal=goal, objects=objects)
        if after and after not in all_ids:
            step.flags.append(f"after_step={after} does not exist; ignored")
        plans[robot.id].answers.append(step)
        rec.update(status="accepted", answer=step.id)
    return rec


def candidates_from(plans: dict[str, Plan]) -> list[Candidate]:
    by_id = {q.id: q for q in requests_of(plans)}
    out = []
    for p in plans.values():
        for a in p.answers:
            if a.proposal:
                continue
            q = by_id[a.answers]
            out.append(Candidate(q.id, a.id, a.robot, targeted=(q.target == a.robot), reason=a.reason))
    return out


async def run_stage3(cfg: TaskConfig, offers: dict[str, Offer], plans: dict[str, Plan], llm: BaseLLM,
                     log: EventLog) -> tuple[list[Candidate], list[dict]]:
    # every robot sees the Stage 2 plans only (answers are added after all calls return)
    snapshot = {rid: Plan(p.robot, p.goals, p.steps) for rid, p in plans.items()}
    results = await asyncio.gather(*(propose(cfg, r, offers, snapshot, llm, log) for r in cfg.robots))
    for rid, p in snapshot.items():
        plans[rid].answers = p.answers
    decisions = [rec for recs in results for rec in recs]
    return candidates_from(plans), decisions


# ----------------------------------------------------------------------------- ablation: no Stage 3 LLM
def run_stage3_by_code(cfg: TaskConfig, offers: dict[str, Offer], plans: dict[str, Plan],
                       log: EventLog) -> tuple[list[Candidate], list[dict]]:
    """use_edge_proposal=False: code makes every candidate that passes the mobility rule.
    RECEIVE: robots whose has_items has the same name (spelling-normalized) or that have a step
    on that object. ASK_HELP: every other robot."""
    decisions = []
    for q in requests_of(plans):
        for r in sorted(cfg.robots, key=lambda x: robot_number(x.id)):
            if r.id == q.robot:
                continue
            after = None
            if q.type == "RECEIVE":
                has = bool({norm_name(h) for h in offers[r.id].has_items} & q.keys)
                prod = [s for s in plans[r.id].steps if s.keys & q.keys and s.type == "LOCAL"]
                if not has and not prod:
                    continue
                after = prod[-1].id if prod else None
            ok, why = answer_allowed(cfg, r, q)
            if not ok:
                continue
            step = make_answer(plans[r.id], r, q, after, q.objects, "generated by code (ablation)", cfg)
            plans[r.id].answers.append(step)
            decisions.append({"request": q.id, "robot": r.id, "source": "code", "decision": "YES",
                              "reason": step.reason, "status": "accepted", "answer": step.id})
    log.add("stage3", "ablation_no_proposal", n_candidates=len(decisions))
    return candidates_from(plans), decisions
