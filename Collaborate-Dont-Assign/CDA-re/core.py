"""Data structures shared by every stage of CDA.

All stages exchange structured steps (Step), not free sentences. Natural language is produced
only at the very end (render.py).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

STEP_TYPES = ("LOCAL", "RECEIVE", "ASK_HELP", "PASS", "HELP")
REQUEST_TYPES = ("RECEIVE", "ASK_HELP")

# Verb groups (spelling-normalized) used by the world rules: a robot has two hands, and every object it
# picks up must later leave its hands.
PICK_VERBS = {"pick_up", "pick", "take", "grab", "gather", "collect", "lift", "hold", "take_out"}
RELEASE_VERBS = {"put_down", "put", "place", "set", "set_down", "drop", "bring", "carry", "give", "hand",
                 "store", "put_away", "return", "hang", "pack", "deliver", "transport"}
HANDLING_VERBS = PICK_VERBS | RELEASE_VERBS
CARRY_VERBS = {"bring", "carry", "deliver", "transport"}   # take objects to another room
# A robot walking to another room with nothing named as the object ("move" + no object). The step
# has no object keys, so the object checks of Stage 4 ignore it.
MOVE_VERBS = {"move", "move_to", "go", "go_to", "walk", "walk_to", "navigate", "navigate_to",
              "travel", "travel_to", "return_to", "enter"}
HELPER_GOAL = "help other robots"   # Stage 2 goal of a robot with no work of its own
MAX_OBJECTS_IN_HANDS = 2
PLAN_TYPES = ("LOCAL", "RECEIVE", "ASK_HELP")          # types a robot may write in Stage 2
ANSWER_OF = {"RECEIVE": "PASS", "ASK_HELP": "HELP"}    # request type -> answer type

# limits (one place for all settings)
SETTINGS = {
    "model": "gpt-4o",
    "temperature": 0.5,
    "image_detail": "low",
    "can_do_max": 10,
    "need_max": 5,
    "goals_max": 3,
}


def norm_name(text) -> str:
    """Spelling-only normalization used for every name comparison:
    lowercase, spaces/underscores/hyphens unified, outer spaces removed. No word splitting."""
    return re.sub(r"[\s_\-]+", "_", str(text or "").strip().lower()).strip("_")


def human(text) -> str:
    """Underscores -> spaces, for rendering."""
    return str(text or "").replace("_", " ").strip()


def as_objects(raw) -> list[str]:
    """`object` may be one name or a list of names (several objects handled in one step).
    A list written as one string ("bread, apple and egg") is read as several names."""
    items = raw if isinstance(raw, list) else [raw]
    out = []
    for x in items:
        for part in re.split(r"\s*,\s*|\s+and\s+|\s*&\s*", str(x or "")):
            name = " ".join(part.split())
            if name and name not in out:
                out.append(name)
    return out


# ----------------------------------------------------------------------------- robots and task
@dataclass
class Robot:
    id: str
    room: str
    mobile: bool
    capability: str
    images: list[str] = field(default_factory=list)
    hidden_info: str = ""

    @property
    def mobility(self) -> str:
        if self.mobile:
            return "mobility: you can move between rooms"
        return "mobility: you are FIXED IN PLACE and cannot leave your spot"

    @property
    def mobility_tag(self) -> str:
        return "MOBILE" if self.mobile else "FIXED"


@dataclass
class TaskConfig:
    task_id: str
    task: str
    deadline_min: int
    robots: list[Robot]
    rooms: list[str]
    main_room: str = ""       # room the user is in ("me", "the room" in the task); "" = none

    @classmethod
    def from_loader(cls, cfg: dict, rooms: list[str] | None = None) -> "TaskConfig":
        """cfg = loader.build_cda_task_config(...). Robots are R1..Rn in config order.
        rooms: every room of the task (room types). Defaults to the robots' rooms."""
        robots = []
        for i, a in enumerate(cfg["agents"], start=1):
            hid = a.get("hidden_info", "")
            hid = "\n".join(hid) if isinstance(hid, list) else (hid or "")
            robots.append(Robot(f"R{i}", norm_name(a["room"]), bool(a["mobile"]), a["capability"],
                                list(a.get("images", [])), hid))
        all_rooms = [norm_name(r) for r in (rooms or [])] + [r.room for r in robots]
        return cls(cfg["task_id"], cfg["task"], cfg.get("deadline_min", 0), robots,
                   list(dict.fromkeys(all_rooms)), norm_name(cfg.get("main_room") or ""))

    @property
    def main_room_line(self) -> str:
        """The MAIN ROOM line of the Stage 1 / 2 / 4 messages. A task without a main room is about every room."""
        if not self.main_room:
            return "MAIN ROOM: none (the TASK is about every room of the home, so every room needs its own plan)"
        return (f"MAIN ROOM: {self.main_room} (the user is in this room: \"me\", \"the room\" and places "
                f"the TASK does not put in a room mean the {self.main_room})")

    @property
    def ids(self) -> list[str]:
        return [r.id for r in self.robots]

    def robot(self, rid: str) -> Robot:
        return next(r for r in self.robots if r.id == rid)


