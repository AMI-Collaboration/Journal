"""Stage 3 - Edge Proposal (continuation of stage2_local_plan_2's Local Plan, no suffix / _1 lineage).

Every Local Plan is broadcast. Each robot, in parallel, reads the other robots' requests and
answers the ones it can serve by adding ONE step of its own per answer:
    RECEIVE  (object o from me)  <-  my new PASS   ("I give you o")
    ASK_HELP (exact work)        <-  my new HELP   ("I come to your room and do it")
Each answer becomes a candidate edge  new step -> request.  Several robots may answer the same
request; choosing between them is Stage 4's job. Steps added here are marked "added in Stage 3" and
are removed again in Stage 4 if their edge is not chosen.

Code checks only the shape of each answer (the request exists, belongs to another robot, the step
type fits) and records it. Rejected answers and requests nobody answered are recorded.

stage2_local_plan_2 does no rule-based duplicate suppression, no orphan-pickup removal, no forced
need_from_others -> RECEIVE/ASK_HELP conversion, and no code-injected cross-room producer request --
it only offers advisory hints and leaves everything to the LLM and to Stage 3/4. The candidate
pre-filtering and Stage 4 checks in this lineage (see stage4_alignment_2) are therefore load-bearing,
not a backstop: nothing upstream has already ruled anything out.
"""
from __future__ import annotations

import asyncio
import re

from .core import (MAIN_ROOM_MEANING, ASK_HELP, BY_CENTER, BY_PROVIDER, EDGE_KIND, FROM_STAGE3, HELP, LOCAL, MUTUAL, PASS,
                   PROVIDER_FOR, PROVIDER_ONLY, RECEIVE, REQUEST_TYPES, Edge, EventLog, Node, Offer, Plan,
                   TaskConfig, _j)
from .llm import BaseLLM
from .stage1_offer import ALL_VERBS, robot_verbs

FROM_CENTER = "center"

# ================================================================================================
# PROMPTS
# ================================================================================================
PROPOSE_SYSTEM = """You are robot {agent} ({mobility}, in the {room}).
All robots have shared their plans. Now you ANSWER the other robots' requests that you can serve.
You do not decide who finally does it: several robots may answer the same request, and another
stage chooses later. You only offer.

How to answer:
- a RECEIVE (the robot wants an object):  add a PASS step: you give that object to that robot.
  Picking it up and carrying it is included; whichever of you can move does the moving.
- an ASK_HELP (the robot needs exact work done): add a HELP step: you go to its room and do that work.
- the step text names the object and, when an object ends somewhere, the exact place: a piece of
  furniture, surface or container from the receiving room's has_items / see_items (ROBOTS below),
  for example "put the <object> on the <place> in the <room>". A room alone is not a place.

Answer a request ONLY if ALL of these are true:
1. YOUR BODY CAN DO IT: it fits your capability. A FIXED robot cannot HELP (it cannot go to another
   room), and two FIXED robots cannot give objects to each other.
2. THE OBJECT EXISTS AND YOU CAN GET IT: if your new step gives, carries or uses an object, write the
   object in "item" and where it comes from in "source":
   - the id of a robot whose room has the object (ROBOTS below: has_items = within that robot's reach,
     see_items = elsewhere in its room), or
   - the id of a step that makes or obtains it (e.g. the step "make a sandwich"; if it is YOUR step,
     also set "after" to it).
   {source_rule}
   If no robot has the object and no step makes it, do not answer. A step that uses no object (for
   example switching a lamp on) has item and source null.
3. THE TASK NEEDS IT: it really serves the task, not only because someone asked.
4. IT IS NOT ALREADY DONE: no other step (yours or another robot's) already does this work.
If any of these is false or unclear, do not answer. An unanswered request is fine: it is reported.
If you are MOBILE and your own room has little or no task work (few or none of your own steps),
joining the collaboration is your main job: answer every request that passes 1-4, the ones that
matter most for the TASK first, even if another robot may answer it too (a later stage chooses).

Write one entry per request you answer. "after" is the id of YOUR step that must be finished before
you can do the new step (e.g. the step that makes or gets the object you give or carry); null if
nothing has to happen first.
You will do the new step as soon as it is possible, in between your own steps.

Return JSON:
{{"answers":[{{"request":"<request step id>","step":{{"type":"PASS"|"HELP","text":"<one short sentence>","item":"<object or null>"}},
             "source":"<robot id or step id, or null>","after":"<your step id or null>",
             "reason":"<why you can do it, one sentence>"}}]}}
Return {{"answers":[]}} if you cannot serve any request."""

