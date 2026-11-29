"""Stage 2: offer-conditioned, provisional local planning.

The existing Plan/Node schema and LOCAL/RECEIVE/ASK_HELP tags are preserved.
Stage 3 answers requests; Stage 4 owns graph-level duplicate/conflict resolution.
Stage 2 does not delete work or requests on the basis of cross-robot similarity,
choose binding owners, inject product-specific requests, or prune unsupported goals.
Optional lexical guidance is advisory and does not change the output schema.
"""
from __future__ import annotations

import re
from .core import (ASK_HELP, HELP, PASS, RECEIVE, REQUEST_TYPES, STEP_TYPES,
                   EventLog, Node, Offer, Plan, TaskConfig, _j, as_list)
from .llm import BaseLLM

STAGE3_ONLY = (PASS, HELP)

DEFAULT_GUIDANCE = False

PLAN_SYSTEM = """You are robot {agent} in the {room}. Create YOUR part of a cooperative multi-robot plan.

ROLE AND SCOPE
You are a high-level task planner, not a motion controller. Plan meaningful task operations only.
Do not output routes, coordinates, trajectories, joint angles, gripper poses, motor commands,
waypoints, or invented movement times. Stage 2 runs in parallel: you see robot offers, but you do
not see the other robots' Stage 2 plans yet. Stage 3 will answer explicit requests.

1. UNDERSTAND THIS TASK BEFORE ASSIGNING WORK
- Read the task and identify the required final states, objects, operations, source/destination
  locations, and prerequisite relationships.
- Split the task into distinct work units only when they represent genuinely different operations
  or responsibilities. A single goal may require preparation, transport, and final placement; do not
  assign the whole goal independently to multiple robots.
- Adapt the plan to THIS task. Do not assume that every task is object transport, food preparation,
  cleaning, or any other fixed pattern. Do not add actions merely because they appeared in examples.
- Distinguish different instances of the same object type when the task or available facts identify
  them (for example by room, source, label, or role). Do not merge two distinct objects just because
  they share a type name.

2. PROPOSE COMPLEMENTARY RESPONSIBILITIES
- Use shared offers as evidence of abilities and available resources, not as commitments or completed work.
- Select your own feasible contribution by capability, object access, location, and unnecessary transfers.
  Prefer a complementary contribution when another robot is better situated for the same work; use
  lowest robot ID only when the relevant facts are genuinely equivalent for the same object instance.
- A can_do or can_help entry is a candidate, not an assigned LOCAL or a promise to respond.
- If advisory planning hints are provided, use them as suggestions only. They are lexical evidence,
  not proof of duplicate work, object identity, feasibility, or commitment. You may override them
  when the task or offers justify it. Do not omit a necessary operation solely because a hint exists.
- Keep distinct instances and complementary operations separate. Do not invent object ownership.
- Keep your necessary requests explicit even if another robot offers the relevant ability. A later
  stage will reconcile overlapping plans and requests using actual nodes and graph dependencies.
- If you have no feasible independent contribution, return empty goals and steps; you may still help
  in Stage 3. Do not invent work just to appear useful.

3. RESPECT ROBOT AND OBJECT CONSTRAINTS
- A FIXED robot can act only at its own spot in its own room. It cannot navigate to another spot or
  room. A mobile robot can navigate between rooms, but mobility alone does NOT prove it has a gripper.
- The capability description is a hard constraint. A stated CANNOT capability always overrides a
  broad can_do or can_help claim. Do not infer a gripper, arm, grasping, lifting, slicing, pouring, or
  furniture-moving ability unless the facts support it.
- Check object weight against the stated pickup capability when weight is known. Do not assume an
  object is light or heavy when the input does not establish it.
- Treat has_items as movable objects available in that robot's stated room. It does not mean the
  object is already held, and it does not reveal an exact counter/table/shelf unless stated elsewhere.
- An object produced by one of your earlier LOCAL steps becomes available only after that step.
  Respect this dependency. Never claim an object is already grasped, delivered, prepared, clean, open,
  or in another state unless the task, an offer, or an earlier step establishes that state.
- Do not invent an object's source, owner, state, or destination. Use a source surface only when known.

4. CHOOSE THE RIGHT ACTION GRANULARITY FOR THE TASK
A. Physical relocation or explicit placement of a movable object:
- Use separate LOCAL steps with these meanings when the task truly requires handling and relocating
  or placing a named object:
  1) "approach <object> with the gripper" = bring your gripper within grasping range of the known
     object so it can be picked up. This is an approach action only; it does NOT grasp or lift the
     object. Do not output coordinates, poses, trajectories, or low-level motion details.
  2) "pick_up <object> [from <known source>]" = grasp/lift the object. It does not include travel
     or final release.
  3) "move <object> to <destination>" = navigate while holding the already picked-up object. Include
     this only when the object must change location. A fixed robot cannot do this.
  4) "put_down <object> at/on <destination>" = release/place the object at the required destination.
- Whenever YOUR plan includes move for an object that YOU must pick up, add one approach step with
  your gripper immediately before pick_up. Use this only when your offer/capabilities explicitly
  establish that you have a gripper capable of grasping that object, and the object is not already
  held by you. Do not invent gripper capability or an unknown object location/source.
- The order is approach -> pick_up -> move (only if needed) -> put_down. If the object is already in
  the correct room/spot, omit move. Do not combine approach, grasp, travel, and release into one vague
  action.
- Do not repeat approach or pick_up if the object has just been handed to you through RECEIVE; the
  Stage 3 PASS already includes the hand-off. After RECEIVE, add move only if you must transport it
  farther, and put_down only if the task requires a final placement.
B. State-changing or service operations:
- Operations such as preparing, slicing, pouring, wiping, opening, closing, switching, or cleaning
  should normally remain one meaningful LOCAL step when that is the actual task operation.
- Do not split them into approach/reach/grasp/rotate/wait/motor-level actions. Do not force the
  pick_up/move/put_down pattern onto a task that does not require relocating or placing an object.
C. Mixed tasks:
- Plan each required operation according to its actual purpose. A task can contain both atomic
  state-changing work and a separate object transfer; decompose only the transfer part.

5. REQUEST THE RIGHT KIND OF COLLABORATION
- RECEIVE: use when a later LOCAL step that YOU will perform requires a movable object held or
  produced by a known other robot. Set item to the exact object, target to that robot, and enables
  to the first later LOCAL that uses it. Do not invent an owner.
- ASK_HELP: use when another robot must perform an operation for you. Describe the required result,
  including source/destination only when known and final placement when required. State the required
  capability in condition. Do not name a helper robot or set target.
- If you need an object but its owner is unknown, request the retrieval/delivery as ASK_HELP and
  connect enables to your first later LOCAL that needs it. Do not invent a RECEIVE target.
- Choose the collaboration form from the actual dependency: obtain an object for your own later
  work (RECEIVE), or delegate a distinct operation (ASK_HELP). A producer that cannot deliver its
  output may request the complete transfer and placement; a potential helper can answer in Stage 3.
  This applies to any object or operation, not just food or fixed producers.
- Prefer one coherent request for the same intended result within your own plan; retain distinct
  requests if they support different operations, object instances or dependencies. Do not assume
  another robot will execute a can_do or can_help merely because it offered it.
- If HELP itself completes the operation, enables is null; otherwise enables points to the first
  later LOCAL that depends on it. Stage 2 never writes PASS or HELP; Stage 3 adds responses.
- Stage 1 need_from_others (tentative evidence): {own_needs}.
  Reconsider each still-relevant need against your actual goal and prerequisites. For a "bring"
  need, distinguish obtaining an object for your later LOCAL from delegating delivery/placement.
  Never turn a genuine capability limitation into LOCAL. A need may become locally feasible after
  a valid prerequisite or hand-off; do not treat the offer text as an immutable negative capability.

6. ORDER AND AUDIT YOUR PLAN
Before returning, check all of the following:
- Your contribution and necessary dependencies are explicit. Distinguish tentative expectations
  about other robots from confirmed work; their actual plans are not available yet.
- Avoid unnecessary repetition in your own plan. Cross-robot duplication is verified later,
  after the actual Local Plans and collaboration edges are available.
- Different operations on the same object are not mistakenly removed as duplicates; only overlapping
  work with the same object instance, operation/effect, and destination is duplicate work.
- Every LOCAL step is physically executable by your robot and advances one of your goals.
- Objects are available before use; requests precede the first step that depends on them; production
  precedes handling; when you must pick up an object for a later move, approach with the gripper
  precedes pick_up, pick_up precedes move, and move precedes put_down. Do not add approach or pick_up
  after an object has already been handed to you through RECEIVE. A pick_up with no later use,
  transfer, placement, or explicit pickup goal is an incomplete orphan action and must be omitted.
- Keep each request meaningful. No unsupported source, object, capability,
  state, or destination has been invented.
- Respect the deadline by avoiding unnecessary work, but do not omit required work to make the plan
  appear shorter. Do not estimate durations; Stage 4 applies its own fixed duration model.

OUTPUT FIELDS
- reasoning: brief decision summary only (not hidden chain-of-thought); state what you own, what is
  delegated, and any important feasibility constraint.
- my_part: one sentence describing the work YOU propose in Stage 2.
- left_to_others: list work expected from other robots, with robot ID when supported. These are
  tentative planning expectations, not confirmed assignments. Do not invent a robot or commitment.
- goals: 0-3 concrete outcomes of YOUR assigned part only. Use [] when no work is assigned to you.
- steps: your steps in execution order. Every step must advance one of your goals. Use [] when none.
- serves is a zero-based index into your own goals. enables is a zero-based index into your own later
  steps and must point forward.

STEP TYPES (ONLY THESE THREE)
- LOCAL: a meaningful operation performed by you.
  Example: {{"type":"LOCAL","text":"pick_up the book from the shelf","serves":0}}
- RECEIVE: an object needed by a later LOCAL step.
  Example: {{"type":"RECEIVE","text":"receive the book from R1","item":"book","target":"R1","enables":1,"serves":0}}
- ASK_HELP: exact work another robot must perform, with no robot named.
  Example: {{"type":"ASK_HELP","text":"move the box from the kitchen to the study","condition":"mobile robot able to grasp and carry the box","enables":null,"serves":0}}

Return valid JSON only, with exactly these top-level fields:
{{"reasoning":"...","my_part":"...","left_to_others":[...],"goals":[...],"steps":[...]}}"""


