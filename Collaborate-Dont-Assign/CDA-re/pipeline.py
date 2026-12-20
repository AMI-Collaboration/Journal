"""CDA pipeline: Offer -> Local Plan -> Edge Proposal -> Graph-based Plan Alignment."""
from __future__ import annotations

import time

from core import EventLog, TaskConfig
from llm import BaseLLM
from render import joint_plan, metrics, provenance
from stage1_offer import run_stage1
from stage2_local_plan import run_stage2
from stage3_edge_proposal import run_stage3, run_stage3_by_code
from stage4_alignment import run_stage4


def _scenario_dict(sc) -> dict:
    return {"makespan": sc.makespan, "times": sc.times, "pairs": sc.pairs,
            "removed": {k: vars(v) for k, v in sc.removed.items()}}


async def run_pipeline(cfg: TaskConfig, llm: BaseLLM, share_offers: bool = True,
                       use_edge_proposal: bool = True, use_graph_llm: bool = True,
                       verbose: bool = True) -> dict:
    log = EventLog()
    times = {}

    def say(msg):
        if verbose:
            print(msg)

    t0 = time.time()
    say("[Stage 1] Offer")
    offers = await run_stage1(cfg, llm, log)
    times["stage1"] = round(time.time() - t0, 2)

    t0 = time.time()
    say("[Stage 2] Local Plan")
    plans = await run_stage2(cfg, offers, llm, log, share_offers=share_offers)
    times["stage2"] = round(time.time() - t0, 2)

    t0 = time.time()
    say("[Stage 3] Edge Proposal")
    if use_edge_proposal:
        candidates, decisions = await run_stage3(cfg, offers, plans, llm, log)
    else:
        candidates, decisions = run_stage3_by_code(cfg, offers, plans, log)
    times["stage3"] = round(time.time() - t0, 2)

    t0 = time.time()
    say("[Stage 4] Graph-based Plan Alignment")
    res = await run_stage4(cfg, plans, candidates, decisions, llm, log, use_graph_llm=use_graph_llm, offers=offers)
    times["stage4"] = round(time.time() - t0, 2)

    text, rows = joint_plan(cfg, res)
    full = text + "\n\n" + provenance(res)
    report = {k: res[k] for k in ("copies", "collaborations", "proposals", "order_checks", "auto_orders", "batches", "handovers", "held", "over_hands", "repair",
                                  "not_selected", "dropped", "unresolved", "coverage", "uncovered")}
    return {
        "joint_plan_text": text,
        "joint_plan_full": full,
        "joint_plan_steps": rows,
        "offers": {k: v.to_dict() for k, v in offers.items()},
        "local_plans": {k: v.to_dict() for k, v in plans.items()},
        "proposal": {"decisions": decisions, "candidates": [c.to_dict() for c in candidates]},
        "graph": {"summary": res["summary"], "llm_output": res["llm_output"],
                  "applied_ops": res["applied_ops"], "rejected_ops": res["rejected_ops"],
                  "orders": res["orders"], "selection": res["selection"],
                  "final": _scenario_dict(res["scenario"]), "repair": res["repair"]},
        "report": report,
        "events": log.events,
        "metrics": {**metrics(cfg, res, decisions, llm.usage(), times),
                    "stage2_rule_checks": sum(1 for e in log.events if e["kind"] == "rule_check"),
                    "stage2_rewrites": sum(1 for e in log.events if e["kind"] == "rule_fix"
                                           and e.get("kept") == "rewrite")},
    }