PROPOSE_USER = """TASK: {task}
{main_room}

ROBOTS: {robots}

YOUR STEPS:
{own_steps}

REQUESTS OF OTHER ROBOTS:
{requests}

OTHER ROBOTS' STEPS (for context):
{other_steps}"""


MAIN_ROOM_PROPOSE = """MAIN ROOM: {main_room}. Robots in the main room: {there}.
{meaning}
Context only: judge a request by what the task needs, wherever the work happens."""


def main_room_propose(cfg: TaskConfig) -> str:
    if not cfg.main_room:
        return ""
    return MAIN_ROOM_PROPOSE.format(main_room=cfg.main_room, meaning=MAIN_ROOM_MEANING.format(main_room=cfg.main_room),
                                    there=", ".join(cfg.robots_in_main_room()) or "none")


SOURCE_RULE_MOBILE = ("You are MOBILE: the source may be any robot's has_items or see_items, in any room; you "
                      "fetch the object from there first.")
SOURCE_RULE_FIXED = ("You are FIXED: the source must be YOUR has_items (within your reach) or one of YOUR "
                     "steps; you cannot use your see_items or fetch anything from another place.")


def steps_view(plan: Plan) -> list[dict]:
    return [n.brief() for n in plan.steps()]


def robots_view(cfg: TaskConfig, offers: dict[str, Offer]) -> dict:
    return {a.id: {"room": a.profile.room, "mobile": a.profile.mobile, "capability": a.profile.embodiment,
                   "has_items": offers[a.id].has_items if a.id in offers else [],
                   "see_items": offers[a.id].see_items if a.id in offers else [],
                   "room_state": offers[a.id].room_state if a.id in offers else []} for a in cfg.agents}


# ================================================================================================
# CODE
# ================================================================================================
_NOT_OBJECTS = {"carry", "bring", "place", "put", "take", "give", "get", "move", "make", "pack", "prepare",
                "from", "into", "onto", "with", "the", "and", "for", "living", "room", "kitchen", "bedroom",
                "bathroom", "table", "coffee table", "counter", "shelf", "help", "quick", "some", "them", "it"}
_NOT_OBJECTS |= {w for v in ALL_VERBS for w in v.split("_")}     # action verbs are not objects


def object_words(text: str | None) -> set[str]:
    """Rough object words of a sentence (for the default "after")."""
    t = (text or "").lower().replace("coffee table", " ").replace("coffee machine", " ")
    return {w.strip(".,;:!?") for w in t.split() if len(w.strip(".,;:!?")) >= 3} - _NOT_OBJECTS


# ------------------------------------------------------------------------------------------------
# Candidate pre-filtering (before any Stage 3 LLM call): reject only an explicit, structural
# conflict (body cannot move there / explicit capability gap); an unclear case stays a candidate
# and is left for the LLM (Stage 3) or the Graph LLM (Stage 4) to judge.
# ------------------------------------------------------------------------------------------------
_ALL_VERBS = ALL_VERBS


def leading_verb(text: str) -> str:
    """The step's leading action verb, from the same "<verb> <object>" vocabulary Stage 1/2 write.
    Plain tokenization only: no task-, object- or room-specific word list."""
    words = re.findall(r"[a-z]+", (text or "").lower())
    if not words:
        return ""
    two = f"{words[0]}_{words[1]}" if len(words) > 1 else ""
    return two if two in _ALL_VERBS else words[0]


def _object_available(agent: str, item: str | None, plans: dict[str, Plan], offers: dict[str, Offer],
                      fetcher_mobile: bool = False) -> bool:
    """Is `item` in `agent`'s room (for a MOBILE fetcher: has_items + see_items; for a FIXED robot
    checking itself: its has_items, the objects within its reach), or made / obtained through one of
    `agent`'s own LOCAL steps?"""
    words = object_words(item)
    if not words:
        return True                              # no named object to check: do not guess a conflict
    o = offers.get(agent)
    if o and words & object_words(" ".join(o.room_items() if fetcher_mobile else o.has_items)):
        return True
    return any(words & object_words(f"{n.text} {n.item or ''}")
              for n in plans[agent].steps() if n.origin == "plan" and n.type == LOCAL)


