"""Joint Plan text (template only, no LLM), Provenance and metrics."""
from __future__ import annotations

import os
import re
from dataclasses import replace
import sys

from core import Step, TaskConfig, human, norm_name, robot_number

_EXP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "experiment")
if _EXP not in sys.path:
    sys.path.insert(0, _EXP)
from joint_plan_format import render as render_joint_plan  # noqa: E402


def _the(x) -> str:
    return f"the {human(x)}"


def _objs(s: Step) -> str:
    """'the laptop', 'the laptop and the pen', 'the laptop, the notebook and the pen'."""
    items = [_the(o) for o in (s.objects or [s.object]) if str(o or "").strip()]
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _phrase(s: Step) -> str:
    """Verb + objects as one command. When the verb already names its single object
    ("check floor" + floor, "place bread on plate" + bread), the object is written once, in place."""
    verb = human(s.verb)
    objs = [o for o in (s.objects or [s.object]) if str(o or "").strip()]
    if len(objs) == 1:
        o = human(objs[0])
        m = re.search(r"\b" + re.escape(o) + r"\b", verb, re.I)
        if m:
            lead = verb[:m.start()]
            art = "" if lead.lower().rstrip().endswith(("the", "a", "an")) else "the "
            return (lead + art + verb[m.start():]).strip()
    return f"{verb} {_objs(s)}".strip()


PLACE_PREPS = ("away", "near", "next", "under", "inside", "into", "onto", "on", "in", "behind", "beside",
               "above", "below", "by", "to", "from", "around", "between", "against", "off", "out")


AT_PLACES = {"sink", "stove", "washing_machine"}      # you work "at" these, not "on" them


def _place(place: str, cfg: TaskConfig) -> tuple[str, bool]:
    """Place phrase and whether it already names the room. "coffee_table" -> " on the coffee table";
    "away_from_table" -> " away from table"; a room name ("living_room") -> " in the living room"."""
    p = norm_name(place)
    if p in cfg.rooms:
        return f" in {_the(p)}", True
    if p in AT_PLACES:
        return f" at {_the(p)}", False
    if p.split("_")[0] in PLACE_PREPS:
        return " " + human(p), False
    return f" on {_the(p)}", False


def _cap(x: str) -> str:
    return x[:1].upper() + x[1:]


def step_sentence(s: Step, cfg: TaskConfig, partner: dict[str, str]) -> str:
    verb = _cap(human(s.verb))
    other = partner.get(s.id)
    if s.type == "PASS":
        return f"Give {_objs(s)} to {s.target}."
    if s.type == "RECEIVE":
        return f"Receive {_objs(s)} from {other}."
    to_room = s.verb == "bring"          # "bring": room is the destination
    if s.type == "ASK_HELP":
        dest = f" to {_the(s.room)}" if to_room else ""
        return f"Ask {other} to {_phrase(s)}{dest}."
    if s.type == "HELP":
        where = f"to {_the(s.room)}" if to_room else f"in {_the(s.room)}"
        return f"{_cap(_phrase(s))} for {s.target} {where}."
    objs = _objs(s)
    if not objs and verb.lower().endswith(" to"):      # e.g. "move to" with no object: the room is the goal
        return f"{verb} {_the(s.place or s.room)}" + (f" in {_the(s.room)}" if s.place else "") + "."
    text = _cap(_phrase(s))
    named_room = False
    if s.place:
        ptxt, named_room = _place(s.place, cfg)
        text += ptxt
    if to_room:
        text += f" to {_the(s.room)}"
    elif s.room != cfg.robot(s.robot).room and not named_room:
        text += f" in {_the(s.room)}"
    return text + "."


def joint_plan(cfg: TaskConfig, result: dict) -> tuple[str, list[dict]]:
    g, sc = result["graph"], result["scenario"]
    partner = {}
    for q, a in sc.pairs:
        partner[q] = g.steps[a].robot      # requester's sentence names the provider
        partner[a] = g.steps[q].robot
    for q, r in sc.handovers.items():
        partner[r] = g.steps[q].robot
    batch_of = {i: b for b in sc.batches for i in b}
    rows = []
    for sid, t in sorted(sc.times.items(), key=lambda x: (x[1], robot_number(g.steps[x[0]].robot))):
        s = g.steps[sid]
        if s.type == "LOCAL" and sid in partner:     # matched by the Graph LLM to another robot's request
            s = replace(s, type="HELP", target=partner[sid])
        if sid in sc.handovers:          # the holder hands its objects to the helper (same t, same room)
            s = replace(s, type="PASS", target=g.steps[sc.handovers[sid]].robot, room=cfg.robot(s.robot).room)
        if sid in batch_of:              # one robot does the same action on several objects in one t
            b = batch_of[sid]
            if sid != b[0]:
                continue
            objects = [o for i in b for o in (g.steps[i].objects or [g.steps[i].object])]
            s = replace(s, object=", ".join(objects), objects=objects)
            rows.append({"t": t, "robot": s.robot, "tag": s.type, "text": step_sentence(s, cfg, partner),
                         "id": sid, "batch": b})
            continue
        rows.append({"t": t, "robot": s.robot, "tag": s.type, "text": step_sentence(s, cfg, partner), "id": sid})
    rows = _giver_before_taker(rows, sc)
    return render_joint_plan(rows), rows


