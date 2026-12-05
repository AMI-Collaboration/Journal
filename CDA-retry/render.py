"""Template rendering of the Joint Plan (no LLM rewrite), the provenance/report sections, and metrics.

The part before "### Provenance" is what the judge sees. It has no step ids, only robots, times and
short sentences, so it reads like the baselines' plans.
"""
from __future__ import annotations

import re

from .core import ASK_HELP, HELP, PASS, RECEIVE, REQUEST_TYPES, SEQ
from .stage3_edge_proposal import _CARRY_VERBS, leading_verb
from .stage4_alignment import PlanGraph


def _room(g: PlanGraph, a: str) -> str:
    return g.cfg.room_of(a).replace("_", " ")


def _line(g: PlanGraph, nid: str) -> str:
    """"- <agent> [<type>] <One clean sentence.>" -- no colons, no parenthetical asides. Ordering
    waits (ORDER edges) are not spelled out here: the [t=N] grouping already reflects them."""
    n = g.nodes[nid]
    link_in = next((e for e in g.links() if e.dst == nid), None)
    link_out = next((e for e in g.links() if e.src == nid), None)
    text = n.text.strip().rstrip(".").replace("_", " ")
    if n.type == RECEIVE and link_in:
        giver = g.nodes[link_in.src].agent
        named = re.search(r"\bfrom (R\d+)\b", text)
        if named and named.group(1) != giver:          # planned "from R1", actually given by R4
            text = text[:named.start(1)] + giver + text[named.end(1):]
        elif giver not in text:
            text = f"{text} from {giver}"
    elif n.type == HELP and link_out:
        req = g.nodes[link_out.dst].agent
        low = text.lower()
        names_room = any(r.replace("_", " ") in low or r in low for r in g.cfg.rooms)
        # carrying starts where the requester is (it holds or made the object): go there first.
        # Other work: "go to <requester's room>" only when the text does not say where the work is.
        carries = leading_verb(n.text) in _CARRY_VERBS
        if (carries or not names_room) and g.cfg.room_of(n.agent) != g.cfg.room_of(req):
            text = f"go to the {_room(g, req)} and {text[:1].lower() + text[1:]}"
        text = f"{text} for {req}"
    elif n.type == ASK_HELP and link_in:
        text = f"ask for help to {text}"
    elif n.type == "LOCAL" and n.room:
        # say "go to" only when the robot arrives: its previous active step was in another room
        # (a first step outside its own room counts as arriving; so does coming back home)
        mine = sorted((i for i in g.plans[n.agent].order if g.active(i) and g.nodes[i].t_start is not None),
                      key=lambda i: (g.nodes[i].t_start, g.plans[n.agent].order.index(i)))
        k = mine.index(nid) if nid in mine else -1
        was = g.nodes[mine[k - 1]].room if k > 0 else g.cfg.room_of(n.agent)
        if was and was != n.room:
            text = f"go to the {n.room.replace('_', ' ')} and {text[:1].lower() + text[1:]}"
    text = text[0].upper() + text[1:] if text else text
    return f"- {n.agent} [{n.type}] {text}."