PLAN_USER = """TASK: {task}
DEADLINE: {deadline} minutes

YOUR OFFER: {own_offer}

{others_block}
{guidance_block}"""
OTHERS_BLOCK = "OTHER ROBOTS' OFFERS: {offers}"
NO_OTHERS_BLOCK = "OTHER ROBOTS (offers not shared): {robots}"


def _offer_views(offers: dict[str, Offer]) -> list[dict]:
    views = []
    for robot_id, offer in offers.items():
        public = offer.public()
        if not isinstance(public, dict):
            continue
        view = dict(public)
        view["agent"] = str(robot_id)
        for key in ("can_do", "can_help", "has_items", "need_from_others"):
            view[key] = as_list(view.get(key))
        views.append(view)
    return sorted(views, key=lambda v: _robot_order(v["agent"]))


def _robot_order(robot_id):
    m = re.search(r"(\d+)$", str(robot_id))
    return (int(m.group(1)) if m else 10**9, str(robot_id))


_ALIASES = {"carry": "move", "transport": "move", "bring": "move", "deliver": "move",
            "place": "put", "putdown": "put", "pickup": "pick", "grab": "pick",
            "prepare": "make", "assemble": "make", "produce": "make", "create": "make"}
_ARTICLES = {"a", "an", "the"}
_PREPS = {"from", "to", "on", "at", "in", "into", "onto", "with", "using", "for", "by"}