def feasible_providers(cfg: TaskConfig, plans: dict[str, Plan], offers: dict[str, Offer], req: Node) -> list[str]:
    """Other robots a request could plausibly be answered by. Used both to narrow who is even
    asked in Stage 3, and (ablation) as the "no edge proposal" candidate filter in `center_candidates`."""
    others = [a for a in cfg.ids if a != req.agent]
    if req.type == RECEIVE:
        able = [b for b in others if cfg.mover(b, req.agent) is not None]
        have = [b for b in able if _object_available(b, req.item, plans, offers,
                                                     fetcher_mobile=cfg.agent(b).profile.mobile)]
        return have or able                       # has_items/production is incomplete evidence
    if req.type == ASK_HELP:
        verb = leading_verb(req.text)
        return [b for b in others if cfg.can_help(b)
               and (not verb or verb not in _ALL_VERBS or verb in robot_verbs(offers[b].capability, offers[b].mobile))]
    return others


def _none(x) -> str | None:
    s = str(x or "").strip()
    return None if s.lower() in ("", "null", "none") else s


def check_source(cfg: TaskConfig, plans: dict[str, Plan], offers: dict[str, Offer], agent: str,
                 item: str | None, source) -> tuple[str, str]:
    """Can `agent` get the object its answer gives / carries / uses? Returns (error, note).
    error: a source that is explicitly WRONG -> the answer is rejected.
    note : no source given and none found by the word check -> kept, marked "source unverified" for
           the Graph LLM to weigh (a word check alone is too weak to reject: "drink" vs "pour water").
    source = a robot id (its has_items must list the object) or a step id (a plan step that makes or
    obtains it). A FIXED robot may only use itself or its own steps; a MOBILE robot fetches from any
    room. No source given: fall back to the has_items / own-step word check, so a missing field alone
    does not reject an answer that the offers support."""
    if not item:
        return "", ""                                      # the step uses no object
    mobile = cfg.agent(agent).profile.mobile
    src = _none(source)
    if src is None:
        holders = cfg.ids if mobile else [agent]
        if any(_object_available(b, item, plans, offers, fetcher_mobile=mobile) for b in holders):
            return "", ""
        return "", (f"source unverified: no source given and no robot "
                    f"{'of the team' if mobile else '(itself, FIXED)'} lists '{item}'")
    ids = {x.upper(): x for x in cfg.ids}
    if src.upper() in ids:
        b = ids[src.upper()]
        if not mobile and b != agent:
            return f"{agent} is FIXED: it cannot fetch '{item}' from {b}", ""
        words = object_words(item)
        listed = (offers[b].room_items() if mobile else offers[b].has_items) if b in offers else []
        if words and not words & object_words(" ".join(listed)):
            return f"source {b}: its {'has_items / see_items' if mobile else 'has_items'} does not list '{item}'", ""
        return "", ""
    step = next((p.nodes[src] for p in plans.values() if src in p.nodes), None)
    if step is not None and step.origin == "plan" and step.type in (LOCAL, RECEIVE):
        if not mobile and step.agent != agent:
            return f"{agent} is FIXED: it cannot fetch '{item}' made by {step.agent}'s step {src}", ""
        return "", ""
    return f"source '{src}' is neither a robot id nor a plan step that makes or obtains '{item}'", ""


def add_provider_step(plan: Plan, req: Node, spec: dict, cfg: TaskConfig, origin: str,
                      after: str | None = None, source: str | None = None) -> tuple[Node | None, str]:
    """Add the PASS / HELP step that answers `req` to `plan`. Returns (node, error)."""
    spec = spec if isinstance(spec, dict) else {}
    want = PROVIDER_FOR[req.type]
    t = str(spec.get("type") or want).upper().strip()
    fixed = ""
    if t != want and t in (PASS, HELP):
        # PASS for an ASK_HELP (or HELP for a RECEIVE) means the same thing here: bring the object.
        fixed, t = f"type {t} read as {want}", want
    elif t != want:
        return None, f"a {req.type} is answered with {want}, got '{t}'"
    item = (_none(spec.get("item")) or req.item) if t == PASS else _none(spec.get("item"))
    text = str(spec.get("text") or "").strip() or (
        f"give the {item} to {req.agent}" if t == PASS else req.text)
    n = Node(id=plan.new_id(), agent=plan.agent, type=t, text=text, origin=origin, item=item, target=req.agent,
             room=cfg.room_of(req.agent) if t == HELP else cfg.room_of(plan.agent))
    # "after": my own step that must be finished first (the step that makes / gets the object).
    n.source = _none(source)
    own = [i for i in plan.order if plan.nodes[i].origin == "plan" and plan.nodes[i].type in ("LOCAL", RECEIVE)]
    if after not in own and n.source in own:
        after = n.source                 # the object comes from my own step: wait for it
    if after in own:
        n.after = after
    else:
        # not given: wait for my last own LOCAL / RECEIVE step that mentions the object, so nothing is
        # given or carried before it exists. None found = I already have it / nothing to wait for.
        words = object_words(item if t == PASS else req.text)
        hits = [i for i in own if words & object_words(f"{plan.nodes[i].text} {plan.nodes[i].item or ''}")]
        n.after = hits[-1] if hits else None
    n.note = fixed
    plan.insert(n)                       # order is only a priority; timing comes from dependencies
    return n, ""


