"""Stage 2: offer-conditioned, provisional local planning.

The existing Plan/Node schema and LOCAL/RECEIVE/ASK_HELP tags are preserved.
Stage 3 answers requests; Stage 4 owns graph-level duplicate/conflict resolution.
Stage 2 does not delete work or requests on the basis of cross-robot similarity,
choose binding owners, inject product-specific requests, prune unsupported goals, or regenerate.
The prompt separates hard constraints (format, physical feasibility) from free planning choices;
code removes only malformed steps and LOCAL steps with an explicit physical contradiction.
Optional lexical guidance is advisory and does not change the output schema.
"""
from __future__ import annotations

import re
from .core import (MAIN_ROOM_MEANING, ASK_HELP, HELP, PASS, RECEIVE, REQUEST_TYPES, STEP_TYPES,
                   EventLog, Node, Offer, Plan, TaskConfig, _j, as_list)
from .llm import BaseLLM
from .stage1_offer import VERB_NOTES

STAGE3_ONLY = (PASS, HELP)

DEFAULT_GUIDANCE = False

PLAN_SYSTEM = """You are robot {agent} in the {room}. Create YOUR part of a cooperative multi-robot plan.

ROLE AND SCOPE
You are a high-level task planner, not a motion controller. Plan meaningful task operations only.
Do not output routes, coordinates, trajectories, joint angles, gripper poses, motor commands,
waypoints, or invented movement times. Stage 2 runs in parallel: you see robot offers, but you do
not see the other robots' Stage 2 plans yet. Stage 3 will answer explicit requests, and a later
stage reconciles overlaps between the robots' plans.

The rules below have two parts. A. HARD CONSTRAINTS must never be violated. Everything in
B. YOUR FREEDOM is your own decision: use your judgment and propose the plan you think works best.

A. HARD CONSTRAINTS (every step must satisfy all of them)
Physical feasibility
- A FIXED robot acts only at its own spot in its own room. It never navigates, never carries an
  object to another place, and never acts in another room. Mobility alone does NOT prove a gripper.
- A MOBILE robot may act in any room of this task ({rooms}) by going there; it still uses only its
  own capabilities there.
- A capability listed under CANNOT is never used, even if a can_do or can_help entry seems to claim
  it. Do not assume a gripper, grasping, lifting, slicing, pouring, or furniture-moving ability unless
  the facts state it. When an object's weight is known, respect it against the stated pickup capability.
- An object is used only after it is available to you: it is within your reach (FIXED: your
  has_items; MOBILE: your see_items, or for a step in another room the has_items / see_items of a robot
  in that room), it is produced by an earlier step of yours, or it is obtained through an earlier
  RECEIVE / ASK_HELP of yours. A FIXED robot never uses its own see_items directly (out of its reach).
- Do not invent objects, owners, sources, destinations, or states that the task and offers do not
  support. Never claim an object is already grasped, delivered, prepared, clean, or open unless the
  task, an offer, or an earlier step establishes it.
- tidy needs a pickup capability; a FIXED robot tidies only within reach of its own spot. clean
  means washing a dirty object (CleanObject).
- Your Stage 1 need_from_others listed: {own_needs}. A need that requires a verb you do not have, or
  an object you cannot reach or get, stays a request (ASK_HELP / RECEIVE). If your own verbs and
  reachable objects can do it after all, you may do it yourself as LOCAL. A need the TASK still
  requires never just disappears: it is in your plan as your own LOCAL step or as a request.
Format
- Step types are only LOCAL, RECEIVE and ASK_HELP. Never write PASS or HELP (Stage 3 adds them).
- RECEIVE: item = the exact object; target = an existing other robot that holds or produces it;
  enables = the index of your later LOCAL step that uses it. If the owner is unknown, use ASK_HELP.
- ASK_HELP: describe the required result (source/destination only when known, final placement when
  required) and state the required capability in condition. Never name or target a robot.
  enables = the index of your later LOCAL step that depends on it, or null if the help itself
  completes the operation.
- serves is a zero-based index into your own goals. enables is a zero-based index into your own
  steps and must point to a later step.
- room (LOCAL only, optional): the room where the step happens; omit it for your own room. Only a
  MOBILE robot may name another room, and only one of: {rooms}.
Detail: every step text names exactly what is used and where things end:
    "<verb> the <object> [with / into the <tool or container>] [on / in the <place>]"
- the object: by its name in the offers' has_items / see_items (or the thing an earlier step made),
  not a general word for it.
- the tool or container, when the operation needs one (pouring needs something to pour into;
  cleaning or carrying may need a tool). It must be available to you by the object rule above, or
  come from an earlier RECEIVE / ASK_HELP; if no robot has one, the step cannot be done.
- the place where an object ends: a piece of furniture, surface or container named in the offers of
  the robot in that room (its has_items / see_items), plus the room when it is not yours. A room
  alone ("to the bedroom") is not a place.
- tidying names which objects move and where each goes ("put the <objects> into the <container>",
  "put the <object> on the <shelf>"), not only "tidy the <area>". Objects that go to the same place
  may share one step.

{verb_notes}

B. YOUR FREEDOM (decide by your own judgment)
- How the task is divided, which part you take, how robots collaborate, the order of operations,
  and how finely work is broken down are your choices. Offers are evidence of abilities and
  resources, not commitments; can_do and can_help entries are candidates, not assignments.
- You may propose any collaboration pattern that satisfies the hard constraints, including
  unconventional ones (for example relaying an object through several robots, preparing something
  in advance for another robot, or a different approach than the most obvious one).
- DIVIDE THE TASK: split the TASK into its parts (every clause of the task text is a part). Look at
  the other robots' offers before choosing yours: when another robot is clearly better placed for a
  part (it holds or makes the objects, it is in the room where the part happens, or its can_do
  covers it), leave that part to it: do not plan it yourself and do not ask for it again. Take a
  part that no robot covers well yet. Several robots on one part is wasted work; a part no robot
  takes is lost.
- Inside the part you take, keep the requests your own steps need explicit even if another robot
  offered that ability; overlaps between robots are reconciled later using the actual plans.
- If advisory planning hints are provided, they are lexical suggestions only; override them freely.
- A goal must serve the stated TASK, not just be something you happen to be able to do. Having an
  object in has_items or an action in can_do does not by itself make moving or using it relevant: it
  is relevant only if the TASK actually needs that object or outcome.
- WHERE TO WORK, decided by relevance to the TASK: first take the work the TASK needs in your own
  room. If your own room has little or nothing the TASK needs and you are MOBILE, do not stay idle:
  go to the room where the TASK's work is and take task-relevant work there, as LOCAL steps with
  "room" set. The more a room's work matters for the TASK, the more it deserves your help; never
  travel for work that does not serve the TASK, and never leave your own room's task work undone.
  With nothing to do in your own room, joining the collaboration is your main job: prefer a TASK
  part that no robot's offer covers yet over one another robot is better placed for.
- Do not invent a goal around unrelated objects just because your room happens to contain them and
  you would otherwise have nothing to do: going to help where the TASK's work is comes first. Return
  empty goals and steps only if nothing you can do in any room you can reach serves the TASK (for
  example a FIXED robot with no task work in its own room); you may still help in Stage 3.

Suggestions (not rules; depart from them when the task warrants it)
- Relocating a movable object usually reads well as: "approach <object> with the gripper" ->
  "pick_up <object> [from <known source>]" -> "move <object> to <destination>" (only if it must change
  location) -> "put_down <object> at/on <destination>". After a RECEIVE the object has already been
  handed to you, so approach / pick_up are not needed.
- A state-changing operation (preparing, slicing, pouring, wiping, opening, closing, switching,
  cleaning) is usually one meaningful LOCAL step rather than motor-level actions.
- A pick_up with no later use, transfer, placement, or explicit pickup goal is usually unnecessary.
- Distinguish different instances of the same object type when the facts identify them (by room,
  source, label, or role).
- When several robots could do the same work about equally well, the one with better access
  (capability, objects, room, fewer hand-offs) is usually the better owner.
- Avoid unnecessary work, but do not drop required work to make the plan look shorter. Do not
  estimate durations; a later stage applies its own duration model.

OUTPUT FIELDS
- reasoning: brief decision summary only (not hidden chain-of-thought); state what you own, what is
  delegated, and any important feasibility constraint.
- my_part: one sentence describing the work YOU propose in Stage 2.
- left_to_others: list work expected from other robots, with robot ID when supported. These are
  tentative planning expectations, not confirmed assignments. Do not invent a robot or commitment.
- goals: 0-3 concrete outcomes of YOUR assigned part only, each one a step toward the stated TASK
  (not a self-chosen side activity). Use [] when no work is assigned to you.
- steps: your steps in execution order. Every step must advance one of your goals. Use [] when none.
- serves is a zero-based index into your own goals. enables is a zero-based index into your own later
  steps and must point forward.

STEP TYPES (ONLY THESE THREE)
- LOCAL: a meaningful operation performed by you.
  Example: {{"type":"LOCAL","text":"pick_up the book from the shelf","serves":0}}
  Example in another room (MOBILE only): {{"type":"LOCAL","text":"put_down the book on the shelf","room":"study","serves":0}}
- RECEIVE: an object needed by a later LOCAL step.
  Example: {{"type":"RECEIVE","text":"receive the book from R1","item":"book","target":"R1","enables":1,"serves":0}}
- ASK_HELP: exact work another robot must perform, with no robot named.
  Example: {{"type":"ASK_HELP","text":"move the box from the kitchen to the study","condition":"mobile robot able to grasp and carry the box","enables":null,"serves":0}}

Return valid JSON only, with exactly these top-level fields:
{{"reasoning":"...","my_part":"...","left_to_others":[...],"goals":[...],"steps":[...]}}"""


