"""Stage 1 - Offer.

Each robot looks at its own images (and the list of objects it cannot see) and declares what it can
contribute, what it needs from others and which objects it holds. One LLM call per robot, in parallel.
room / mobile / capability are filled by code, never by the LLM. Nothing the robot writes is removed.
"""
from __future__ import annotations

import asyncio
import re

from core import SETTINGS, EventLog, Offer, Robot, TaskConfig
from llm import BaseLLM, prompt

def hidden_text(robot: Robot) -> str:
    lines = [ln.strip() for ln in (robot.hidden_info or "").splitlines() if ln.strip()]
    return "\n".join(f"  - {ln}" for ln in lines) if lines else "  (none)"


def robot_header(robot: Robot) -> str:
    return f"{robot.id} | {robot.room} | {robot.mobility_tag} | {robot.capability}"


def _list(items: list[str]) -> str:
    return "; ".join(items) if items else "(none)"


def offer_block(offer: Offer, robot: Robot, with_reasoning: bool = False, public_only: bool = False) -> str:
    """Offer text used in Stage 2 and 3 prompts. public_only: header line only (ablation no-offer)."""
    lines = [robot_header(robot)]
    if public_only:
        return lines[0]
    lines += [f"  can_do: {_list(offer.can_do)}",
              f"  need_from_others: {_list(offer.need_from_others)}",
              f"  has_items (object @ where it is): {_list(items_text(offer))}"]
    if with_reasoning:
        lines.append(f"  reasoning: {offer.reasoning or '(none)'}")
    return "\n".join(lines)


def items_text(offer: Offer) -> list[str]:
    """has_items with the place of each object: "laptop @ desk". An object without a place is
    written alone."""
    return [(f"{h} @ {offer.item_places[h]}" if offer.item_places.get(h) else h)
            + (" (OUT OF REACH of this robot)" if h in offer.out_of_reach else "") for h in offer.has_items]


def _clean_entries(raw, field: str, robot: str, log: EventLog) -> list[str]:
    """Every entry is kept as written (only spacing is normalized). Offer entries are shown to the
    other stages as text; nothing is removed here."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        text = " ".join(str(e).split())
        if text:
            out.append(text)
    return out


def _clean_items(raw, robot: str, log: EventLog) -> tuple[list[str], dict[str, str], list[str]]:
    """has_items -> (object names, name -> place). An entry is {"item": ..., "place": ...}; a plain
    name ("laptop", "laptop @ desk", "laptop (desk)") is also read. Every object is kept; one
    written without a place is kept too and noted in the log."""
    items, places, far = [], {}, []
    for e in raw if isinstance(raw, list) else []:
        reach = True
        if isinstance(e, dict):
            reach = e.get("reach") not in (False, "false", "False", "no", 0)
            name = e.get("item") or e.get("object") or e.get("name") or ""
            place = e.get("place") or e.get("location") or ""
        else:
            m = re.match(r"^(.*?)\s*(?:@\s*(.+)|\((.+)\))\s*$", str(e))
            name, place = (m.group(1), m.group(2) or m.group(3)) if m else (str(e), "")
        name, place = " ".join(str(name).split()), " ".join(str(place).split())
        if not name or name in items:
            continue
        items.append(name)
        if not reach:
            far.append(name)
        if place and place.lower() not in ("null", "none", "unknown"):
            places[name] = place
        else:
            log.add("stage1", "item_without_place", robot=robot, item=name)
    return items, places, far


async def make_offer(cfg: TaskConfig, robot: Robot, llm: BaseLLM, log: EventLog) -> Offer:
    others = "\n".join(robot_header(r) for r in cfg.robots if r.id != robot.id) or "(none)"
    system = prompt("offer_system", agent=robot.id, room=robot.room, mobility=robot.mobility,
                    capability=robot.capability, other_robots=others,
                    can_do_max=SETTINGS["can_do_max"], need_max=SETTINGS["need_max"])
    user = prompt("offer_user", task=cfg.task, main_room=cfg.main_room_line, instruction=hidden_text(robot), n_img=len(robot.images))
    out = await llm.complete(system, user, key=f"offer:{robot.id}", images=robot.images)
    offer = Offer(robot.id, robot.room, robot.mobile, robot.capability)
    if out is None:
        log.add("stage1", "invalid_json", robot=robot.id, detail="empty offer used")
        return offer
    offer.can_do = _clean_entries(out.get("can_do"), "can_do", robot.id, log)
    offer.need_from_others = _clean_entries(out.get("need_from_others"), "need_from_others", robot.id, log)
    offer.has_items, offer.item_places, far = _clean_items(out.get("has_items"), robot.id, log)
    offer.out_of_reach = [] if robot.mobile else far      # only a fixed robot has a reach limit
    for name in offer.out_of_reach:
        log.add("stage1", "item_out_of_reach", robot=robot.id, item=name, place=offer.item_places.get(name))
    offer.reasoning = str(out.get("reasoning") or "")
    return offer


async def run_stage1(cfg: TaskConfig, llm: BaseLLM, log: EventLog) -> dict[str, Offer]:
    offers = await asyncio.gather(*(make_offer(cfg, r, llm, log) for r in cfg.robots))
    return {o.robot: o for o in offers}
