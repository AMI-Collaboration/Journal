"""Stage 4.1 / 4.2 - plan graph, traversal and the scheduling function.

Nodes are steps. Edges: SEQ (a robot's own order and `after`), TRANSFER (PASS -> RECEIVE candidates),
HELP (HELP -> ASK_HELP candidates) and ORDER (added in 4.3). A chosen PASS-RECEIVE or HELP-ASK_HELP
pair is scheduled as one bundled node: both robots use the same t.

Hand-over orders are added by code from the structure alone (same object name after spelling
normalization): a robot gives an object only after its own steps on that object, an object is
carried only after the step that prepared it, and a step that uses a delivered object waits for the
delivery. Order questions that need meaning (different names, e.g. "pack food" after "bring bread")
are listed for the Graph LLM as order checks, which it must answer one by one.

The same `resolve` + `schedule` functions are used for the 4.2 "what if" numbers and for the final
schedule in 4.4, so the numbers the Graph LLM sees are the numbers the final plan gets.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from core import (CARRY_VERBS, HANDLING_VERBS, MAX_OBJECTS_IN_HANDS, PICK_VERBS, RELEASE_VERBS, Candidate, Plan, Step,
                  TaskConfig, human, norm_name, robot_number)


@dataclass
class Removal:
    why: str
    root: str                      # the step whose removal started this chain
    covered_by: str | None = None  # set when another step does the same work (merge / duplicate)
    bridge: bool = False           # DROP unneeded / constraint: steps that only come `after` it are kept
                                   # and wait for its own predecessors instead


@dataclass
class Scenario:
    alive: list[str]
    removed: dict[str, Removal]
    times: dict[str, int] | None   # None when the graph has a cycle
    pairs: list[tuple[str, str]] = field(default_factory=list)
    auto_orders: list[dict] = field(default_factory=list)   # hand-over orders added by code
    handovers: dict[str, str] = field(default_factory=dict)  # ASK_HELP "bring" id -> helper's RECEIVE id
    batches: list[list[str]] = field(default_factory=list)  # steps of one robot done together in one t

    @property
    def cycle(self) -> bool:
        return self.times is None

    @property
    def makespan(self) -> int | None:
        if self.times is None:
            return None
        return (max(self.times.values()) + 1) if self.times else 0


def held_keys(plan: Plan, stop: str | None = None, skip: set[str] | None = None) -> dict[str, str]:
    """Objects the robot holds just before step `stop` (or after its whole Stage 2 plan):
    object key -> the step that picked it up (picked up and not put down / carried / given since).
    Steps in `skip` (removed from the plan) are not counted."""
    held: dict[str, str] = {}
    for s in plan.steps:
        if s.id == stop:
            break
        if skip and s.id in skip:
            continue
        v = norm_name(s.verb)
        if s.type == "LOCAL" and v in PICK_VERBS:
            held.update({k: s.id for k in s.keys})
        elif s.type == "LOCAL" and v in RELEASE_VERBS:   # a request ("please bring") releases nothing yet
            for k in s.keys:
                held.pop(k, None)
    return held


def held_before(plan: Plan, q: Step) -> bool:
    """True when the robot still holds some of q's objects at q."""
    return bool(set(held_keys(plan, q.id)) & q.keys)


def held_at_end(g: "PlanGraph", sc: Scenario) -> list[dict]:
    """World rule check: objects a robot picked up and still holds when the plan ends."""
    if sc.times is None:
        return []
    out = []
    by_robot: dict[str, list[str]] = {}
    for sid in sorted(sc.alive, key=lambda i: (sc.times[i], g.prio[i])):
        by_robot.setdefault(g.steps[sid].robot, []).append(sid)
    for rid, sids in sorted(by_robot.items(), key=lambda x: robot_number(x[0])):
        held: dict[str, str] = {}                        # object key -> step that picked it up
        for sid in sids:
            s, v = g.steps[sid], norm_name(g.steps[sid].verb)
            if s.type == "RECEIVE" or (s.type == "LOCAL" and v in PICK_VERBS):
                held.update({k: sid for k in s.keys})
            elif v in RELEASE_VERBS or s.type == "PASS" or sid in sc.handovers:
                for k in s.keys:
                    held.pop(k, None)
        if held:
            by_step: dict[str, list[str]] = {}
            for k, sid in held.items():
                by_step.setdefault(sid, []).append(k)
            for sid, keys in by_step.items():
                out.append({"robot": rid, "step": sid, "objects": sorted(keys)})
    return out


def hands_over_limit(g: "PlanGraph", sc: Scenario) -> list[dict]:
    """World rule check over time: a robot holds more than MAX_OBJECTS_IN_HANDS objects at once
    (for example it picks up two objects, then two more, before handing anything over)."""
    if sc.times is None:
        return []
    out = []
    by_robot: dict[str, list[str]] = {}
    for sid in sorted(sc.alive, key=lambda i: (sc.times[i], g.prio[i])):
        by_robot.setdefault(g.steps[sid].robot, []).append(sid)
    for rid, sids in sorted(by_robot.items(), key=lambda x: robot_number(x[0])):
        held: set[str] = set()
        worst: dict | None = None
        for sid in sids:
            s, v = g.steps[sid], norm_name(g.steps[sid].verb)
            if s.type == "RECEIVE" or (s.type == "LOCAL" and v in PICK_VERBS):
                held |= s.keys
            elif v in RELEASE_VERBS or s.type == "PASS" or sid in sc.handovers:
                held -= s.keys
            if len(held) > MAX_OBJECTS_IN_HANDS and (worst is None or len(held) > len(worst["objects"])):
                worst = {"robot": rid, "step": sid, "t": sc.times[sid], "objects": sorted(held)}
        if worst:
            out.append(worst)
    return out




def match_candidates(g: "PlanGraph", sc: Scenario) -> dict[str, list[str]]:
    """Requests nobody answered, with steps that may already do the same work (same room, same kind
    of action). Object names are not compared: "snacks" may be the bread another robot carries.
    The Graph LLM decides with MATCH; a robot's own carrying step can meet its own RECEIVE."""
    alive = set(sc.alive)
    out: dict[str, list[str]] = {}
    for qid, q in g.requests.items():
        unmet_only = qid in sc.removed and sc.removed[qid].root == qid      # removed only because unanswered
        if (qid not in alive and not unmet_only) or any(c.answer in alive for c in g.candidates[qid]):
            continue
        qv = norm_name(q.verb)
        found = []
        for s in g.steps.values():
            if s.id == qid or s.origin in ("handover", "support") or s.room != q.room:
                continue
            sv = norm_name(s.verb)
            other_ok = s.robot != q.robot and (s.id in g.proposals or (s.origin == "plan" and s.type == "LOCAL"
                                                                          and s.id in alive))
            if q.type == "ASK_HELP":
                if other_ok and (sv == qv or (qv in CARRY_VERBS and sv in CARRY_VERBS)):
                    found.append(s.id)
            else:                                  # RECEIVE: objects that arrive in this room
                own = s.robot == q.robot and s.origin == "stage3" and not s.proposal and s.id in alive
                if sv in CARRY_VERBS and (own or other_ok):
                    found.append(s.id)
        if found:
            out[qid] = sorted(found, key=lambda i: g.prio[i])[:4]
    return out