def render(g: PlanGraph) -> str:
    act = sorted((i for i in g.nodes if g.active(i)),
                 key=lambda i: (g.nodes[i].t_start or 0, g.nodes[i].agent, g.plans[g.nodes[i].agent].order.index(i)))
    ms = g.makespan_min()
    ok = "OK" if ms <= g.cfg.deadline_min else "EXCEEDED"
    robots = ", ".join(f"{a.id}:{a.profile.room}({'mobile' if a.profile.mobile else 'fixed'})" for a in g.cfg.agents)
    lines = [f"### Joint Plan — {g.cfg.task_id}  (about {ms:g} min / deadline {g.cfg.deadline_min} min: {ok})",
             f"### Robots: {robots}"]
    last = None
    for i in act:
        t = g.nodes[i].t_start or 0
        if t != last:
            last = t
            lines += ["", f"[t={t:g}]"]
        lines.append(_line(g, i))

    rep = g.report
    lines += ["", "### Provenance", "", "Steps (id, start-end min):"]
    for i in act:
        n = g.nodes[i]
        lines.append(f"- {i} {n.agent} [{n.type}] {n.t_start:g}-{n.t_end:g}: {n.text}")
    lines += ["", "Links:"]
    for e in sorted(g.links(), key=lambda e: e.dst):
        lines.append(f"- {e.src} -> {e.dst} ({e.kind}; proposed by {e.proposed_by}; decided by {e.decided_by})")
    for e in g.orders:
        lines.append(f"- {e.src} -> {e.dst} (ORDER; {' '.join(e.reasons)})")

    task_cov = rep.get("task_coverage") or []
    lines += ["", "### Report: task coverage (completed states of the TASK, re-checked on the final plan)"]
    if not task_cov:
        lines.append("- not judged (no Graph LLM output for completed states)")
    for r in task_cov:
        ev = f" [{', '.join(r['evidence'])}]" if r.get("evidence") else ""
        st = f" -> {r['state']}" if r.get("state") and r["state"] != r["part"] else ""
        lost = ("; lost: " + ", ".join(f"{x['step']} ({x['why']})" for x in r["lost_steps"])
                if r.get("lost_steps") and r["status"] != "covered" else "")
        lines.append(f"- {r['part']}{st}: {r['status']}{ev}{lost}")

    lines += ["", "### Report: robot goal coverage (each robot's self-declared goals; rule: an active step serves the goal)"]
    for r in rep.get("coverage", []):
        cause = f" — {r['cause']}" if r.get("cause") and r["status"] != "covered" else ""
        ev = f" [{', '.join(r['evidence'])}]" if r.get("evidence") else ""
        lines.append(f"- {r['robot']}.g{r['goal']} {r['text']}: {r['status']}{cause}{ev}")

    # Goal coverage above only checks what a robot chose to declare as ITS OWN goal -- it says
    # nothing about a part of the task that no robot ever took ownership of at all (e.g. nobody in
    # the room could reach it). need_from_others is each robot's own account of what the task needed
    # beyond itself, so an entry that was never served here is the closest signal to "this part of
    # the task was dropped silently", not a false "covered".
    never_served = [r for r in rep.get("need_from_others_coverage", []) if not r.get("served")]
    if never_served:
        lines += ["", "### Team needs never served (no active step of any robot does these)"]
        for r in never_served:
            lines.append(f"- \"{r['need']}\" (needed by {', '.join(r['robots'])})"
                         + (" — planned once, but no longer in the final plan" if r.get("stepped")
                            else " — no robot ever planned it"))

    for i, x in enumerate(rep.get("graph_attempts") or []):
        if i == 0:
            lines += ["", "### Graph LLM attempts (rule check of each answer)"]
        lines.append(f"- {x['key']}: {len(x['problems'])} problem(s), score {x['score']}{' — KEPT' if x['kept'] else ''}")
        lines += [f"    - {p}" for p in x["problems"]]

    for title, key, fmt in (
            ("Unresolved requests", "unresolved_requests", lambda x: f"- {x['robot']} {x['request']} [{x['type']}] {x['text']} — {x['why']}"),
            ("Dropped by the Graph LLM", "dropped", lambda x: f"- {x['robot']} {x['step']} [{x['type']}] {x['text']} — {x['why']}"),
            ("Removed in cleanup", "removed", lambda x: f"- {x['robot']} {x['step']} [{x['type']}] {x['text']} — {x['why']}"),
            ("Rejected Graph LLM outputs", "rejected_llm_outputs", lambda x: f"- {x['kind']} {x['output']} — {x['why']}"),
            ("Graph LLM outputs read with a corrected id", "corrected_llm_outputs", lambda x: f"- {x['fix']}"),
            ("Steps whose result is no longer used (kept, report only)", "orphaned_steps",
             lambda x: f"- {x['robot']} {x['step']} {x['text']} — was for {', '.join(x['was_used_by'])}, all removed"),
            ("Same work found by the Graph LLM but still done twice", "same_work_still_active",
             lambda x: f"- {', '.join(x['still_active'])} — {x['what']}"),
            ("Duplicate requests whose next step does not wait (missing ORDER)", "duplicate_without_order",
             lambda x: f"- {x['request']} dropped as duplicate of {x['duplicate_of']}, but {x['note']}"),
            ("Violations", "violations", lambda x: f"- {x}")):
        if rep.get(key):
            lines += ["", f"### {title}"] + [fmt(x) for x in rep[key]]
    return "\n".join(lines)