def provenance(result: dict) -> str:
    out = ["### Provenance", "", "#### Collaborations"]
    if not result["collaborations"]:
        out.append("(none)")
    for c in result["collaborations"]:
        cands = ", ".join(f"{x['answer']} by {x['robot']}" + (" (targeted)" if x["targeted"] else "")
                          for x in c["candidates"]) or "none"
        out.append(f"- {c['request']} {c['type']} {c['verb']} {c['object']} from {c['requester']}"
                   f" (target {c['target'] or '-'}): candidates {cands}; selected {c['selected'] or 'none'}"
                   f" [{c['decided_by']}] {c['reason']}".rstrip()
                   + (f" (merged into {c['merged_into']})" if c.get("merged_into") else ""))
        for n in c["stage3_no"]:
            out.append(f"    Stage 3 NO: {n['robot']} \"{n['reason']}\"")
    out += ["", "#### Proposals (without a request)"]
    out += [f"- {x['proposal']} by {x['robot']} for {x['for']} goal {x['goal'] if x['goal'] is not None else '-'}:"
            f" {x['text']} -> {'adopted' if x['adopted'] else 'not adopted'} [{x['decided_by']}] {x['reason']}".rstrip()
            for x in result["proposals"]] or ["(none)"]
    out += ["", "#### Order checks"]
    out += [f"- {c['id']}: {c['object']} arrives in {c['room']} before {c['step']}? {c['answer'] or '-'} ({c['status']})"
            + (f" {c['reason']}" if c["reason"] else "") for c in result["order_checks"]] or ["(none)"]
    out += ["", "#### Hand-over orders added by code"]
    out += [f"- {o['before']} before {o['after']}: {o['why']}" for o in result["auto_orders"]] or ["(none)"]
    out += ["", "#### Batches (same action on several objects in one time step)"]
    out += [f"- {b['batch']} {b['robot']} {', '.join(b['steps'])}: "
            + (f"together {', '.join(b['batched'])}" if b["batched"] else b["status"])
            + (f" {b['reason']}" if b["reason"] else "") for b in result["batches"]] or ["(none)"]
    out += ["", "#### Candidates not selected"]
    out += [f"- {x['step']} ({x['robot']}) {x['text']}" for x in result["not_selected"]] or ["(none)"]
    out += ["", "#### Dropped"]
    out += [f"- {x['step']} ({x['robot']}) {x['text']}: {x['why']}"
            + (f" (covered by {x['covered_by']})" if x["covered_by"] else "")
            + (f" - {x['reason']}" if x["reason"] else "") for x in result["dropped"]] or ["(none)"]
    out += ["", "#### Unresolved"]
    rows = []
    for u in result["unresolved"]:
        if u["kind"] == "rejected_op":
            rows.append(f"- rejected {u['op']} {u['input']}: {u['why']}")
        elif u["kind"] == "order_check":
            rows.append(f"- order check {u['check']} not answered")
        elif u["kind"] == "hands":
            rows.append(f"- {u['robot']} {u['why']}: {', '.join(u['objects'])}")
        elif u["kind"] == "held":
            rows.append(f"- {u['robot']} still holds {', '.join(u['objects'])} at the end (picked up in {u['step']})")
        elif u["kind"] == "capability":
            rows.append(f"- {u['step']} breaks its robot's capability but was kept: {u['why']}")
        elif u["kind"] == "batch":
            rows.append(f"- batch {u['batch']} not answered")
        elif u["kind"] in ("duplicate", "no_source", "deadline"):
            rows.append(f"- [{u['kind']}] {u['why']}")
        else:
            rows.append(f"- {u['request']} not met: {u['why']}")
    out += rows or ["(none)"]
    out += ["", "#### Uncovered goals"]
    out += [f"- {u['robot']} goal {u['goal']} \"{u['text']}\": {u['cause']}" for u in result["uncovered"]] or ["(none)"]
    return "\n".join(out)