class PlanGraph:
    """4.1 - graph construction."""

    def __init__(self, cfg: TaskConfig, plans: dict[str, Plan], candidates: list[Candidate],
                 offers: dict | None = None):
        self.cfg = cfg
        self.offers = offers or {}
        self.plans = plans
        self.steps: dict[str, Step] = {s.id: s for p in plans.values() for s in p.all_steps()}
        self.requests: dict[str, Step] = {s.id: s for p in plans.values() for s in p.steps if s.is_request}
        self.candidates: dict[str, list[Candidate]] = {q: [] for q in self.requests}
        for c in candidates:
            self.candidates[c.request].append(c)
        for q in self.candidates:
            self.candidates[q].sort(key=lambda c: (robot_number(c.provider), c.answer))
        self.cand_by_answer = {c.answer: c for c in candidates}
        self.proposals: dict[str, Step] = {s.id: s for p in plans.values() for s in p.answers if s.proposal}
        # order position of every step inside its robot (Stage 2 first, then Stage 3 answers)
        self.prio: dict[str, tuple[int, int]] = {}
        for p in plans.values():
            for i, s in enumerate(p.steps):
                self.prio[s.id] = (0, i)
            for i, s in enumerate(p.answers):
                self.prio[s.id] = (1, 4 * i + 2)      # room for the code-made steps around it
        self.enablers: dict[str, list[str]] = {}
        for q in self.requests.values():
            if q.enables:
                self.enablers.setdefault(q.enables, []).append(q.id)
        # Hand-over (world rule: an object goes from robot to robot only by PASS / RECEIVE in one room).
        # When a robot asks for objects it is still holding to be carried ("bring"), the helper first
        # comes and receives them, then carries them. Code adds the helper's RECEIVE step; nothing else
        # changes, and it exists only while its HELP answer is in the plan.
        self.handover: dict[str, str] = {}          # HELP answer id -> its RECEIVE step id
        self.handover_main: dict[str, str] = {}     # RECEIVE step id -> HELP answer id
        self.extra_after: dict[str, list[str]] = {}
        for qid, q in self.requests.items():
            if q.type != "ASK_HELP" or norm_name(q.verb) != "bring" or not held_before(plans[q.robot], q):
                continue
            for c in self.candidates[qid]:
                a = self.steps[c.answer]
                rid = f"{a.id}h"
                self.steps[rid] = Step(rid, a.robot, "RECEIVE", "receive", q.object, cfg.robot(q.robot).room,
                                       None, q.robot, list(a.after), None, None, origin="handover",
                                       answers=qid, objects=list(q.objects))
                self.prio[rid] = (1, self.prio[a.id][1] - 1)
                self.handover[a.id], self.handover_main[rid] = rid, a.id
                self.extra_after[a.id] = [rid]
        # The same for a proposal that carries objects the robot it helps is still holding: code adds
        # that robot's PASS and the helper's RECEIVE. They exist only while the proposal is adopted.
        self.proposal_pass: dict[str, str] = {}     # proposal id -> holder's PASS step id
        for pid, a in self.proposals.items():
            if norm_name(a.verb) != "bring" or a.target not in plans:
                continue
            held = held_keys(plans[a.target])
            picks = sorted({held[k] for k in a.keys if k in held}, key=lambda i: self.prio[i])
            if not picks:
                continue
            hold_room = cfg.robot(a.target).room
            pid_p, rid = f"{a.id}p", f"{a.id}h"
            self.steps[pid_p] = Step(pid_p, a.target, "PASS", "give", a.object, hold_room, None, a.robot,
                                     [picks[-1]], None, None, origin="handover", objects=list(a.objects))
            self.steps[rid] = Step(rid, a.robot, "RECEIVE", "receive", a.object, hold_room, None, a.target,
                                   list(a.after), None, None, origin="handover", objects=list(a.objects))
            self.prio[pid_p] = (2, len(self.prio))
            self.prio[rid] = (1, self.prio[a.id][1] - 1)
            self.handover[a.id] = rid
            self.handover_main[rid] = self.handover_main[pid_p] = a.id
            self.proposal_pass[a.id] = pid_p
            self.extra_after[a.id] = [rid]
        self._add_support_steps()

    def _place_of(self, holder: str, objects: list[str]) -> str | None:
        """Where the holder's offer says the (first) object is, e.g. "cabinet"."""
        places = {norm_name(k): v for k, v in getattr(self.offers.get(holder), "item_places", {}).items()}
        return next((norm_name(places[norm_name(o)]) for o in objects if norm_name(o) in places), None)

    def _add_support_steps(self) -> None:
        """What a helper physically does around its Stage 3 step (answer or proposal), added by code
        like the hand-over steps. They exist only while that step is in the plan.
        - "{id}m" move: the helper walks to the room where its help starts, when that is not its own
          room (a helper is taken to start from its own room).
        - "{id}k" pick up: a carrying helper takes the objects itself when nobody hands them over
          (the robot that asked does not hold them, e.g. they are out of a fixed robot's reach).
        - "{id}d" put down: a carrying helper puts the objects down in the destination room."""
        self.support_main: dict[str, str] = {}      # code-made step id -> its Stage 3 step id
        self.carried: dict[str, list[str]] = {}     # Stage 3 step with a hand-over -> all objects it carries
        by_id = self.requests
        for p in self.plans.values():
            for a in p.answers:
                helper = self.cfg.robot(a.robot)
                if not helper.mobile:
                    continue
                q = by_id.get(a.answers) if a.answers else None
                carry = a.type == "HELP" and norm_name(a.verb) in CARRY_VERBS
                h = self.handover.get(a.id)
                holder = q.robot if q is not None else a.target
                if not carry:
                    src = a.room
                elif h:
                    src = self.steps[h].room
                else:
                    src = (q.from_room if q is not None and q.from_room else None) or (
                        self.cfg.robot(holder).room if holder in self.cfg.ids else a.room)
                base = self.prio[a.id][1]

                def add(suffix, verb, objects, room, place, after, from_room, slot):
                    sid = f"{a.id}{suffix}"
                    self.steps[sid] = Step(sid, a.robot, "LOCAL", verb, ", ".join(objects), room, place, None,
                                           list(after), None, None, origin="support", objects=list(objects),
                                           from_room=from_room)
                    self.prio[sid] = (1, base + slot)
                    self.support_main[sid] = a.id
                    return sid

                # the holder's own request for these objects is met in the hand-over itself, so the
                # walk does not wait for it (the hand-over keeps that order)
                paired = [x for x in a.after if h and x in by_id and by_id[x].robot == holder
                          and by_id[x].keys & a.keys]
                first_after = list(a.after)
                if src != helper.room:
                    first_after = [add("m", "move", [], src, None, [x for x in a.after if x not in paired],
                                       helper.room, -2)] + paired
                if h:
                    # hand-over: the holder gives what it holds; what it does not hold (put down again,
                    # or its pick-up left the plan) the helper takes from its place ("k"). Which
                    # objects go which way is decided for every scenario in _split_handover.
                    if first_after != list(a.after):
                        self.steps[h].after = first_after
                    if carry and src != a.room:
                        kid = add("k", "pick_up", a.objects, src, self._place_of(holder, a.objects),
                                  [x for x in first_after if x not in paired] + [h], src, -1)
                        self.extra_after[a.id] = [h, kid]
                    self.carried[a.id] = list(a.objects)
                else:
                    if carry and src != a.room:
                        first_after = [add("k", "pick_up", a.objects, src, self._place_of(holder, a.objects),
                                           first_after, src, -1)]
                    if first_after != list(a.after):
                        self.extra_after[a.id] = first_after
                if carry and src != a.room:
                    place = (q.place if q is not None else a.place) or None
                    add("d", "put_down", a.objects, a.room, None if place in self.cfg.rooms else place,
                        [a.id], a.room, 1)

    def ordered_ids(self) -> list[str]:
        return sorted(self.steps, key=lambda i: (robot_number(self.steps[i].robot), self.prio[i]))

    def deps(self, sid: str) -> list[str]:
        """Steps that must finish before `sid` (own `after` + the requests that enable it)."""
        s = self.steps[sid]
        return (self.extra_after[sid] if sid in self.extra_after else list(s.after)) + self.enablers.get(sid, [])

    # ------------------------------------------------------------------ removal (clean-up rules)
    def resolve(self, selection: dict[str, str | None], removed_init: dict[str, Removal],
                adopted: set[str] | None = None) -> dict[str, Removal]:
        """Apply the clean-up rules until nothing changes:
        - a proposal that is not adopted is removed
        - a Stage 3 answer that is not selected (or whose request is gone) is removed
        - an unmet request is removed, and every step that depends on it
        - a step that depends on a removed step is removed, unless another step covers that work."""
        removed = dict(removed_init)
        changed = True
        while changed:
            changed = False
            for sid in self.ordered_ids():
                if sid in removed:
                    continue
                s = self.steps[sid]
                rm = None
                if s.origin == "support":
                    a = self.support_main[sid]
                    if a in removed:
                        rm = Removal("goes with a removed step", removed[a].root)
                elif s.origin == "handover":
                    a = self.handover_main[sid]
                    if a in removed:
                        rm = Removal("hand-over of a removed answer", removed[a].root)
                    elif self.proposal_pass.get(a) == sid and a in selection.values():
                        rm = Removal("the matched request hands over instead", sid)
                elif s.proposal:
                    if sid not in (adopted or set()):
                        rm = Removal("proposal not adopted", sid)
                elif s.origin == "stage3":
                    q = s.answers
                    if q in removed:
                        rm = Removal("its request was removed", removed[q].root)
                    elif selection.get(q) != sid:
                        rm = Removal("candidate not selected", sid)
                elif s.is_request:
                    a = selection.get(sid)
                    if a is None:
                        rm = Removal("unmet request", sid)
                    elif a in removed:
                        rm = Removal(f"its answer {a} was removed", removed[a].root)
                if rm is None:
                    for p in self.deps(sid):
                        if p in removed and removed[p].bridge and p not in self.enablers.get(sid, []):
                            continue          # only an order: bridged, not a need
                        if p in removed and not removed[p].covered_by:
                            rm = Removal(f"depends on removed step {p}", removed[p].root)
                            break
                if rm is not None:
                    removed[sid] = rm
                    changed = True
        self._split_handover(removed)
        return removed

    def _split_handover(self, removed: dict[str, Removal]) -> None:
        """For this set of removals, write on every hand-over what really changes hands: the holder
        gives only the objects it holds at that moment (picked up in a step that is still in the plan
        and not put down since); the helper takes the others from their place. A hand-over or a
        pick-up with no object left is taken out (the steps after it stay)."""
        gone = set(removed)
        for main, objs in self.carried.items():
            h, k = self.handover[main], f"{main}k"
            a, holder = self.steps[main], self.steps[self.handover[main]].target
            q = self.requests.get(a.answers) if a.answers else None
            held = held_keys(self.plans[holder], q.id if q is not None else None, gone)
            give = [o for o in objs if norm_name(o) in held]
            take = [o for o in objs if norm_name(o) not in held]
            for sid, part in ((h, give), (self.proposal_pass.get(main), give), (k, take)):
                if sid in self.steps:
                    self.steps[sid].objects, self.steps[sid].object = list(part), ", ".join(part)
            if k in self.steps:
                self.steps[k].place = self._place_of(holder, take)
            if main in removed:
                continue
            if not give:
                for sid in (h, self.proposal_pass.get(main)):
                    if sid in self.steps:
                        removed[sid] = Removal("nothing to hand over", main, bridge=True)
            if not take and k in self.steps:
                removed[k] = Removal("nothing to pick up", main, bridge=True)

    def covered(self, sid: str, removed: dict[str, Removal]) -> str | None:
        """Follow covered_by links to the step that now does this work (None if it is gone)."""
        seen = set()
        while sid in removed:
            if sid in seen or not removed[sid].covered_by:
                return None
            seen.add(sid)
            sid = removed[sid].covered_by
        return sid

    # ------------------------------------------------------------------ scheduling
    def deliveries(self, selection: dict[str, str | None], adopted: set[str] | None = None,
                   alive: set[str] | None = None) -> list[dict]:
        """Steps that move an object to another robot or room.
        selection=None lists every candidate (for order checks before anything is chosen)."""
        out = []
        for qid, q in self.requests.items():
            answers = ([c.answer for c in self.candidates[qid]] if selection is None
                       else [selection.get(qid)] if selection.get(qid) else [])
            for a in answers:
                st = self.steps[a]
                if alive is not None and (a not in alive or qid not in alive):
                    continue
                if st.type == "PASS":
                    out.append({"step": a, "partner": qid, "object": st.object, "keys": st.keys, "room": q.room,
                                "recipient": q.robot, "kind": "pass"})
                elif st.verb == "bring":
                    out.append({"step": a, "partner": qid, "object": st.object, "keys": st.keys, "room": st.room,
                                "recipient": None, "kind": "bring"})
        for pid, st in self.proposals.items():
            if (selection is None or pid in (adopted or set())) and (alive is None or pid in alive):
                if st.verb == "bring":
                    out.append({"step": pid, "partner": None, "object": st.object, "keys": st.keys,
                                "room": st.room, "recipient": st.target, "kind": "proposal"})
        return out

    def handover_candidates(self, alive: set[str], dels: list[dict]) -> list[tuple[str, str, str]]:
        """(before, after, why) hand-over orders that follow from the structure alone."""
        out = []
        steps = self.steps
        for d in dels:
            ds = steps[d["step"]]
            same = [i for i in alive if steps[i].keys & d["keys"] and i not in (d["step"], d["partner"])]
            for i in same:
                s = steps[i]
                if d["kind"] == "pass" and s.robot == ds.robot and s.origin == "plan" \
                        and s.type in ("LOCAL", "RECEIVE"):
                    out.append((i, d["step"], f"{ds.robot} handles {d['object']} before giving it"))
                elif d["kind"] in ("bring", "proposal") and s.robot != ds.robot and s.origin == "plan" \
                        and s.room != d["room"] and s.type == "LOCAL":
                    out.append((i, d["step"], f"{d['object']} is prepared by {s.robot} before it is carried"))
                elif s.robot != ds.robot and s.type in ("LOCAL", "HELP") and s.robot != d["recipient"] \
                        and s.room == d["room"]:
                    out.append((d["step"], i, f"{d['object']} must arrive in {d['room']} first"))
                elif d["kind"] == "proposal" and s.robot == d["recipient"] and s.room == d["room"] \
                        and s.type == "LOCAL":
                    out.append((d["step"], i, f"{d['object']} must arrive in {d['room']} first"))
            # a proposal made for robot X's goal g carries the result of that goal: it waits for X's
            # Stage 2 work on goal g in another room, even when the object names differ
            if d["kind"] == "proposal" and ds.for_goal is not None:
                for s in self.plans[ds.target].steps if ds.target in self.plans else []:
                    if s.id in alive and s.serves == ds.for_goal and s.type == "LOCAL" and s.room != d["room"]:
                        out.append((s.id, d["step"], f"proposal for {ds.target} goal {ds.for_goal} waits for that goal's work"))
        return out

    def scenario(self, selection: dict[str, str | None], removed_init: dict[str, Removal] | None = None,
                 orders: list[tuple[str, str]] | None = None, adopted: set[str] | None = None,
                 batches: list[list[str]] | None = None) -> Scenario:
        removed = self.resolve(selection, removed_init or {}, adopted)
        alive = [i for i in self.ordered_ids() if i not in removed]
        alive_set = set(alive)
        pairs = [(q, a) for q, a in selection.items() if a and q in alive_set and a in alive_set]
        preds: dict[str, set[str]] = {i: set() for i in alive}
        for rid, p in self.plans.items():                     # SEQ: the robot's own order
            chain = [s.id for s in p.steps if s.id in alive_set]
            for x, y in zip(chain, chain[1:]):
                preds[y].add(x)
        def bridged(d: str, seen: set) -> set[str]:
            """Live predecessors of a dropped (bridged) step."""
            out = set()
            for p in self.deps(d):
                if p in seen:
                    continue
                seen.add(p)
                c = self.covered(p, removed)
                if c and c in alive_set:
                    out.add(c)
                elif p in removed and removed[p].bridge:
                    out |= bridged(p, seen)
            return out

        for i in alive:                                       # after + enabling requests
            for d in self.deps(i):
                if d in removed and removed[d].bridge and not removed[d].covered_by:
                    preds[i] |= bridged(d, {d}) - {i, self.support_main.get(i)}
                    continue
                c = self.covered(d, removed)
                if c and c in alive_set and c != i and c != self.handover_main.get(i) \
                        and (c != self.support_main.get(i) or d == c):   # (nor a code-made step for its own step)
                    preds[i].add(c)       # (a hand-over step never waits for the carrying it starts)
        for b, a in orders or []:                             # ORDER edges
            b2, a2 = self.covered(b, removed), self.covered(a, removed)
            if b2 in alive_set and a2 in alive_set and b2 != a2:
                preds[a2].add(b2)
        live_batches = [[i for i in b if i in alive_set] for b in batches or []]
        live_batches = [b for b in live_batches if len(b) >= 2]
        trips = self.trips(alive_set, selection)
        trip_batches = self.trip_batches(trips)
        handovers = {q: self.handover[a] for q, a in pairs if self.handover.get(a) in alive_set}
        handovers.update({p: self.handover[a] for a, p in self.proposal_pass.items()
                          if a in alive_set and p in alive_set and self.handover[a] in alive_set})
        # a hand-over pair is scheduled as (requester PASS, helper RECEIVE); the helper carries after it
        groups = [[q, handovers.get(q, a)] for q, a in pairs] + live_batches
        groups += [[p, handovers[p]] for p in self.proposal_pass.values() if p in handovers]
        if trip_batches and _has_cycle(group_nodes(alive, groups + trip_batches), preds):
            trips = {r: [[j] for t in ts for j in t] for r, ts in trips.items()}     # every help on its own
            trip_batches = []
        groups += trip_batches
        live_batches += trip_batches
        nodes = group_nodes(alive, groups)
        auto = []                                             # hand-over orders (structure only)
        if not _has_cycle(nodes, preds):
            for b, a, why in self.handover_candidates(alive_set, self.deliveries(selection, adopted, alive_set)):
                if b == a or b in preds[a] or nodes[b] == nodes[a]:
                    continue
                preds[a].add(b)
                if _has_cycle(nodes, preds):      # never let an automatic order create a cycle
                    preds[a].discard(b)
                else:
                    auto.append({"before": b, "after": a, "why": why})
            # a helper finishes one trip (walk, hand-over, carry, put down) before it walks to the next
            for ts in trips.values():
                for prev, nxt in zip(ts, ts[1:]):
                    b, a = prev[-1]["steps"][-1], nxt[0]["steps"][0]
                    if b in preds[a] or nodes[b] == nodes[a]:
                        continue
                    preds[a].add(b)
                    if _has_cycle(nodes, preds):
                        preds[a].discard(b)
                    else:
                        auto.append({"before": b, "after": a, "why": "one help at a time"})
        times = schedule(alive, preds, groups, self.prio, lambda i: self.steps[i].robot)
        return Scenario(alive, removed, times, pairs, auto_orders=auto, batches=live_batches, handovers=handovers)

    def trips(self, alive_set: set[str], selection: dict[str, str | None]) -> dict[str, list[list[dict]]]:
        """A helper's jobs (one Stage 3 step with its code-made steps) in order, joined into trips.
        Carrying jobs that follow each other, start in the same room from the same robot (or from
        places in that room), end in the same room and need two hands at most are ONE trip: the
        helper walks once, takes everything, carries it and puts it down."""
        jobs: dict[str, dict] = {}
        for sid, main in self.support_main.items():
            if sid in alive_set and main in alive_set:
                jobs.setdefault(main, {"main": main})[sid[len(main):]] = sid
        out: dict[str, list[list[dict]]] = {}
        for main in sorted(jobs, key=lambda i: self.prio[i]):
            j, a = jobs[main], self.steps[main]
            h = self.handover.get(main)
            if h in alive_set:
                j["h"] = h
                q = self.proposal_pass.get(main) or a.answers
                if q in alive_set and (main in self.proposal_pass or selection.get(q) == main):
                    j["giver"] = q
            elif a.answers in alive_set and selection.get(a.answers) == main:
                j["ask"] = a.answers
            j["steps"] = sorted([v for k, v in j.items() if k in ("main", "m", "k", "d", "h")], key=lambda i: self.prio[i])
            take = j.get("h") or j.get("k")
            j["key"] = (self.steps[take].room, self.steps[take].target, a.room) if take and "d" in j else None
            ts = out.setdefault(a.robot, [])
            n = sum(len(self.steps[x["main"]].keys) for x in ts[-1]) if ts else 0
            if ts and j["key"] and ts[-1][-1]["key"] == j["key"] and n + len(a.keys) <= MAX_OBJECTS_IN_HANDS:
                ts[-1].append(j)
            else:
                ts.append([j])
        return out

    def trip_batches(self, trips: dict[str, list[list[dict]]]) -> list[list[str]]:
        """Steps of one trip that happen together (same t, one sentence)."""
        out = []
        for ts in trips.values():
            for trip in ts:
                if len(trip) < 2:
                    continue
                for part in ("m", "h", "giver", "ask", "main"):
                    out.append([j[part] for j in trip if part in j])
                for part in ("k", "d"):                      # taken from / put down at the same spot
                    spots: dict = {}
                    for j in trip:
                        if part in j:
                            spots.setdefault(self.steps[j[part]].place, []).append(j[part])
                    out += list(spots.values())
        return [b for b in out if len(b) >= 2]

    def default_selection(self) -> dict[str, str | None]:
        """Default choice: help is spread over the robots that offered it, one trip at a time.
        A carrying request that fits into the trip of the request just before it (same requester,
        same start and end room, two objects at most together) goes to the same robot; otherwise the
        candidate whose robot has the fewest trips so far (the lowest robot number among equals).
        None if there is no candidate."""
        out, load, last = {}, {}, None        # last = (trip key, robot, objects in that trip)
        for q in self.ordered_ids():
            if q not in self.candidates:
                continue
            st, cs = self.steps[q], self.candidates[q]
            if not cs:
                out[q] = None
                continue
            key = (st.robot, st.from_room, st.room) if norm_name(st.verb) in CARRY_VERBS else None
            same = next((c for c in cs if last and key and last[0] == key and c.provider == last[1]
                         and last[2] + len(st.keys) <= MAX_OBJECTS_IN_HANDS), None)
            if same:
                c, last = same, (key, same.provider, last[2] + len(st.keys))
            else:
                c = min(cs, key=lambda c: (load.get(c.provider, 0), robot_number(c.provider), c.answer))
                load[c.provider] = load.get(c.provider, 0) + 1
                last = (key, c.provider, len(st.keys))
            out[q] = c.answer
        return out


