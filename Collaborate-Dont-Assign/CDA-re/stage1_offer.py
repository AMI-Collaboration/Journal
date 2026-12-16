"""Stage 1 - Offer.

Each robot looks at its own images (and the list of objects it cannot see) and declares what it can
contribute, what it needs from others and which objects it holds. One LLM call per robot, in parallel.
room / mobile / capability are filled by code, never by the LLM. Nothing the robot writes is removed.
"""
from __future__ import annotations

import asyncio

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
              f"  has_items: {_list(offer.has_items)}"]
    if with_reasoning:
        lines.append(f"  reasoning: {offer.reasoning or '(none)'}")
    return "\n".join(lines)


def _clean_entries(raw, field: str, robot: str, log: EventLog) -> list[str]:
    """Every entry is kept as written (only spacing is normalized). Offer entries are shown to the
    other stages as text; nothing is removed here."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        text = " ".join(str(e).split())
        if text:
            out.append(text)
    return out


def _clean_items(raw, robot: str, log: EventLog) -> list[str]:
    items = []
    for e in raw if isinstance(raw, list) else []:
        name = " ".join(str(e).split())
        if name and name not in items:
            items.append(name)
    return items


async def make_offer(cfg: TaskConfig, robot: Robot, llm: BaseLLM, log: EventLog) -> Offer:
    others = "\n".join(robot_header(r) for r in cfg.robots if r.id != robot.id) or "(none)"
    system = prompt("offer_system", agent=robot.id, room=robot.room, mobility=robot.mobility,
                    capability=robot.capability, other_robots=others,
                    can_do_max=SETTINGS["can_do_max"], need_max=SETTINGS["need_max"])
    user = prompt("offer_user", task=cfg.task, instruction=hidden_text(robot), n_img=len(robot.images))
    out = await llm.complete(system, user, key=f"offer:{robot.id}", images=robot.images)
    offer = Offer(robot.id, robot.room, robot.mobile, robot.capability)
    if out is None:
        log.add("stage1", "invalid_json", robot=robot.id, detail="empty offer used")
        return offer
    offer.can_do = _clean_entries(out.get("can_do"), "can_do", robot.id, log)
    offer.need_from_others = _clean_entries(out.get("need_from_others"), "need_from_others", robot.id, log)
    offer.has_items = _clean_items(out.get("has_items"), robot.id, log)
    offer.reasoning = str(out.get("reasoning") or "")
    return offer


async def run_stage1(cfg: TaskConfig, llm: BaseLLM, log: EventLog) -> dict[str, Offer]:
    offers = await asyncio.gather(*(make_offer(cfg, r, llm, log) for r in cfg.robots))
    return {o.robot: o for o in offers}
