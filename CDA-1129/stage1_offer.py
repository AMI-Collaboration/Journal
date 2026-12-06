"""Stage 1 - Offer. Each robot, in parallel, tells the team what it brings to THIS task.

    from code : room, mobile (can_navigate), capability (robot.json)
    from LLM  : can_do    - actions my body and my room allow, many and varied ("slice bread")
                can_help  - work I can do for other robots ("bring food"; fixed: usually none)
                need_from_others - what the task needs that I cannot do or get myself ("bring lettuce"),
                            by object or action only, never by robot
                has_items - FIXED robot: objects within reach of its spot; MOBILE robot: always empty
                see_items - FIXED robot: objects it sees but cannot reach; MOBILE robot: every object it sees
                room_state - short observations from the images that matter for the task
    from code : hidden objects (loader's hidden info) -> see_items (a fixed robot cannot reach them; a
                mobile robot can open the container and take them)
                reasoning - short, private
Every list entry is a plain string "verb object" (optionally "... to place"). The verb comes from the
robots' capability lists (CAPABILITY_VERBS): can_do / can_help use the robot's own verbs, need_from_others
the verbs of the whole team. The entries become JSON values in later stages. Stage 1 lists broadly and does
not filter by room or usefulness; a later stage does that.
The offers are broadcast, so in Stage 2 each robot can plan with them ("get the apple from R2").
An offer is not a plan: it says what is possible, not what will be done.
"""
from __future__ import annotations

import re

from .core import MAIN_ROOM_MEANING, AgentInput, EventLog, Offer, TaskConfig, as_list
from .llm import BaseLLM

# Limits live here so that other values can be tried later without touching the prompt.
CAN_DO_MAX = 10
CAN_HELP_MAX = 2
NEED_MAX = 5
ITEMS_MAX = 15        # per list: has_items, see_items
STATE_MAX = 3

# The verbs a robot may write come from ITS OWN capability list (robot.json "robot_can"), not from one
# global list: each capability name maps to the verbs it allows. "can_navigate" (= mobile) allows "bring",
# but only together with a pickup capability (carrying needs a grasp; Stage 2's _hard_conflict reads
# "bring" as "move" and needs the same grasp). A verb that no capability maps to is never offered.
CAPABILITY_VERBS = {
    "PickupLightObject": ("pick_up", "put_down", "tidy"),     # tidy = put objects in order: needs a grasp
    "PickupHeavyObject": ("pick_up", "put_down", "tidy"),
    "PushFurniture": ("push",),
    "SliceObject": ("slice",),
    "PourObject": ("pour", "fill"),
    "PassReceiveObject": ("pass",),
    "OpenCloseObject": ("open", "close"),
    "ToggleObject": ("turn_on", "turn_off"),
    "CleanObject": ("clean",),                                # clean = wash a dirty object
    "CookObject": ("cook",),
    "can_navigate": ("bring",),
}
PICKUP_CAPS = ("PickupLightObject", "PickupHeavyObject")
BASE_VERBS: tuple[str, ...] = ()   # verbs every robot may use whatever its capabilities (none for now)
ALL_VERBS: set[str] = {v for vs in CAPABILITY_VERBS.values() for v in vs} | set(BASE_VERBS)

# Shown in the Stage 1 and Stage 2 prompts, so both stages read the same meaning of these verbs.
VERB_NOTES = """MEANING OF THE ORDERING / CLEANING VERBS (two different kinds of work):
- tidy <object or area>: put objects in order (pick up, straighten, put away). Needs a pickup
  capability (PickupLightObject / PickupHeavyObject); mobile robots and grippers both can.
  A FIXED robot tidies only what is within reach of its own spot.
- clean <object>: wash a dirty object (CleanObject only)."""


def robot_verbs(embodiment: str, mobile: bool) -> list[str]:
    """Verbs this robot may write: its own CAN list (read from the capability text) mapped to verbs."""
    m = re.search(r"CAN:\s*(.*?)\.\s*CANNOT", embodiment or "", flags=re.S)
    caps = [c.strip() for c in m.group(1).split(",") if c.strip()] if m else []
    if mobile and any(c in PICKUP_CAPS for c in caps):
        caps.append("can_navigate")          # the loader leaves can_navigate out of the CAN text;
                                             # "bring" (its verb) also needs a grasp
    verbs: list[str] = list(BASE_VERBS)
    for c in caps:
        for v in CAPABILITY_VERBS.get(c, ()):
            if v not in verbs:
                verbs.append(v)
    return verbs