def robot_number(rid: str) -> int:
    try:
        return int(str(rid)[1:])
    except ValueError:
        return 10 ** 6


# ----------------------------------------------------------------------------- stage outputs
@dataclass
class Offer:
    robot: str
    room: str
    mobile: bool
    capability: str
    can_do: list[str] = field(default_factory=list)
    need_from_others: list[str] = field(default_factory=list)
    has_items: list[str] = field(default_factory=list)
    reasoning: str = ""
    item_places: dict[str, str] = field(default_factory=dict)   # has_items name -> where it is
    out_of_reach: list[str] = field(default_factory=list)       # has_items a fixed robot cannot take itself

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Step:
    id: str
    robot: str
    type: str
    verb: str
    object: str
    room: str
    place: str | None = None
    target: str | None = None
    after: list[str] = field(default_factory=list)
    enables: str | None = None
    serves: int | None = None
    origin: str = "plan"            # "plan" (Stage 2) | "stage3"
    answers: str | None = None      # Stage 3 answers: the request id
    reason: str = ""
    proposal: bool = False          # Stage 3: proposed without a request, for another robot's goal
    for_goal: int | None = None     # proposal: index of the target robot's goal it serves
    flags: list[str] = field(default_factory=list)   # Stage 2 format / capability notes (step is kept)
    objects: list[str] = field(default_factory=list)  # one or more objects; `object` is their display text
    from_room: str | None = None    # Stage 2: room where the step starts (`room` is where it ends)

    def __post_init__(self):
        if not self.objects and self.object:
            self.objects = [self.object]

    @property
    def keys(self) -> set[str]:
        """Object names for comparison (spelling-normalized)."""
        return {norm_name(o) for o in self.objects if norm_name(o)}

    @property
    def is_request(self) -> bool:
        return self.type in REQUEST_TYPES

    @property
    def is_move(self) -> bool:
        """The robot itself goes to another room (or spot); no object is handled."""
        return self.type == "LOCAL" and norm_name(self.verb) in MOVE_VERBS and not self.keys

    def short(self) -> str:
        loc = f" @{self.room}" + (f"/{self.place}" if self.place else "")
        return f"{self.id} {self.type} {self.verb} {self.object}{loc}"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    robot: str
    goals: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)       # Stage 2 steps in the robot's order
    answers: list[Step] = field(default_factory=list)     # Stage 3 answers (not in the order chain)

    @property
    def helper(self) -> bool:
        """No work of its own for this task: its role in Stage 3 is to help the other robots."""
        return not self.steps

    def all_steps(self) -> list[Step]:
        return self.steps + self.answers

    def to_dict(self) -> dict:
        return {"robot": self.robot, "goals": self.goals,
                "steps": [s.to_dict() for s in self.steps],
                "answers": [s.to_dict() for s in self.answers]}


@dataclass
class Candidate:
    """A candidate collaboration edge: answer step -> request step."""
    request: str
    answer: str
    provider: str
    targeted: bool
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------------------- event log
class EventLog:
    """Every rejection, removal and decision is recorded here (no silent failure)."""

    def __init__(self):
        self.events: list[dict] = []

    def add(self, stage: str, kind: str, **detail) -> None:
        self.events.append({"stage": stage, "kind": kind, **detail})

    def of(self, stage: str | None = None, kind: str | None = None) -> list[dict]:
        return [e for e in self.events
                if (stage is None or e["stage"] == stage) and (kind is None or e["kind"] == kind)]