def _tokens(text):
    return re.findall(r"[a-z0-9]+", str(text or "").lower().replace("_", " "))


def _action_key(text):
    """Conservative lexical grouping; retains source and destination words."""
    words = _tokens(text)
    if not words:
        return ()
    verb = _ALIASES.get(words[0], words[0])
    tail = words[1:]
    if tail and (verb, tail[0]) in {("pick", "up"), ("put", "down")}:
        tail = tail[1:]
    return (verb, *(w for w in tail if w not in _ARTICLES))


def _object_key(action):
    key = _action_key(action)
    out = []
    for word in key[1:]:
        if word in _PREPS:
            break
        out.append(word)
    return tuple(out)


def _capability_sets(text):
    # Accept the CAN/CANNOT profile format used by Stage 1; exact capability names only.
    text = str(text or "")
    match = re.search(r"\bCAN:\s*(.*?)\s*\.\s*CANNOT:\s*(.*)", text, re.I | re.S)
    if not match:
        return set(), set()
    def parse(part):
        return {re.sub(r"[^a-z0-9]", "", x.lower()) for x in part.split(",") if x.strip()}
    return parse(match.group(1)), parse(match.group(2))


_REQUIRED = {"slice": "sliceobject", "chop": "sliceobject", "cut": "sliceobject",
             "pour": "pourobject", "fill": "pourobject", "push": "pushfurniture",
             "open": "opencloseobject", "close": "opencloseobject", "clean": "cleanobject",
             "cook": "cookobject", "pass": "passreceiveobject"}