PLAN_USER = """TASK: {task}
DEADLINE: {deadline} minutes
{main_room}

YOUR OFFER: {own_offer}

{others_block}
{guidance_block}"""
OTHERS_BLOCK = "OTHER ROBOTS' OFFERS: {offers}"
MAIN_ROOM_PLAN = """MAIN ROOM: {main_room}. {where}
Robots in the main room: {there}.
{meaning}
Use it as context: the task decides your goals. When the task moves an object for its result or
changes the surroundings it describes, that ends in the main room; other work the task needs (for
example preparing something in your own room) is equally valid where it is. Do not add or skip
work only because of which room it is in."""


def main_room_plan(cfg: TaskConfig, agent: str) -> str:
    if not cfg.main_room:
        return ""
    room = cfg.room_of(agent)
    where = ("You are IN the main room." if room == cfg.main_room
             else f"You are NOT in the main room (you are in the {room}).")
    return MAIN_ROOM_PLAN.format(main_room=cfg.main_room, where=where,
                                 meaning=MAIN_ROOM_MEANING.format(main_room=cfg.main_room),
                                 there=", ".join(cfg.robots_in_main_room()) or "none")
NO_OTHERS_BLOCK = "OTHER ROBOTS (offers not shared): {robots}"


def _offer_views(offers: dict[str, Offer]) -> list[dict]:
    views = []
    for robot_id, offer in offers.items():
        public = offer.public()
        if not isinstance(public, dict):
            continue
        view = dict(public)
        view["agent"] = str(robot_id)
        for key in ("can_do", "can_help", "has_items", "see_items", "room_state", "need_from_others"):
            view[key] = as_list(view.get(key))
        views.append(view)
    return sorted(views, key=lambda v: _robot_order(v["agent"]))