def metrics(cfg: TaskConfig, result: dict, decisions: list[dict], usage: dict, stage_times: dict) -> dict:
    g, sc = result["graph"], result["scenario"]
    per_robot = {r.id: sum(1 for i in sc.alive if g.steps[i].robot == r.id) for r in cfg.robots}
    by = [c["decided_by"] for c in result["collaborations"]]
    return {
        **usage,
        "stage_time_sec": stage_times,
        "makespan": sc.makespan,
        "steps_per_robot": per_robot,
        "n_requests": len(result["collaborations"]),
        "n_collaborations": sum(1 for c in result["collaborations"] if c["selected"]),
        "graph_llm_ops_applied": sum(1 for a in result["applied_ops"] if a.get("by", "graph_llm") == "graph_llm"),
        "graph_llm_ops_rejected": len(result["rejected_ops"]),
        "selected_by_graph_llm": by.count("graph_llm"),
        "selected_by_rule_default": by.count("rule_default"),
        "selected_by_rules_only": by.count("rule_ablation"),
        "unresolved_requests": sum(1 for c in result["collaborations"] if not c["in_plan"]),
        "stage3_yes": sum(1 for d in decisions if d.get("status") == "accepted"),
        "stage3_no": sum(1 for d in decisions if d.get("status") == "no"),
        "stage3_rejected": sum(1 for d in decisions if d.get("status") == "rejected"),
        "uncovered_goals": len(result["uncovered"]),
        "n_proposals": len(result["proposals"]),
        "proposals_adopted": sum(1 for x in result["proposals"] if x["adopted"]),
        "order_checks": len(result["order_checks"]),
        "order_checks_first": sum(1 for c in result["order_checks"] if c["answer"] == "first" and c["status"] == "applied"),
        "order_checks_unanswered": sum(1 for c in result["order_checks"] if c["status"] == "not answered"),
        "auto_orders": len(result["auto_orders"]),
        "batch_candidates": len(result["batches"]),
        "batches_applied": sum(1 for b in result["batches"] if b["batched"]),
        "batched_steps_saved": sum(len(b["batched"]) - 1 for b in result["batches"] if b["batched"]),
        "stage2_flagged_steps": sum(1 for s in g.steps.values() if s.flags),
        "handovers": len(result["handovers"]),
        "held_at_end": len(result["held"]),
        "over_hands": len(result["over_hands"]),
        "matches": sum(1 for a in result["applied_ops"] if a.get("op") == "match"),
        "repair_found": len(result.get("repair", {}).get("problems", [])),
        "repair_left": len(result.get("problems_left", [])),
        "repair_ops": sum(1 for a in result["applied_ops"] if a.get("round") == "repair"),
        "stage2_rule_checks": 0,
        "stage2_rewrites": 0,
    }


def _giver_before_taker(rows: list[dict], sc) -> list[dict]:
    """Inside one t: a PASS is listed before its RECEIVE, an ASK_HELP before the HELP that answers it.
    Everything else keeps the (t, robot number) order."""
    must_follow = {}                                   # id of the later line -> id of the line it follows
    for q, r in sc.handovers.items():
        must_follow[r] = q
    tag_of = {i: r["tag"] for r in rows for i in (r.get("batch") or [r["id"]])}
    for q, a in sc.pairs:                              # q = the request, a = the answer
        if tag_of.get(q) == "RECEIVE":
            must_follow[q] = a                         # the PASS that answers a RECEIVE comes first
        else:
            must_follow[a] = q                         # the HELP that answers an ASK_HELP comes after it
    out = []
    for t in dict.fromkeys(r["t"] for r in rows):
        group = [r for r in rows if r["t"] == t]
        row_of = {i: r for r in group for i in (r.get("batch") or [r["id"]])}
        for _ in range(len(group)):
            moved = False
            for x in list(group):
                ids = x.get("batch") or [x["id"]]
                leader = next((row_of[must_follow[i]] for i in ids
                               if must_follow.get(i) in row_of and row_of[must_follow[i]] is not x), None)
                if leader is not None and group.index(leader) > group.index(x):
                    group.remove(x)
                    group.insert(group.index(leader) + 1, x)
                    moved = True
            if not moved:
                break
        out += group
    return out