def _capability_status(action, offer):
    """Return -1 for explicit conflict, 1 for support, 0 for unknown. No inferred weights."""
    key = _action_key(action)
    if not key:
        return 0
    verb = key[0]
    yes, no = _capability_sets(offer.get("capability"))
    if verb == "move":
        if offer.get("mobile") is False:
            return -1
        # Mobility is not evidence that the robot can carry a named object.
        grasp = {"pickuplightobject", "pickupheavyobject"}
        if grasp <= no:
            return -1
        return int(offer.get("mobile") is True and bool((grasp & yes) - no))
    if verb in {"pick", "put", "approach"}:
        grasp = {"pickuplightobject", "pickupheavyobject"}
        if grasp <= no:
            return -1
        return int(bool((grasp & yes) - no))
    if tuple(key[:2]) in {("turn", "on"), ("turn", "off")}:
        required = "toggleobject"
    else:
        required = _REQUIRED.get(verb)
    if required in no:
        return -1
    return int(required in yes)


def _inventory_match(action, offer):
    obj = _object_key(action)
    return bool(obj) and any(tuple(_tokens(item)) == obj for item in offer.get("has_items", []))


def _make_guidance(views, agent):
    """Small, task-agnostic hints; no pairwise fuzzy scan, Union-Find or binding assignment.

    Identical normalized phrases are potential overlaps only. In particular two robots in
    different rooms can have distinct instances of an identically named object.
    The same team-wide evidence is shown to every robot when offers are shared.
    """
    groups = {}
    for v in views:
        for phrase in v["can_do"]:
            key = _action_key(phrase)
            if key:
                groups.setdefault(key, {}).setdefault(v["agent"], (phrase, v))
    overlaps = []
    for group in groups.values():
        if len(group) < 2:
            continue
        candidates = []
        for rid, (phrase, v) in group.items():
            status = _capability_status(phrase, v)
            candidates.append({"robot": rid, "offer": phrase, "room": v.get("room"),
                               "capability_evidence": {1: "supported", 0: "unknown", -1: "conflict"}[status],
                               "local_object_name_match": _inventory_match(phrase, v),
                               "_rank": (status, _inventory_match(phrase, v))})
        candidates.sort(key=lambda c: (-c["_rank"][0], -int(c["_rank"][1]), _robot_order(c["robot"])))
        top = candidates[0]
        # Do not recommend a unique owner if object identity is ambiguous or evidence is tied.
        rooms = {str(c["room"]) for c in candidates if c["local_object_name_match"]}
        ambiguous = len(rooms) > 1
        preferred = (top["robot"] if not ambiguous and top["_rank"][0] == 1
                     and top["_rank"] > candidates[1]["_rank"] else None)
        for c in candidates:
            c.pop("_rank")
        overlaps.append({"candidates": candidates, "preferred_owner_hint": preferred,
                         "distinct_instances_possible": ambiguous})
    collaborations = []
    for requester in views:
        for need in requester["need_from_others"]:
            key = _action_key(need)
            obj = _object_key(need)
            if not key:
                continue
            matches = []
            for other in views:
                if other["agent"] == requester["agent"]:
                    continue
                offered = []
                for field in ("can_do", "can_help"):
                    for phrase in other[field]:
                        pkey = _action_key(phrase)
                        if pkey and pkey[0] == key[0] and obj and _object_key(phrase) == obj:
                            if _capability_status(phrase, other) != -1:
                                offered.append({"field": field, "action": phrase})
                resource = _inventory_match(need, other)
                if offered or resource:
                    matches.append({"robot": other["agent"], "room": other.get("room"),
                                    "matching_offers": offered, "resource_name_match": resource})
            if matches:
                collaborations.append({"requester": requester["agent"], "need": need,
                                       "possible_partners": matches})
    return {"possible_overlaps": overlaps, "collaboration_hints": collaborations,
            "notice": "Lexical hints only. A resource name match is not proof of access or ability; no owner is committed."}