def group_nodes(alive: list[str], groups: list[list[str]]) -> dict[str, str]:
    """Step id -> group key. A chosen hand-over pair (two robots) or a batch (one robot) is one group:
    all of its steps run in the same t. Overlapping groups are joined."""
    parent = {i: i for i in alive}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for grp in groups:
        members = [m for m in grp if m in parent]
        for m in members[1:]:
            ra, rb = find(members[0]), find(m)
            if ra != rb:
                parent[rb] = ra
    return {i: find(i) for i in alive}


def _has_cycle(nodes: dict[str, str], preds: dict[str, set[str]]) -> bool:
    """Kahn's algorithm on the graph where each group is one node."""
    groups: dict[str, set[str]] = {}
    for i, n in nodes.items():
        groups.setdefault(n, set()).add(i)
    gpred = {n: {nodes[p] for i in members for p in preds[i] if p in nodes} - {n} for n, members in groups.items()}
    indeg = {n: len(ps) for n, ps in gpred.items()}
    succ: dict[str, list[str]] = {n: [] for n in groups}
    for n, ps in gpred.items():
        for p in ps:
            succ[p].append(n)
    queue = [n for n, d in indeg.items() if d == 0]
    seen = 0
    while queue:
        n = queue.pop()
        seen += 1
        for m in succ[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    return seen != len(groups)


def schedule(alive: list[str], preds: dict[str, set[str]], groups: list[list[str]],
             prio: dict[str, tuple[int, int]], robot_of) -> dict[str, int] | None:
    """List scheduling, one group = one t (a single step, a hand-over pair, or a batch).
    At each t every robot runs at most one group whose predecessors all finished at an earlier t.
    A group runs only when all of its robots are free. Among a robot's ready groups, Stage 2 steps
    come first in their order, then Stage 3 steps. Returns {step id: t}, or None on a cycle."""
    nodes = group_nodes(alive, groups)
    if _has_cycle(nodes, preds):
        return None
    members: dict[str, list[str]] = {}
    for i in alive:
        members.setdefault(nodes[i], []).append(i)
    gpred = {g: {nodes[p] for m in ms for p in preds[m] if p in nodes} - {g} for g, ms in members.items()}
    grobots = {g: {robot_of(m) for m in ms} for g, ms in members.items()}

    def gprio(g, r):
        return min(prio[m] for m in members[g] if robot_of(m) == r)

    done: dict[str, int] = {}
    robots = sorted({robot_of(i) for i in alive}, key=robot_number)
    t = 0
    while len(done) < len(members):
        placed: list[str] = []

        def ready(g: str) -> bool:
            return g not in done and g not in placed and all(p in done and done[p] < t for p in gpred[g])

        def top(r: str) -> list[str]:
            return sorted((g for g in members if r in grobots[g] and ready(g)), key=lambda g: gprio(g, r))

        for strict in (True, False):          # relaxed pass only if the strict pass placed nothing
            busy: set[str] = set()
            for r in robots:
                if r in busy:
                    continue
                for g in top(r):
                    others = grobots[g] - {r}
                    if others & busy:
                        continue
                    if strict and any(top(r2)[:1] != [g] for r2 in others):
                        continue
                    placed.append(g)
                    busy |= grobots[g]
                    break
            if placed:
                break
        if not placed:          # cannot happen without a cycle; guard against an endless loop
            return None
        for g in placed:
            done[g] = t
        t += 1
    return {i: done[nodes[i]] for i in alive}


# ----------------------------------------------------------------------------- 4.2 traversal
def _loc(s: Step) -> str:
    """@room/place; a step that changes room ("move", "bring") is written @start_room->end_room."""
    rooms = f"{s.from_room}->{s.room}" if s.from_room and s.from_room != s.room else s.room
    return f"@{rooms}" + (f"/{s.place}" if s.place else "")


def order_checks(g: PlanGraph) -> list[dict]:
    """Order questions that need meaning: after an object arrives in a room, steps of other robots in
    that room on a DIFFERENT object (same-object steps are ordered automatically). One question per
    (object, room, step), whichever candidate ends up delivering the object."""
    groups: dict[tuple, dict] = {}
    for d in g.deliveries(None):
        key = (tuple(sorted(d["keys"])), d["room"])
        grp = groups.setdefault(key, {"object": d["object"], "room": d["room"], "deliveries": [],
                                      "deliverers": set(), "partners": set(), "pass_recipients": set()})
        grp["deliveries"].append(d["step"])
        grp["deliverers"].add(g.steps[d["step"]].robot)
        if d["partner"]:
            grp["partners"].add(d["partner"])
        if d["kind"] == "pass":
            grp["pass_recipients"].add(d["recipient"])
    checks = []
    for (obj, room), grp in sorted(groups.items()):
        for s in sorted(g.steps.values(), key=lambda x: (robot_number(x.robot), g.prio[x.id])):
            if s.room != room or s.type not in ("LOCAL", "HELP") or s.keys & set(obj):
                continue
            if s.id in grp["deliveries"] or s.robot in grp["pass_recipients"]:
                continue                  # the receiver's own order already handles a PASS
            if s.robot in grp["deliverers"] and len(grp["deliverers"]) == 1:
                continue                  # the only carrier: its own steps are not a question
            if s.origin == "stage3" and s.answers in grp["partners"]:
                continue
            checks.append({"id": f"C{len(checks) + 1}", "object": grp["object"], "room": room,
                           "deliveries": list(grp["deliveries"]), "step": s.id})
    return checks


def batch_candidates(g: PlanGraph) -> list[dict]:
    """Runs of consecutive Stage 2 LOCAL steps of one robot with the same handling verb, room and
    place (picking up / putting down / carrying several objects). Doing them together is a
    scheduling choice: no step is created or changed. Only handling actions (pick up, put down,
    carry, ...) can be done together, and a robot has two hands: a batch holds at most
    MAX_OBJECTS_IN_HANDS objects in all."""
    out = []
    for rid in sorted(g.plans, key=robot_number):
        run: list[Step] = []

        def flush():
            if len(run) >= 2:
                out.append({"id": f"B{len(out) + 1}", "robot": rid, "steps": [x.id for x in run]})

        for s in g.plans[rid].steps:
            key = (s.type, norm_name(s.verb), s.room, s.place)
            ok = s.type == "LOCAL" and norm_name(s.verb) in HANDLING_VERBS
            n_objs = sum(len(x.objects or [x.object]) for x in run) + len(s.objects or [s.object])
            if run and ok and key == (run[0].type, norm_name(run[0].verb), run[0].room, run[0].place) \
                    and n_objs <= MAX_OBJECTS_IN_HANDS:
                run.append(s)
            else:
                flush()
                run = [s] if ok else []
        flush()
    return out


def object_copies(g: PlanGraph) -> list[dict]:
    """The same kind of object that several robots each have in their own room (a laptop on the
    sofa and a laptop on the bedroom desk): different physical objects. Whether the task needs
    every one of them or only one is a question about the task, so it is asked, not decided by code.
    One row per object name: each robot's steps on its own copy, from where to where."""
    chains: dict[str, dict[str, list[str]]] = {}
    for rid, plan in g.plans.items():
        has = {norm_name(x) for x in getattr(g.offers.get(rid), "has_items", [])}
        for s in plan.steps:
            for k in s.keys:
                if k in has:
                    chains.setdefault(k, {}).setdefault(rid, []).append(s.id)
    out = []
    for k, by in sorted(chains.items()):
        by = {r: ids for r, ids in by.items() if g.steps[ids[0]].type != "RECEIVE"}
        if len(by) < 2:
            continue
        rows = []
        for rid in sorted(by, key=robot_number):
            first, last = g.steps[by[rid][0]], g.steps[by[rid][-1]]
            rows.append({"robot": rid, "steps": by[rid],
                         "from": f"{first.from_room or first.room}/{g._place_of(rid, [k]) or first.place}",
                         "to": f"{last.room}/{last.place}"})
        out.append({"id": f"K{len(out) + 1}", "object": k, "chains": rows})
    return out


def traverse(g: PlanGraph, stage3_no: dict[str, list[dict]]) -> dict:
    """Everything 4.2 computes. Returned as data (kept in the result) and as summary text."""
    base = g.default_selection()
    default = g.scenario(base)
    info = {"requests": {}, "duplicates": [], "conflicts": [], "default": default, "proposals": {},
            "order_checks": order_checks(g)}
    for pid in g.proposals:
        sc = g.scenario(base, adopted={pid})
        info["proposals"][pid] = {"cycle": sc.cycle, "makespan": sc.makespan}
    info["batches"] = batch_candidates(g)
    info["copies"] = object_copies(g)
    for b in info["batches"]:
        sc = g.scenario(base, batches=[b["steps"]])
        b.update(cycle=sc.cycle, makespan=sc.makespan)
    by_room: dict[str, list[Step]] = {}
    for q in g.requests.values():
        by_room.setdefault(q.room, []).append(q)
    info["held"] = held_at_end(g, default)
    info["over_hands"] = hands_over_limit(g, default)
    info["match_candidates"] = match_candidates(g, default)
    info["overlap"] = [{"room": room, "requests": [q.id for q in qs]} for room, qs in sorted(by_room.items())
                       if len({q.robot for q in qs}) >= 2]

    for qid, q in g.requests.items():
        unmet = g.scenario({**base, qid: None})
        lost = [i for i, r in unmet.removed.items()
                if r.root == qid and i != qid and g.steps[i].origin == "plan"]
        cands = []
        for c in g.candidates[qid]:
            sc = g.scenario({**base, qid: c.answer})
            cands.append({"candidate": c.answer, "provider": c.provider, "targeted": c.targeted,
                          "cycle": sc.cycle, "makespan": sc.makespan,
                          "load": sum(1 for i in sc.alive if g.steps[i].robot == c.provider),
                          "reason": c.reason})
        info["requests"][qid] = {"lost_if_unmet": lost, "candidates": cands, "makespan_unmet": unmet.makespan,
                                 "stage3_no": stage3_no.get(qid, [])}

    # possible duplicates: same (verb, object) in Stage 2 work of different robots,
    # and several robots asking for the same object
    groups: dict[tuple, list[Step]] = {}
    for s in g.steps.values():
        if not s.keys:        # a "move" step: every robot walks for itself, never a duplicate
            continue
        if (s.origin == "plan" and s.type in ("LOCAL", "ASK_HELP")) or s.proposal:
            groups.setdefault((norm_name(s.verb), tuple(sorted(s.keys))), []).append(s)
    for key, ss in sorted(groups.items()):
        if len({s.robot for s in ss}) >= 2:
            info["duplicates"].append({"kind": "steps", "steps": [s.id for s in ss],
                                       "text": " | ".join(f"{s.id} ({s.verb} {s.object})" for s in ss)})
    # steps on different physical objects are asked about in "copies", not listed as duplicates
    copy_sets = [{i for ch in c["chains"] for i in ch["steps"]} for c in info["copies"]]
    info["duplicates"] = [d for d in info["duplicates"] if not any(set(d["steps"]) <= cs for cs in copy_sets)]
    # a robot's own Stage 2 step that does the same work as its own Stage 3 answer
    for s in g.steps.values():
        if s.origin != "stage3" or s.type != "HELP" or s.proposal:
            continue
        for o in g.plans[s.robot].steps:
            if o.type == "LOCAL" and norm_name(o.verb) == norm_name(s.verb) and o.keys & s.keys:
                info["duplicates"].append({"kind": "own", "steps": [o.id, s.id],
                                           "text": f"{o.id} ({o.verb} {o.object}) | {s.id} ({s.verb} {s.object},"
                                                   f" answer to {s.answers}) - same robot, same work"})
    req_groups: dict[str, list[Step]] = {}
    for q in g.requests.values():
        for k in q.keys:
            req_groups.setdefault(k, []).append(q)
    for key, qs in sorted(req_groups.items()):
        if len({q.robot for q in qs}) >= 2:
            info["duplicates"].append({"kind": "requests", "steps": [q.id for q in qs],
                                       "text": "requests " + " | ".join(f"{q.id} ({q.type} {q.object})" for q in qs)})

    # conflicts: one robot offering the same object to several requests
    passes: dict[tuple, list[Step]] = {}
    for s in g.steps.values():
        if s.type == "PASS":
            for k in s.keys:
                passes.setdefault((s.robot, k), []).append(s)
    for (rid, obj), ss in sorted(passes.items()):
        if len(ss) >= 2:
            info["conflicts"].append(f"object given twice: {' and '.join(s.id for s in ss)} "
                                     f"all give {ss[0].object}")
    # conflicts: the same object carried or given by several steps (default choices + every proposal)
    alive = set(default.alive) | set(g.proposals)
    by_obj: dict[str, list[dict]] = {}
    for d in g.deliveries(base, set(g.proposals), alive):
        for k in d["keys"]:
            by_obj.setdefault(k, []).append(d)
    seen = set()
    for k, ds in sorted(by_obj.items()):
        ids = tuple(sorted({d["step"] for d in ds}))
        if len(ids) < 2 or ids in seen:
            continue
        seen.add(ids)
        def what(d):
            st = g.steps[d["step"]]
            how = "proposal" if d["kind"] == "proposal" else f"answers {d['partner']}"
            return f"{st.id} ({st.robot} {st.verb} {st.object} @{d['room']}, {how})"
        info["conflicts"].append(f"{human(k)} moved more than once (keep one): " + "; ".join(what(d) for d in ds))
    info["conflicts"].append("cycle: " + ("yes, with the default choices" if default.cycle else "none"))
    return info


def summary_text(g: PlanGraph, info: dict) -> str:
    """Graph summary for the Graph LLM (spec appendix D)."""
    cfg = g.cfg
    out = ["ROBOTS"]
    out += [f"{r.id} | {r.room} | {r.mobility_tag} | {r.capability}" for r in cfg.robots]

    out += ["", "STEPS (in each robot's order; * = answer added in Stage 3; @a->b = the step starts in room a"
                " and ends in room b)"]
    for r in cfg.robots:
        p = g.plans[r.id]
        out.append(f"{r.id} goals: " + ("; ".join(f"[{i}] {x}" for i, x in enumerate(p.goals)) or "(none)"))
        for s in p.steps:
            extra = []
            if s.target:
                extra.append(f"target {s.target}")
            if s.enables:
                extra.append(f"enables {s.enables}")
            if s.after:
                extra.append("after " + ", ".join(s.after))
            if s.serves is not None:
                extra.append(f"goal {s.serves}")
            out.append(f"  {s.id} {s.type} {s.verb} {s.object} {_loc(s)}" + (f" ({'; '.join(extra)})" if extra else ""))
            for fl in s.flags:
                out.append(f"    ! {fl}")
        for s in p.answers:
            if s.proposal:
                continue
            extra = [f"answers {s.answers}"] + (["after " + ", ".join(s.after)] if s.after else [])
            out.append(f"  {s.id}* {s.type} {s.verb} {s.object} -> {s.target} {_loc(s)} ({'; '.join(extra)})")
        if not p.all_steps():
            out.append("  (no steps)")

    out += ["", "REQUESTS"]
    if not g.requests:
        out.append("(none)")
    for qid in g.ordered_ids():
        if qid not in g.requests:
            continue
        q, d = g.requests[qid], info["requests"][qid]
        lost = ", ".join(d["lost_if_unmet"]) or "-"
        out.append(f"{q.id} {q.type} {q.verb} {q.object} {_loc(q)} | from {q.robot} | "
                   f"target {q.target or '-'} | if unmet, also lost: {lost}"
                   + (f" | makespan if left unmet: {d['makespan_unmet']}" if d["candidates"] and d.get("makespan_unmet") is not None else ""))
        if not d["candidates"]:
            out.append("  (no candidates)")
        for c in d["candidates"]:
            ms = "-" if c["makespan"] is None else c["makespan"]
            out.append(f"  - {c['candidate']} by {c['provider']} | {'targeted' if c['targeted'] else 'untargeted'} | "
                       f"cycle: {'yes' if c['cycle'] else 'no'} | makespan if chosen: {ms} | "
                       f"{c['provider']} load: {c['load']} steps | \"{c['reason']}\"")
        if d["stage3_no"]:
            out.append("  Stage 3 NO: " + "; ".join(f"{n['robot']} \"{n['reason']}\"" for n in d["stage3_no"]))

    base = g.default_selection()
    dl = g.cfg.deadline_min
    verdict = lambda m: "" if not dl or m is None else (" (in time)" if m <= dl else f" (LATE: {m - dl} after the deadline)")
    if any(base.values()):
        dflt0: Scenario = info["default"]
        out += ["", "DEFAULT CHOICES (requests spread over the robots that offered help): "
                + ", ".join(f"{q} -> {a} ({g.steps[a].robot})" for q, a in base.items() if a)
                + (f" | makespan {dflt0.makespan}{verdict(dflt0.makespan)}" if not dflt0.cycle else "")]
        for rid in sorted({c.provider for cs in g.candidates.values() for c in cs}, key=robot_number):
            one = {q: next((c.answer for c in g.candidates[q] if c.provider == rid), a) for q, a in base.items()}
            if one != base:
                sc = g.scenario(one)
                out.append(f"  if every request it answered goes to {rid}: makespan "
                           + ("- (cycle)" if sc.cycle else f"{sc.makespan}{verdict(sc.makespan)}"))
    out += ["", "PROPOSALS (+ = proposed without a request; adopt or not)"]
    if not g.proposals:
        out.append("(none)")
    for pid, s in g.proposals.items():
        d = info["proposals"][pid]
        goal = (f"goal {s.for_goal} \"{g.plans[s.target].goals[s.for_goal]}\""
                if s.for_goal is not None else "goal -")
        after = f" | after {', '.join(s.after)}" if s.after else ""
        ms = "-" if d["makespan"] is None else d["makespan"]
        out.append(f"+ {pid} by {s.robot}: {s.verb} {s.object} {_loc(s)} | for {s.target} {goal}{after} | "
                   f"cycle: {'yes' if d['cycle'] else 'no'} | makespan if adopted: {ms} | \"{s.reason}\"")

    out += ["", "BATCH CANDIDATES (answer every one: true = this robot does these steps together in one time"
            " step, false = keep them separate)"]
    if not info["batches"]:
        out.append("(none)")
    for b in info["batches"]:
        ss = [g.steps[i] for i in b["steps"]]
        ms = "-" if b["makespan"] is None else b["makespan"]
        out.append(f"{b['id']}: {', '.join(b['steps'])} ({b['robot']} {ss[0].verb} "
                   f"{' / '.join(x.object for x in ss)} {_loc(ss[0])}) | cycle: {'yes' if b['cycle'] else 'no'}"
                   f" | makespan if batched: {ms}")

    out += ["", "MATCH CANDIDATES (requests nobody answered; these steps may already do the same work, even"
            " when the object names differ, e.g. \"snacks\" and the bread being carried; use match when they do)"]
    for qid, sids in info["match_candidates"].items():
        q = g.steps[qid]
        cands = "; ".join(f"{i} ({g.steps[i].robot} {g.steps[i].type} {g.steps[i].verb} {g.steps[i].object}"
                          f" {_loc(g.steps[i])})" for i in sids)
        out.append(f"- {qid} ({q.robot} {q.type} {q.verb} {q.object} {_loc(q)}): {cands}")
    if not info["match_candidates"]:
        out.append("(none)")

    out += ["", "HANDS OVER THE LIMIT (a robot holds more than two objects at once in the default plan)"]
    out += [f"- {h['robot']} holds {len(h['objects'])} objects at t={h['t']}: {', '.join(human(o) for o in h['objects'])}"
            for h in info["over_hands"]] or ["(none)"]

    out += ["", "OBJECTS STILL HELD AT THE END (a robot picks them up and never puts them down, carries"
            " them or gives them away; drop the pick-up step if it is not needed)"]
    out += [f"- {h['robot']} still holds {', '.join(human(o) for o in h['objects'])} (picked up in {h['step']})"
            for h in info["held"]] or ["(none)"]

    out += ["", "SEVERAL ROBOTS ASKING FOR HELP IN THE SAME ROOM (check that the collaborations do not"
            " overlap; drop what is not needed)"]
    out += [f"- {o['room']}: " + "; ".join(f"{q} ({g.steps[q].robot} {g.steps[q].type} {g.steps[q].verb} "
                                           f"{g.steps[q].object})" for q in o["requests"])
            for o in info["overlap"]] or ["(none)"]

    out += ["", "SAME KIND OF OBJECT IN DIFFERENT PLACES (different physical objects, each robot handles its own."
            " Read the TASK and answer every one: need = \"all\" when the task needs every one of them,"
            " \"one\" when one is enough; then keep = the robot whose object stays)"]
    for c in info.get("copies", []):
        out.append(f"{c['id']}: {human(c['object'])} | " + " | ".join(
            f"{ch['robot']}: {ch['from']} -> {ch['to']} ({', '.join(ch['steps'])})" for ch in c["chains"]))
    if not info.get("copies"):
        out.append("(none)")

    out += ["", "POSSIBLE DUPLICATES"]
    out += [f"D{i}: {d['text']}" for i, d in enumerate(info["duplicates"], 1)] or ["(none)"]

    out += ["", "ORDER CHECKS (answer every one: \"first\" = the delivery must finish before the step,"
            " \"independent\" = no order needed)"]
    if not info["order_checks"]:
        out.append("(none)")
    for c in info["order_checks"]:
        st = g.steps[c["step"]]
        out.append(f"{c['id']}: {c['object']} arrives in {c['room']} (by {' / '.join(c['deliveries'])}) ? "
                   f"{st.id} ({st.robot} {st.type} {st.verb} {st.object} {_loc(st)})")

    out += ["", "CONFLICTS"]
    out += [f"- {c}" for c in info["conflicts"]]

    dflt: Scenario = info["default"]
    out += ["", "DEFAULT SCHEDULE (default choices, no merges)"]
    if dflt.cycle:
        out.append("cycle: no schedule")
    else:
        ends = []
        for r in cfg.robots:
            ts = [t for i, t in dflt.times.items() if g.steps[i].robot == r.id]
            ends.append(f"{r.id} ends t={max(ts)}" if ts else f"{r.id} no steps")
        out.append(f"makespan {dflt.makespan} | " + " | ".join(ends))
    return "\n".join(out)
