"""Deterministic fake LLM answers for `--mock` runs (no API key, no cost).

The answers are built from the prompt text so that every code path runs on real tasks:
requests, targeted YES/NO, volunteers (several candidates), "bring" requests from fixed robots,
duplicates and the Graph LLM operations. They are NOT meant to be good plans.
"""
from __future__ import annotations

import re


def _section(text: str, title: str) -> str:
    """Text after `title` up to the next blank-line-separated ALL-CAPS heading."""
    m = re.search(re.escape(title) + r"\s*\n(.*?)(?:\n\n[A-Z][A-Z' ()0-9;=*,.-]+[:\n]|\Z)", text, re.S)
    return m.group(1) if m else ""


def _robot_id(key: str) -> str:
    return key.split(":")[1]


def _fixed(system: str) -> bool:
    return "FIXED IN PLACE" in system


def _offer(key: str, system: str, user: str) -> dict:
    k = _robot_id(key)[1:]
    return {"reasoning": "mock offer",
            "can_do": ["wipe table", f"pick_up cup{k}"],
            "need_from_others": [],
            "has_items": [{"item": f"cup{k}", "place": "table"}]}


def _plan(key: str, system: str, user: str) -> dict:
    me = _robot_id(key)
    others = re.findall(r"^(R\d+) \| (\w+) \| (FIXED|MOBILE) \|", _section(user, "OTHER ROBOTS:"), re.M)
    rooms = [r.strip() for r in re.search(r"ROOMS IN THIS HOME: (.*)", user).group(1).split(",")]
    my_room = re.search(r"in the (\w+) of a home", system).group(1)
    here = {"start_room": my_room, "end_room": my_room}
    steps = [{"type": "LOCAL", "verb": "wipe", "object": "table", **here, "place": "table",
              "target": None, "after": [], "enables": None, "serves": 0}]
    if others:
        giver = others[0][0]
        item = f"cup{giver[1:]}"
        steps.append({"type": "RECEIVE", "verb": "receive", "object": item, **here, "place": "table",
                      "target": giver, "after": [0], "enables": 2, "serves": 0})
        steps.append({"type": "LOCAL", "verb": "put_down", "object": item, **here,
                      "place": "table", "target": None, "after": [1], "enables": None, "serves": 0})
    if _fixed(system):
        dest = next((r for r in rooms if r != my_room), my_room)
        steps.append({"type": "ASK_HELP", "verb": "bring", "object": f"cup{me[1:]}", "start_room": my_room,
                      "end_room": dest, "place": dest, "target": None, "after": [], "enables": None,
                      "serves": 0})
    else:
        steps.append({"type": "ASK_HELP", "verb": "push", "object": "sofa", **here, "place": my_room,
                      "target": others[0][0] if others else None, "after": [], "enables": None,
                      "serves": 0})
        if len(rooms) > 1:          # a mobile robot also walks to another room and back
            away = next(r for r in rooms if r != my_room)
            steps.append({"type": "LOCAL", "verb": "move", "object": None, "start_room": my_room,
                          "end_room": away, "place": away, "target": None, "after": [], "enables": None,
                          "serves": 0})
            steps.append({"type": "LOCAL", "verb": "wipe", "object": "floor", "start_room": away,
                          "end_room": away, "place": away, "target": None, "after": [], "enables": None,
                          "serves": 0})
    return {"goals": ["mock goal"], "steps": steps}


_REQ = re.compile(r"^(R\d+-\d+) \| from (R\d+) \((\w+), (FIXED|MOBILE)\) \| (RECEIVE|ASK_HELP) (\S+) (\S+)", re.M)