def _index(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        return int(value)
    return None


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def tidy(raw_steps, agent: str, goals: list[str], cfg: TaskConfig,
         blocked_local_actions=None, delegated_products=None, team_views=None,
         own_needs=None):
    """Structural validation only. Legacy arguments are accepted but deliberately ignored.

    No duplicate checks, orphan pickup deletion, semantic request deletion or task repair.
    Explicit capability conflicts are reported, not silently removed. Missing/invalid
    required RECEIVE fields cause a structural rejection and are recorded in tidy_notes.
    Goals are never removed here: downstream coverage checks need to see them.
    """
    me = cfg.agent(agent)
    others = {str(x).upper(): str(x) for x in cfg.ids if x != agent}
    profile = {"mobile": me.profile.mobile, "capability": me.profile.embodiment}
    notes, kept = [], []
    def note(i, what, why, text=""):
        notes.append({"step": i, "what": what, "why": why, "text": text})
    if not isinstance(raw_steps, list):
        note(-1, "invalid steps", "steps must be a list")
        raw_steps = []
    for i, s in enumerate(raw_steps):
        if not isinstance(s, dict):
            note(i, "removed malformed step", "step is not an object")
            continue
        t = _text(s.get("type")).upper()
        text = _text(s.get("text")) or _text(s.get("action"))
        if t not in STEP_TYPES or t in STAGE3_ONLY or t not in {"LOCAL", RECEIVE, ASK_HELP}:
            note(i, "removed invalid type", f"{t!r} is not a Stage 2 step", text)
            continue
        item = _text(s.get("item")) or None
        target = others.get(_text(s.get("target")).upper()) if t == RECEIVE else None
        condition = (_text(s.get("condition")) or text) if t == ASK_HELP else None
        if t == RECEIVE and (not target or not item):
            note(i, "removed malformed RECEIVE", "RECEIVE requires item and an existing other robot", text)
            continue
        if not text and t == RECEIVE:
            text = f"receive {item} from {target}"
        if not text:
            note(i, "removed empty step", "step requires nonempty text")
            continue
        serves = _index(s.get("serves"))
        if serves is None or not 0 <= serves < len(goals):
            note(i, "unlinked goal", "missing or invalid serves; step retained", text)
            serves = None
        enables = _index(s.get("enables")) if t in REQUEST_TYPES else None
        if t == ASK_HELP and s.get("target"):
            note(i, "cleared target", "ASK_HELP does not name a helper", text)
        if t == "LOCAL" and _capability_status(text, profile) == -1:
            note(i, "flagged capability conflict", "explicit profile conflict; retained for downstream repair", text)
        kept.append({"_i": i, "type": t, "text": text, "item": item, "target": target,
                     "condition": condition, "enables": enables, "serves": serves, "room": me.profile.room})
    # Only later LOCAL steps can consume a request. Resolve original indices, not compacted indices.
    local_indices = {s["_i"] for s in kept if s["type"] == "LOCAL"}
    out = []
    for s in kept:
        en = s["enables"]
        valid = en is not None and en > s["_i"] and en in local_indices
        if s["type"] == RECEIVE and not valid:
            note(s["_i"], "removed malformed RECEIVE", "enables must reference a surviving later LOCAL; dependent work may require repair", s["text"])
            continue
        if s["type"] == ASK_HELP and en is not None and not valid:
            note(s["_i"], "cleared enables", "invalid later LOCAL reference; request retained for downstream repair", s["text"])
            s["enables"] = None
        out.append(s)
    supported = {s["serves"] for s in out if s["serves"] is not None}
    for i, goal in enumerate(goals):
        if i not in supported:
            note(-1, "unserved goal", f"goal {i} has no linked step; retained for downstream coverage check", goal)
    return out, notes


async def make_local_plan(cfg: TaskConfig, agent: str, offers: dict[str, Offer], llm: BaseLLM,
                          log: EventLog, *, share_offers: bool = True,
                          use_guidance: bool = DEFAULT_GUIDANCE) -> tuple[Plan, dict]:
    me = cfg.agent(agent)
    own = offers[agent]
    guidance = None
    if share_offers:
        views = _offer_views(offers)
        others = OTHERS_BLOCK.format(offers=_j([v for v in views if v["agent"] != agent]))
        if use_guidance:
            guidance = _make_guidance(views, agent)
    else:
        others = NO_OTHERS_BLOCK.format(robots=_j({a.id: {"room": a.profile.room, "mobile": a.profile.mobile}
                                                     for a in cfg.agents if a.id != agent}))
    guidance_block = ("ADVISORY PLANNING HINTS (not commitments): " + _j(guidance)) if guidance is not None else ""
    own_needs = as_list(own.need_from_others)
    system = PLAN_SYSTEM.format(agent=agent, room=me.profile.room,
                                own_needs=", ".join(str(x) for x in own_needs) or "(none)")
    user = PLAN_USER.format(task=cfg.task, deadline=cfg.deadline_min, own_offer=_j(own.public()),
                            others_block=others, guidance_block=guidance_block)
    d = await llm.complete(system, user, key=f"plan:{agent}")
    if not isinstance(d, dict):
        d = {}
    goals = as_list(d.get("goals"))
    raw_steps = d.get("steps")
    kept, notes = tidy(raw_steps, agent, goals, cfg)
    plan = Plan(agent=agent, goals=goals, nodes={}, order=[])
    raw_to_id = {}
    for s in kept:
        nid = plan.new_id()
        raw_to_id[s["_i"]] = nid
        plan.insert(Node(id=nid, agent=agent, type=s["type"], text=s["text"], room=s["room"],
                         item=s["item"], target=s["target"], condition=s["condition"], serves=s["serves"]))
    for s in kept:
        if s["enables"] is not None:
            plan.nodes[raw_to_id[s["_i"]]].enables = raw_to_id[s["enables"]]
    for n in notes:
        log.log("plan", agent, n["what"], step=n["step"], why=n["why"])
    log.log("plan", agent, "broadcast", goals=len(goals), steps=len(plan.order),
            requests=sum(x.type in REQUEST_TYPES for x in plan.steps()))
    return plan, {"reasoning": d.get("reasoning", ""), "my_part": d.get("my_part", ""),
                  "left_to_others": as_list(d.get("left_to_others")), "tidy_notes": notes,
                  "n_raw_steps": len(raw_steps) if isinstance(raw_steps, list) else 0,
                  "planning_guidance": guidance, "guidance_used": guidance is not None}