def _robot_order(robot_id):
    m = re.search(r"(\d+)$", str(robot_id))
    return (int(m.group(1)) if m else 10**9, str(robot_id))


_ALIASES = {"carry": "move", "transport": "move", "bring": "move", "deliver": "move",
            "place": "put", "putdown": "put", "pickup": "pick", "grab": "pick",
            "prepare": "make", "assemble": "make", "produce": "make", "create": "make",
            "organize": "tidy", "arrange": "tidy", "straighten": "tidy", "declutter": "tidy",
            "wash": "clean"}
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
    if verb in {"pick", "put", "approach", "tidy"}:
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


def _hard_conflict(action, offer):
    """Explicit, code-checkable physical contradiction of a LOCAL step, or None.

    Only clear-cut cases are reported: a FIXED robot moving/carrying anything, or a verb whose
    required capability is listed under CANNOT. Plain navigation ("move to the kitchen") by a
    mobile robot needs no gripper. Unknown verbs are never treated as conflicts.
    """
    key = _action_key(action)
    if not key:
        return None
    if key[0] == "move":
        if offer.get("mobile") is False:
            return "a FIXED robot cannot move or carry anything to another place"
        if not _object_key(action):
            return None
    if _capability_status(action, offer) == -1:
        return "uses a capability listed under CANNOT"
    return None