def _propose(key: str, system: str, user: str) -> dict:
    fixed = _fixed(system)
    has = re.search(r"has_items[^:]*: (.*)", _section(user, "YOUR OFFER:"))
    has = [h.split("@")[0].strip() for h in has.group(1).split(";")] if has else []
    targeted, volunteer = [], []
    for rid, frm, room, _mob, typ, verb, obj in _REQ.findall(_section(user, "REQUESTS ADDRESSED TO YOU:")):
        if typ == "RECEIVE" and obj in has:
            targeted.append({"request": rid, "decision": "YES", "type": "PASS", "verb": "give",
                             "object": obj, "after": None, "reason": "mock: I have it"})
        elif typ == "ASK_HELP" and not fixed:
            targeted.append({"request": rid, "decision": "YES", "type": "HELP", "verb": verb,
                             "object": obj, "after": 0, "reason": "mock: I can move"})
        else:
            targeted.append({"request": rid, "decision": "NO", "reason": "mock: cannot"})
    for rid, frm, room, _mob, typ, verb, obj in _REQ.findall(_section(user, "OTHER REQUESTS:")):
        if typ == "ASK_HELP" and not fixed:
            volunteer.append({"request": rid, "type": "HELP", "verb": verb, "object": obj,
                              "after": None, "reason": "mock volunteer"})
        elif typ == "RECEIVE" and obj in has:
            volunteer.append({"request": rid, "type": "PASS", "verb": "give", "object": obj,
                              "after": None, "reason": "mock volunteer"})
    propose = []
    if not fixed:
        my_room = re.search(r"in the (\w+) of a home", system).group(1)
        m = re.search(r"^(R\d+) \(\w+, FIXED\) goals:.*\n  (R\d+-\d+) LOCAL \S+ (\S+)",
                      _section(user, "OTHER ROBOTS' GOALS AND STEPS:"), re.M)
        if m:
            propose.append({"for": m.group(1), "goal": 0, "verb": "bring", "object": m.group(3),
                            "room": my_room, "place": "table", "after_step": m.group(2),
                            "reason": "mock proposal"})
    return {"targeted": targeted, "volunteer": volunteer, "propose": propose}


def _graph(key: str, system: str, user: str) -> dict:
    select = []
    for block in re.split(r"\n(?=R\d+-\d+ (?:RECEIVE|ASK_HELP) )", _section(user, "REQUESTS")):
        m = re.match(r"(R\d+-\d+) (RECEIVE|ASK_HELP) ", block)
        if not m:
            continue
        cands = re.findall(r"- (R\d+-\d+) by R\d+ \| \S+ \| cycle: (yes|no) \| makespan if chosen: (\d+|-)", block)
        ok = sorted((int(ms), c) for c, cyc, ms in cands if cyc == "no" and ms != "-")
        select.append({"request": m.group(1), "candidate": ok[0][1] if ok else None,
                       "reason": "mock: smallest makespan" if ok else "mock: no candidate"})
    merge = []
    for line in re.findall(r"^D\d+: (.*)$", _section(user, "POSSIBLE DUPLICATES"), re.M):
        ids = re.findall(r"(R\d+-\d+)", line)
        steps_only = [i for i in ids]
        if len(set(steps_only)) >= 2 and "requests" not in line:
            merge.append({"keep": steps_only[0], "drop": steps_only[1:], "reason": "mock: same work"})
    adopt = [{"proposal": pid, "adopt": cyc == "no", "reason": "mock"}
             for pid, cyc in re.findall(r"^\+ (R\d+-\d+) by .*? cycle: (yes|no)", user, re.M)]
    checks = [{"check": cid, "answer": "first", "reason": "mock"}
              for cid in re.findall(r"^(C\d+): ", user, re.M)]
    batch = [{"batch": bid, "together": cyc == "no", "reason": "mock"}
             for bid, cyc in re.findall(r"^(B\d+): .*\| cycle: (yes|no)", user, re.M)]
    return {"select": select, "adopt": adopt, "merge": merge, "drop": [], "order": [], "order_check": checks,
            "batch": batch}


def default_responder(key: str, system: str, user: str) -> dict:
    kind = key.split(":")[0]
    return {"offer": _offer, "plan": _plan, "propose": _propose, "graph": _graph,
            "repair": lambda *a: {}}[kind](key, system, user)