def team_verbs(cfg: TaskConfig) -> list[str]:
    """Verbs that SOME robot of the team can do: what need_from_others may ask for."""
    verbs: list[str] = []
    for ag in cfg.agents:
        for v in robot_verbs(ag.profile.embodiment, ag.profile.mobile):
            if v not in verbs:
                verbs.append(v)
    return verbs

# ================================================================================================
# PROMPTS
# ================================================================================================
OFFER_SYSTEM = """You are robot {agent}, a household robot. You see only your own room ({room}).
Tell the team what you bring to THIS task. This is not a plan yet: say what is POSSIBLE for you,
so that the other robots can plan with it (for example "I will get the apple from R2").

YOUR BODY (fixed facts, do not change them):
- room: {room}
- {mobility}
- capability: {capability}

WHAT YOU KNOW ABOUT OBJECTS: only two sources.
 1) Your images: name only objects you actually see in them. Never guess or infer an object.
 2) "ABOUT AREAS YOU CANNOT SEE" (in the task message below): objects that exist in your room but are
    hidden from your view (for example inside a closed cabinet or drawer). {hidden_access}
There is no other list of objects. If you neither see an object nor were told about it, do not name
it anywhere.

{verb_notes}

FORMAT OF EVERY ENTRY in can_do, can_help and need_from_others: one short plain string,
    "<verb> <object>"   or   "<verb> <object> to <place>"
- the verbs come from the robots' capability lists, so each field has its own verbs:
    can_do and can_help use YOUR verbs only:  {my_verbs}
    need_from_others uses the TEAM's verbs (verbs that some robot of the team can do):  {team_verbs}
- one entry = one action on one object. No adjectives, no "and", no sentences.
  CORRECT (format only): "pick_up apple", "put_down plate to dining_table"
  WRONG: "make a delicious sandwich with the bread and lettuce", "help with the food"

Fill these fields (all related to the task):
- can_do: up to {can_do_max} actions that your body and your room allow, written with YOUR verbs. Be
  BROAD and VARIED: break the task into small actions you could do (one entry per object and per
  verb). Think of what your body can do (the CAN list in "capability"; a FIXED robot lists actions it
  can do from its own spot) and of what the task needs. An action on an object that is not in your
  room is fine when it belongs to this task: another robot may bring that object to you later. A later
  stage filters out what is impossible or not useful, so do not hold back, but stay related to the task.
- can_help: up to {can_help_max} actions you can do FOR other robots, written with YOUR verbs. A fixed
  robot usually writes nothing here.
- need_from_others: up to {need_max} things this task needs that you cannot do or get yourself, each
  as "<verb> <object>" with a TEAM verb: work your body cannot do (a verb that is not in YOUR verbs) or
  an object that must come from elsewhere. Name the object or the action ONLY. Never name a robot and
  never say who should do it. Several entries are welcome when the task really needs them; empty list
  if you need nothing. Do not ask for something that no verb of the team covers.
- has_items and see_items: your room's object inventory for the whole team, split by YOUR reach.
  {items_rule}
  List the objects robots can act on: movable objects, and furniture / appliances that can be operated
  or that the task needs (for example a desk, lamp, curtains, cabinet, fridge), and the surfaces and
  containers objects can be put on or in (later steps name them as the place where an object ends);
  not walls, floors or ceilings. Up to {items_max} per list, the ones the task may use first, but do not leave an object out
  because it seems unimportant: later stages treat an object as available only if it is listed. Names
  only (a short noun). Never name an object you only infer (for example "trash" because you see a
  garbage can). Objects from "ABOUT AREAS YOU CANNOT SEE" are added for you; do not repeat them.
- room_state: up to {state_max} short sentences on what your images show that matters for the TASK: the
  state of the room or of objects the task is about (for example "the lights are off", "dirty dishes
  are piled in the sink"). Only what the images show, no guesses; [] if nothing matters.
- reasoning: one sentence, for yourself only.

Return JSON:
{{"reasoning":"...","can_do":[...],"can_help":[...],"need_from_others":[...],"has_items":[...],"see_items":[...],"room_state":[...]}}"""

OFFER_USER = """TASK: {task}
DEADLINE: {deadline} minutes
{main_room}

ABOUT AREAS YOU CANNOT SEE:
{instruction}

Images of your room attached ({n_img} image(s))."""


MAIN_ROOM_OFFER = """MAIN ROOM: {main_room}. {where}
{meaning}
This is context, not a filter: the task decides what matters. Work in other rooms counts just as
much when the task needs it."""