def kappa_of(provider: str, req: Node) -> str:
    """mutual: the request named this exact provider (RECEIVE's target). provider-only: it
    volunteered on its own (ASK_HELP never names anyone, or a RECEIVE answered by someone else)."""
    return MUTUAL if req.type == RECEIVE and req.target == provider else PROVIDER_ONLY


async def edge_proposal(cfg: TaskConfig, plans: dict[str, Plan], offers: dict[str, Offer], llm: BaseLLM,
                        log: EventLog) -> tuple[dict[tuple[str, str], Edge], dict]:
    """Returns (candidate edges keyed by (provider step, request), record)."""
    robots = _j(robots_view(cfg, offers))
    req_of = {n.id: n for p in plans.values() for n in p.steps() if n.type in REQUEST_TYPES}
    considered = {rid: feasible_providers(cfg, plans, offers, n) for rid, n in req_of.items()}

    async def ask(agent: str) -> dict:
        a = cfg.agent(agent)
        others = {b: p for b, p in plans.items() if b != agent}
        reqs = [n.brief() for rid, n in req_of.items() if n.agent != agent and agent in considered[rid]]
        if not reqs:
            return {"answers": []}
        system = PROPOSE_SYSTEM.format(agent=agent, room=a.profile.room,
                                       source_rule=SOURCE_RULE_MOBILE if a.profile.mobile else SOURCE_RULE_FIXED,
                                       mobility="mobile" if a.profile.mobile else "FIXED")
        user = PROPOSE_USER.format(task=cfg.task, main_room=main_room_propose(cfg), robots=robots, own_steps=_j(steps_view(plans[agent])),
                                   requests=_j(reqs), other_steps=_j({b: steps_view(p) for b, p in others.items()}))
        return await llm.complete(system, user, key=f"propose:{agent}")

    answers = dict(zip(cfg.ids, await asyncio.gather(*[ask(a) for a in cfg.ids])))

    cand: dict[tuple[str, str], Edge] = {}
    rejected: list[dict] = []
    added: list[dict] = []
    for agent in cfg.ids:                                  # deterministic merge, robot order
        raw = answers[agent].get("answers") if isinstance(answers[agent], dict) else None
        seen: set[str] = set()
        for x in raw if isinstance(raw, list) else []:
            x = x if isinstance(x, dict) else {}
            rid, reason = str(x.get("request") or "").strip(), str(x.get("reason") or "").strip()

            def reject(why: str):
                rejected.append({"by": agent, "request": rid, "why": why, "answer": x})
                log.log("propose", agent, "rejected", request=rid, why=why)

            if rid not in req_of:
                reject(f"{rid} is not a request (RECEIVE / ASK_HELP)")
                continue
            req = req_of[rid]
            if req.agent == agent:
                reject("a robot cannot answer its own request")
                continue
            if rid in seen:
                reject("answered the same request twice")
                continue
            spec = x.get("step") if isinstance(x.get("step"), dict) else {}
            item = _none(spec.get("item")) or (req.item if req.type == RECEIVE else None)
            why, note = check_source(cfg, plans, offers, agent, item, x.get("source"))
            if why:
                reject(why)
                continue
            node, err = add_provider_step(plans[agent], req, spec, cfg, FROM_STAGE3, x.get("after"),
                                          x.get("source"))
            if node is None:
                reject(err)
                continue
            node.note = "; ".join(x for x in (node.note, note) if x)
            seen.add(rid)
            kappa = kappa_of(agent, req)
            cand[(node.id, rid)] = Edge(node.id, rid, EDGE_KIND[node.type], proposed_by=BY_PROVIDER,
                                        kappa=kappa, reasons=[f"{agent}: {reason}"] if reason else [])
            added.append({"by": agent, "step": node.id, "type": node.type, "text": node.text, "for": rid,
                          "kappa": kappa, "item": node.item, "source": node.source})
            log.log("propose", agent, "answer", step=node.id, type=node.type, request=rid)

    no_answer = [{"request": n.id, "robot": n.agent, "type": n.type, "text": n.text}
                 for n in req_of.values() if not any(k[1] == n.id for k in cand)]
    for x in no_answer:
        log.log("propose", x["robot"], "no_answer", request=x["request"])
    drafted = draft_for_unanswered(cfg, plans, offers, req_of, [x["request"] for x in no_answer],
                                   rejected, cand, log)
    record = {"answers": answers, "rejected": rejected, "added_steps": added, "no_proposal": no_answer,
              "code_drafts": drafted, "candidates_considered": considered}
    return cand, record