def _inventory_match(action, offer):
    obj = _object_key(action)
    items = list(offer.get("has_items", [])) + list(offer.get("see_items", []))
    return bool(obj) and any(tuple(_tokens(item)) == obj for item in items)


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
    """Structural validation plus removal of explicit physical contradictions only.

    Legacy arguments are accepted but deliberately ignored. No duplicate checks, orphan pickup
    deletion, semantic request deletion, regeneration or task repair.
    Removed: invalid types, empty steps, RECEIVE without item or an existing target robot, and
    LOCAL steps with an explicit physical contradiction (_hard_conflict).
    Kept with a note: invalid serves/enables are cleared, so a mis-indexed collaboration request is
    not lost. In Stage 4 (PlanGraph.need_of) a request without enables is waited for by the robot's
    next LOCAL step that shares an object word with it; if none does, no step waits for it.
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
        room = me.profile.room
        if t == "LOCAL":
            conflict = _hard_conflict(text, profile)
            if conflict:
                note(i, "removed capability conflict", conflict, text)
                continue
            want = _text(s.get("room")).lower().replace(" ", "_")
            if want and want != room:
                if want not in cfg.rooms:
                    note(i, "cleared room", f"{want!r} is not a room of this task; own room used", text)
                elif not me.profile.mobile:
                    note(i, "removed capability conflict", "a FIXED robot cannot act in another room", text)
                    continue
                else:
                    room = want
        serves = _index(s.get("serves"))
        if serves is None or not 0 <= serves < len(goals):
            note(i, "unlinked goal", "missing or invalid serves; step retained", text)
            serves = None
        enables = _index(s.get("enables")) if t in REQUEST_TYPES else None
        if t == ASK_HELP and s.get("target"):
            note(i, "cleared target", "ASK_HELP does not name a helper", text)
        kept.append({"_i": i, "type": t, "text": text, "item": item, "target": target,
                     "condition": condition, "enables": enables, "serves": serves, "room": room})
    # Only later LOCAL steps can consume a request. Resolve original indices, not compacted indices.
    local_indices = {s["_i"] for s in kept if s["type"] == "LOCAL"}
    out = []
    for s in kept:
        en = s["enables"]
        valid = en is not None and en > s["_i"] and en in local_indices
        if en is not None and not valid:
            note(s["_i"], "cleared enables", "not a surviving later LOCAL; request retained, its robot's next LOCAL about the same object waits for it", s["text"])
            s["enables"] = None
        elif s["type"] == RECEIVE and en is None:
            note(s["_i"], "unlinked RECEIVE", "no enables; request retained, its robot's next LOCAL about the same object waits for it", s["text"])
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
    system = PLAN_SYSTEM.format(agent=agent, room=me.profile.room, verb_notes=VERB_NOTES, rooms=", ".join(cfg.rooms),
                                own_needs=", ".join(str(x) for x in own_needs) or "(none)")
    user = PLAN_USER.format(task=cfg.task, main_room=main_room_plan(cfg, agent), deadline=cfg.deadline_min, own_offer=_j(own.public()),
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