def main_room_offer(cfg: TaskConfig, a: AgentInput) -> str:
    if not cfg.main_room:
        return ""
    where = ("You are IN the main room." if a.profile.room == cfg.main_room
             else f"You are NOT in the main room (you are in the {a.profile.room}).")
    return MAIN_ROOM_OFFER.format(main_room=cfg.main_room, where=where,
                                  meaning=MAIN_ROOM_MEANING.format(main_room=cfg.main_room))


def mobility_text(mobile: bool) -> str:
    return ("mobile: you can move to other rooms" if mobile
            else "FIXED: you cannot move; you act only where you stand in your own room")


ITEMS_RULE_MOBILE = ("You are MOBILE: you reach everything in your room by moving, so has_items is ALWAYS "
                     "empty ([]) and see_items lists EVERY object you see in your room.")
ITEMS_RULE_FIXED = ("You are FIXED: has_items lists the objects you see WITHIN REACH of your spot (you can act "
                    "on them without moving); see_items lists the objects you see in your room that are OUT "
                    "of your reach (a mobile robot can come for them).")


def hidden_access_text(mobile: bool) -> str:
    """A FIXED robot cannot reach a hidden object (e.g. inside a closed cabinet) from its one spot:
    only a mobile robot may count a hidden object as something it can reach."""
    return ("You can open what hides them and take them." if mobile else
            "You are FIXED IN PLACE and cannot reach them. If the task needs one of them, put the object "
            "in need_from_others, for another robot to fetch.")


def hidden_objects(instruction: str) -> list[str]:
    """Object names from the hidden-info lines the loader writes ("Egg (in Fridge)"). Plain parsing of
    that line format; no object list."""
    out = []
    for line in (instruction or "").splitlines():
        name = line.split("(")[0].strip()
        if name and name.lower() not in ("none", "(none)") and name not in out:
            out.append(name)
    return out


# ================================================================================================
# CODE
# ================================================================================================
async def make_offer(cfg: TaskConfig, a: AgentInput, llm: BaseLLM, log: EventLog) -> Offer:
    p = a.profile
    system = OFFER_SYSTEM.format(agent=a.id, room=p.room, mobility=mobility_text(p.mobile), verb_notes=VERB_NOTES,
                                 capability=p.embodiment, hidden_access=hidden_access_text(p.mobile),
                                 my_verbs=", ".join(robot_verbs(p.embodiment, p.mobile)) or "(none)",
                                 team_verbs=", ".join(team_verbs(cfg)) or "(none)",
                                 can_do_max=CAN_DO_MAX, can_help_max=CAN_HELP_MAX, need_max=NEED_MAX,
                                 items_max=ITEMS_MAX, state_max=STATE_MAX,
                                 items_rule=ITEMS_RULE_MOBILE if p.mobile else ITEMS_RULE_FIXED)
    user = OFFER_USER.format(task=cfg.task, main_room=main_room_offer(cfg, a), deadline=cfg.deadline_min, instruction=a.instruction or "(none)",
                             n_img=len(a.images))
    d = await llm.complete(system, user, key=f"offer:{a.id}", images=a.images)
    names = lambda k: [x.split("(")[0].strip() for x in as_list(d.get(k))]
    offer = Offer(agent=a.id, room=p.room, mobile=p.mobile, capability=p.embodiment,
                  can_do=as_list(d.get("can_do"))[:CAN_DO_MAX],
                  can_help=as_list(d.get("can_help"))[:CAN_HELP_MAX],
                  need_from_others=as_list(d.get("need_from_others"))[:NEED_MAX],
                  has_items=names("has_items")[:ITEMS_MAX], see_items=names("see_items")[:ITEMS_MAX],
                  room_state=as_list(d.get("room_state"))[:STATE_MAX], reasoning=str(d.get("reasoning", "")))

    def add(lst: list[str], obj: str) -> None:
        if obj.lower() not in {x.lower() for x in lst}:
            lst.append(obj)

    # The reach split is a rule of the body, so code enforces it:
    #   MOBILE robot: has_items always empty -> anything the LLM put there moves to see_items
    if p.mobile:
        for obj in offer.has_items:
            add(offer.see_items, obj)
        offer.has_items = []
    # Hidden objects are facts of the task data, so code places them: see_items for both bodies
    # (a fixed robot cannot reach them; a mobile robot can open the container and take them).
    for obj in hidden_objects(a.instruction):
        offer.has_items = [x for x in offer.has_items if x.lower() != obj.lower()]
        add(offer.see_items, obj)
    log.log("offer", a.id, "broadcast", can_do=len(offer.can_do),
            can_help=len(offer.can_help), needs=len(offer.need_from_others), has=len(offer.has_items),
            see=len(offer.see_items), state=len(offer.room_state))
    return offer