_CARRY_VERBS = {"bring", "move", "carry", "deliver", "give", "take", "pick_up", "put_down", "put", "place",
                "hand", "pass", "fetch", "receive"}


def _request_objects_known(req: Node, plans: dict[str, Plan], offers: dict[str, Offer]) -> bool:
    """Does any robot list, or make, an object the request is about? Evidence: every inventory
    (has_items / see_items) and the text of LOCAL steps that work on something (not steps that only
    carry it, which would just echo the same wish). A request naming no object word passes."""
    words = object_words(req.item or req.text)
    if not words:
        return True
    known: set[str] = set()
    for o in offers.values():
        for x in o.room_items():
            known |= object_words(x)
    for p in plans.values():
        for s in p.steps():
            if s.type == LOCAL and s.origin == "plan" and leading_verb(s.text) not in _CARRY_VERBS:
                known |= object_words(f"{s.text} {s.item or ''}")
    return bool(words & known)


def draft_for_unanswered(cfg: TaskConfig, plans: dict[str, Plan], offers: dict[str, Offer],
                         req_of: dict[str, Node], unanswered: list[str], rejected: list[dict],
                         cand: dict[tuple[str, str], Edge], log: EventLog) -> list[dict]:
    """A request no robot answered would be removed in Stage 4 together with the step it enables.
    Before that, code drafts an answer from every robot whose body can serve it (the same filter as
    the "no edge proposal" ablation), marked "code draft" for the Graph LLM, which still decides.
    Not drafted: a request whose Stage 3 answers were rejected over the object's source (the object
    was shown not to be where it was claimed), and a FIXED giver without the object in reach."""
    drafted = []
    for rid in unanswered:
        req = req_of[rid]
        if any(r["request"] == rid and "source" in r["why"] for r in rejected):
            continue
        if not _request_objects_known(req, plans, offers):
            log.log("propose", "code", "no_draft", request=rid, why="no robot lists or makes its object")
            continue
        for b in feasible_providers(cfg, plans, offers, req):
            mob = cfg.agent(b).profile.mobile
            item = req.item if req.type == RECEIVE else None
            note = ""
            if item:
                holders = cfg.ids if mob else [b]
                if not any(_object_available(h, item, plans, offers, fetcher_mobile=mob) for h in holders):
                    if not mob:
                        continue
                    note = f"source unverified: no robot lists '{item}'"
            node, _ = add_provider_step(plans[b], req, {}, cfg, FROM_CENTER)
            if node is None:
                continue
            node.note = "; ".join(x for x in ("code draft: no robot answered this request", note) if x)
            cand[(node.id, rid)] = Edge(node.id, rid, EDGE_KIND[node.type], proposed_by=BY_CENTER,
                                        kappa=kappa_of(b, req), reasons=["code draft (no robot answered)"])
            drafted.append({"by": b, "step": node.id, "type": node.type, "text": node.text, "for": rid,
                            "note": node.note})
            log.log("propose", "code", "draft", step=node.id, request=rid)
    return drafted


def center_candidates(cfg: TaskConfig, plans: dict[str, Plan],
                      offers: dict[str, Offer]) -> tuple[dict[tuple[str, str], Edge], dict]:
    """Ablation "no edge proposal": robots do not answer each other. Code makes a draft answer for
    every (request, other robot) pair that passes the same feasibility filter as `edge_proposal`,
    and the Graph LLM chooses centrally. Unchosen drafts are removed in Stage 4 like unchosen
    Stage-3 steps."""
    cand: dict[tuple[str, str], Edge] = {}
    reqs = [n for p in plans.values() for n in p.steps() if n.type in REQUEST_TYPES]
    for req in reqs:
        for b in feasible_providers(cfg, plans, offers, req):
            node, _ = add_provider_step(plans[b], req, {}, cfg, FROM_CENTER)
            cand[(node.id, req.id)] = Edge(node.id, req.id, EDGE_KIND[node.type], proposed_by=BY_CENTER,
                                           kappa=kappa_of(b, req))
    return cand, {"mode": "center", "n_drafts": len(cand)}