def metrics(g: PlanGraph, plan_meta: dict, proposal: dict, llm_usage: dict) -> dict:
    nodes = list(g.nodes.values())
    links = g.links()
    requests = [n for n in nodes if n.type in REQUEST_TYPES and n.origin == "plan"]
    cov = g.coverage
    return {
        "task_id": g.cfg.task_id,
        "n_steps_stage2": sum(n.origin == "plan" for n in nodes),
        "n_answer_steps": sum(n.origin != "plan" for n in nodes),
        "n_requests_with_several_answers": sum(
            sum(e.dst == r.id for e in g.cand.values()) > 1 for r in nodes if r.type in REQUEST_TYPES),
        "n_steps_final": sum(g.active(n.id) for n in nodes),
        "n_tidy_notes_stage2": sum(len(m.get("tidy_notes") or []) for m in plan_meta.values()),
        "n_requests_stage2": len(requests),
        "n_candidates": len(g.cand),
        "n_proposals_rejected": len(proposal.get("rejected") or []),
        "n_requests_no_proposal": len(proposal.get("no_proposal") or []),
        "n_links_final": len(links),
        "n_transfer_links": sum(e.kind == "TRANSFER" for e in links),
        "n_help_links": sum(e.kind == "HELP" for e in links),
        "links_by_graph_llm": sum(e.decided_by == "graph_llm" for e in links),
        "links_by_rule": sum(e.decided_by == "rule" for e in links),
        "links_by_rule_fallback": sum(e.decided_by == "rule_fallback" for e in links),
        "links_to_code_drafts": sum(g.nodes[e.src].origin == "center" for e in links),
        "n_code_drafts": len(proposal.get("code_drafts") or []),
        "n_corrected_llm_outputs": len(g.corrections),
        "n_orphaned_steps": len(g.orphaned),
        "n_orders": len(g.orders),
        "n_unresolved_requests": len(g.unresolved),
        "n_dropped_by_graph": len(g.drops),
        "n_removed_cleanup": len(g.removed),
        "n_rejected_llm_outputs": len(g.rejected),
        "n_violations": len(g.violations),
        "task_parts_total": len(g.report.get("task_coverage") or []),
        "task_parts_covered": sum(r["status"] == "covered" for r in g.report.get("task_coverage") or []),
        "task_parts_lost": sum(r["status"] in ("lost", "broken") for r in g.report.get("task_coverage") or []),
        "task_parts_unplanned": sum(r["status"] == "unplanned" for r in g.report.get("task_coverage") or []),
        "needs_total": len(g.report.get("need_from_others_coverage") or []),
        "needs_served": sum(bool(r.get("served")) for r in g.report.get("need_from_others_coverage") or []),
        "goals_total": len(cov),
        "goals_covered": sum(r["status"] == "covered" for r in cov),
        "goals_partial": sum(r["status"] == "partial" for r in cov),
        "goals_uncovered": sum(r["status"] == "uncovered" for r in cov),
        "makespan_min": g.makespan_min(),
        "deadline": g.cfg.deadline_min,
        "deadline_ok": g.makespan_min() <= g.cfg.deadline_min,
        **llm_usage,
    }


COLORS = {"LOCAL": "#9aa5b1", "ASK_HELP": "#e8a33d", "HELP": "#3d9be8", "RECEIVE": "#e8603d", "PASS": "#46b37a"}
EDGE_COLORS = {"TRANSFER": "#46b37a", "HELP": "#3d9be8", "ORDER": "#b04fd6"}


def draw(g: PlanGraph, path: str | None = None, show: bool = True):
    """Gantt chart of the schedule with link arrows. matplotlib is imported only here."""
    import matplotlib.pyplot as plt
    ids = g.cfg.ids
    row = {a: len(ids) - 1 - i for i, a in enumerate(ids)}
    fig, ax = plt.subplots(figsize=(max(8, g.makespan_min() * 0.6 + 3), 1.3 * len(ids) + 1))
    pos = {}
    for nid, n in g.nodes.items():
        if not g.active(nid):
            continue
        y, x0, w = row[n.agent], n.t_start, n.t_end - n.t_start
        if w > 0:
            ax.barh(y, w, left=x0, height=0.5, color=COLORS[n.type], edgecolor="black", linewidth=0.4)
            ax.text(x0 + 0.05, y, f"{n.type}\n{nid}", va="center", fontsize=6)
        else:
            ax.plot([x0, x0], [y - 0.25, y + 0.25], color=COLORS[n.type], lw=2)
        pos[nid] = (n.t_end, y)
    for e in g.edges():
        if e.kind == SEQ or e.src not in pos or e.dst not in pos:
            continue
        ax.annotate("", xy=(g.nodes[e.dst].t_start, pos[e.dst][1]), xytext=pos[e.src],
                    arrowprops=dict(arrowstyle="->", color=EDGE_COLORS.get(e.kind, "black"), lw=1.4))
    ax.axvline(g.cfg.deadline_min, color="red", lw=1, ls=":")
    ax.set_yticks([row[a] for a in ids], ids)
    ax.set_xlabel("time (min)")
    ax.set_title(f"{g.cfg.task_id} — makespan {g.makespan_min():g} min / deadline {g.cfg.deadline_min}")
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    if show:
        plt.show()
    return fig
