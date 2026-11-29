"""Stage 4 - Graph-based Plan Alignment (graph reasoning).

    4.1 build the plan graph                                    code
        nodes = steps, edges = each robot's order (SEQ) + candidate links from Stage 3
    4.2 prepare the graph                                       code
        physically impossible answers (two fixed robots, a fixed helper) are removed and recorded;
        the graph is written as text: task, the robots' plans and the Stage-3 answers only (no
        code-made hints such as time estimates); a short analysis is kept for the report
    4.3 ONE Graph LLM call on the graph written as text         LLM
        graph-level judgments:
          (1) choose links together (several answers to one request, the same object wanted twice)
          (2) weigh the chains: which requests matter most for the task
          (3) find overlapping work: a request already done by another robot's step -> drop it as
              a duplicate (its later steps then survive)
          (4) add cross-robot ORDER edges that no link expresses
    4.4 verify (rules only check, never rewrite)                code
        not a candidate / creates a cycle / provider step used twice / a fixed robot would have to move /
        the same robot gives the same object twice -> rejected and recorded. A request the LLM did not
        decide stays unresolved.
    4.5 clean up                                                code
        unchosen answer steps are removed; an unserved request is removed together with the step it
        enables; a request whose step was dropped is removed (nothing left uses it); a PASS whose
        "after" step is gone is removed (the object no longer exists); repeated until nothing changes.
        ORDER edges whose earlier step is gone are reported. All recorded.
    4.6 schedule in minutes (5-minute blocks only for output)   code

Ablation use_graph_llm=False ("no graph reasoning"): rules only. For each request, in robot order,
the first answer that passes the rules is taken; no drops, no orders.
"""
from __future__ import annotations

import networkx as nx

from .core import (ASK_HELP, BY_BOTH, DURATION_MIN, FROM_STAGE3, HELP, HELP_EDGE, LOCAL, ORDER, PASS, PROVIDER_TYPES,
                   RECEIVE, REQUEST_TYPES, SEQ, Edge, EventLog, Node, Offer, Plan, TaskConfig, _j, norm, step_key)
from .llm import BaseLLM

# ================================================================================================
# PROMPT
# ================================================================================================
GRAPH_SYSTEM = """You align a multi-robot plan by reasoning over its plan graph.
Every step was written by the robot that will do it. You never create work; you choose links,
remove duplicate steps and add waiting orders.

THE GRAPH (given as text: the robots' own plans and the answers from the edge proposal stage)
- Each robot: room, mobile or FIXED, capability, goals, then its own steps, run top to bottom.
  {goal [i]} is the goal a step serves; {needed by <id>} is the robot's later step that uses what a
  request (RECEIVE / ASK_HELP) brings. If a request gets no link, that step is removed too.
- Under each request its candidate answers are listed ("answer <id> by R<n>"): PASS / HELP steps that
  other robots offered for it. They appear only there. "after <id>" is the answering robot's own step
  that must be done first; "named by the requester" marks the robot the request asked for.
- Answers that are physically impossible (two FIXED robots, a FIXED helper) were already removed.
- Every step takes about 1 minute; a robot does one step at a time.

REASON OVER THE WHOLE GRAPH. First write "think" (a few sentences), then decide in this order.
Whatever you put in "keep" is carried out: the other steps of that group are dropped.
0. SAME WORK FIRST: robots wrote their plans at the same time, so the same work often appears
   several times in DIFFERENT robots' plans: two robots doing the same thing (two LOCAL steps),
   several robots requesting the same delivery, a robot doing itself what another robot requests,
   or a request for work another robot already does. List every such group in "same_work"
   (step ids). Then keep ONE step per group and drop the others as duplicates (question 3).
   Several requests for the same delivery are same work too: keep one request.
   A request and the answers to it are NOT same work: they are candidates, decided in question 1.
1. LINKS: for EVERY request choose one candidate or null. Choose links together: one answer step
   serves one request only, one object can be given only once. Check that the answer really gives
   what the request needs (the right object, a robot that has or makes it). Spread answers over
   robots instead of giving every answer to the same robot, when that makes the plan shorter.
2. CHAINS: when a request has no good candidate, look at what is lost (the step it is needed by,
   and the steps that wait for that one) and at question 3 before giving up.
3. OVERLAP: if a request, or any step, is already done by ANOTHER robot's step, drop it as a
   duplicate (give duplicate_of). A request dropped as a duplicate does not remove the step it
   enabled, so that step stays in the plan; then ALSO add an ORDER from duplicate_of to that step
   (e.g. "arrange the food" must wait until the other robot "places the food").
   - A request that its robot does not really need (the step after it can be done without it)
     can be dropped as "unneeded": the request goes, the step after it stays.
   - If a needed request has no good answer, choose null for it (then the step after it goes too).
   - Never drop a request as a "constraint".
   - "constraint" is only for a robot's own step that breaks its own physical limit.
   - Do NOT drop answer steps that you simply did not choose: they are removed automatically.
4. ORDER: add {"before": id, "after": id} when a step of one robot must wait for a step of ANOTHER
   robot and no link expresses it (e.g. "arrange the table" after another robot "places the food").
5. DEADLINE: if the plan looks longer than the deadline, remove duplicate work first.

Every decision needs a short reason that refers to the graph (which steps, which chain).

Return JSON:
{"think":"<2-4 sentences: which work appears twice, which requests matter most, which robot is idle>",
 "same_work":[{"steps":["<id>","<id>"],"keep":"<id>","what":"..."}],
 "choices":[{"request":"<id>","edge":"<answer id>-><request id>" or null,"reason":"..."}],
 "drops":[{"step":"<id>","reason":"duplicate"|"unneeded"|"constraint","duplicate_of":"<id or null>","why":"..."}],
 "orders":[{"before":"<id>","after":"<id>","reason":"..."}]}"""

GRAPH_USER = """TASK: {task}
DEADLINE: {deadline} minutes

{graph}"""


# ================================================================================================
# GRAPH
# ================================================================================================
class PlanGraph:
    def __init__(self, cfg: TaskConfig, plans: dict[str, Plan], cand: dict[tuple[str, str], Edge]):
        self.cfg = cfg
        self.plans = plans
        self.nodes: dict[str, Node] = {nid: n for p in plans.values() for nid, n in p.nodes.items()}
        self.cand = cand
        self.chosen: dict[str, Edge] = {}          # request id -> chosen collaboration edge
        self.orders: list[Edge] = []
        self.rejected: list[dict] = []             # LLM outputs rejected by the rules
        self.decisions: list[dict] = []            # per request: what happened and why
        self.drops: list[dict] = []
        self.removed: list[dict] = []              # removed in cleanup
        self.unresolved: dict[str, str] = {}       # request id -> cause
        self.violations: list[str] = []
        self.choice_rejected: dict[str, str] = {}  # request id -> why the Graph LLM's choice was rejected
        self.ignored: list[dict] = []              # LLM outputs about steps it dropped itself (not errors)
        self.analysis: dict = {}
        self.coverage: list[dict] = []
        self.report: dict = {}
        self.infeasible: list[dict] = []           # physically impossible answers, removed before the LLM
        self.infeasible_for: dict[str, list[str]] = {}   # request id -> why its answers were impossible
        self.provider_note: dict[str, str] = {}    # provider step -> why it lost its link (for cleanup)
        self.broken_orders: list[dict] = []        # ORDER edges whose earlier step was removed

    # ------------------------------------------------------------ basics
    def active(self, nid: str) -> bool:
        return nid in self.nodes and self.nodes[nid].status == "active"

    # Timing model -------------------------------------------------------------------------------
    # Every step takes 1 minute (ASK_HELP 0: it only marks "I need help here").
    # A robot does one step at a time. Only these dependencies make a step wait:
    #   - a robot's LOCAL steps keep the order it wrote them in
    #   - an ASK_HELP comes after the robot's LOCAL step before it ("help me now")
    #   - the step a request enables waits for the request (no enables: the next LOCAL step waits)
    #   - PASS -> RECEIVE, and ASK_HELP -> HELP -> the step the request enables
    #   - a PASS waits for the giver's own step named in "after" (e.g. "make the salad")
    #   - ORDER edges from the Graph LLM
    # While a robot waits for a RECEIVE / ASK_HELP it keeps doing other ready steps, and it answers
    # other robots (PASS / HELP) as soon as they are ready, before its own LOCAL work.

    def need_of(self, rid: str) -> str | None:
        """The step that waits for request `rid`: its enables, else the robot's next LOCAL step."""
        r = self.nodes[rid]
        if r.enables and self.active(r.enables):
            return r.enables
        order = self.plans[r.agent].order
        return next((i for i in order[order.index(rid) + 1:]
                     if self.active(i) and self.nodes[i].type == LOCAL), None)

    def seq_edges(self) -> list[Edge]:
        """Dependencies inside one robot (see the timing model above)."""
        out = []
        for p in self.plans.values():
            ids = [i for i in p.order if self.active(i)]
            last_local = None
            for i in ids:
                n = self.nodes[i]
                if n.type == LOCAL:
                    if last_local:
                        out.append(Edge(last_local, i, SEQ))
                    last_local = i
                elif n.type in REQUEST_TYPES:
                    if n.type == ASK_HELP and last_local:
                        out.append(Edge(last_local, i, SEQ))
                    need = self.need_of(i)
                    if need:
                        out.append(Edge(i, need, SEQ))
                elif n.type in PROVIDER_TYPES and n.after and self.active(n.after):
                    out.append(Edge(n.after, i, SEQ))
        return out

    def links(self) -> list[Edge]:
        return [e for e in self.chosen.values() if self.active(e.src) and self.active(e.dst)]

    def edges(self) -> list[Edge]:
        return self.seq_edges() + self.links() + [e for e in self.orders if self.active(e.src) and self.active(e.dst)]

    def expand(self, e: Edge) -> list[tuple[str, str]]:
        """Graph edges of one plan edge. A HELP link: ASK_HELP -> HELP -> the step the request enables.
        Every other edge is just src -> dst."""
        if e.kind == HELP_EDGE and self.nodes[e.src].type == HELP:
            out = [(e.dst, e.src)]
            need = self.need_of(e.dst)
            if need:
                out.append((e.src, need))
            return out
        return [(e.src, e.dst)]

    def dag(self, extra: list[Edge] | tuple = ()) -> nx.DiGraph:
        g = nx.DiGraph()
        g.add_nodes_from(i for i in self.nodes if self.active(i))
        for e in self.edges() + list(extra):
            for u, v in self.expand(e):
                if self.active(u) and self.active(v) and u != v:
                    g.add_edge(u, v)
        return g

    def times(self, extra: list[Edge] | tuple = ()) -> dict[str, tuple[float, float]] | None:
        """(start, end) of every active step, or None if the dependencies contain a cycle.
        List scheduling: every minute, each free robot starts its best ready step
        (answers to other robots first, then the order it wrote)."""
        g = self.dag(extra)
        if not nx.is_directed_acyclic_graph(g):
            return None
        rank = {nid: (0 if self.nodes[nid].type in PROVIDER_TYPES else 1,
                      self.plans[self.nodes[nid].agent].order.index(nid)) for nid in g.nodes}
        done: dict[str, tuple[float, float]] = {}
        busy_until = {a: 0.0 for a in self.plans}
        t = 0.0
        left = set(g.nodes)
        while left:
            progressed = True
            while progressed:                       # zero-length steps and robots free at time t
                progressed = False
                ready = [n for n in left if all(p in done and done[p][1] <= t for p in g.predecessors(n))]
                for n in sorted(ready, key=lambda x: rank[x]):
                    d = DURATION_MIN[self.nodes[n].type]
                    a = self.nodes[n].agent
                    if d == 0:
                        done[n] = (t, t)
                        left.discard(n)
                        progressed = True
                    elif busy_until[a] <= t:
                        done[n] = (t, t + d)
                        busy_until[a] = t + d
                        left.discard(n)
                        progressed = True
            if left:
                t += 1.0
        return done

    def body_ok(self, e: Edge) -> tuple[bool, str]:
        s, d = self.nodes[e.src], self.nodes[e.dst]
        if s.type == PASS and self.cfg.mover(s.agent, d.agent) is None:
            return False, f"{s.agent} and {d.agent} are both fixed: neither can carry the object"
        if s.type == HELP and not self.cfg.can_help(s.agent):
            return False, f"{s.agent} is fixed: it cannot go to {d.agent}'s room"
        return True, ""

    def candidates_of(self, rid: str) -> list[Edge]:
        return [e for e in self.cand.values() if e.dst == rid and self.active(e.src)]

    # ------------------------------------------------------------ 4.2 preparation
    def prefilter(self, log: EventLog) -> None:
        """Remove physically impossible answers before the Graph LLM sees them (structure check, not a
        judgment). Each one is recorded; its answer step is removed in cleanup with this reason."""
        for k, e in list(self.cand.items()):
            ok, why = self.body_ok(e)
            if ok:
                continue
            del self.cand[k]
            self.infeasible.append({"edge": e.id, "robot": self.nodes[e.src].agent, "request": e.dst,
                                    "text": self.nodes[e.src].text, "why": why})
            self.infeasible_for.setdefault(e.dst, []).append(why)
            self.provider_note[e.src] = f"physically impossible answer: {why}"
            log.log("graph", "rule", "infeasible", edge=e.id, why=why)

    def analyse(self) -> dict:
        """Facts for the report only (not shown to the Graph LLM)."""
        base = self.times()
        if base is None:
            self.violations.append("the plans without links already contain a cycle")
        reqs = [n for n in self.nodes.values() if self.active(n.id) and n.type in REQUEST_TYPES]
        provider_wanted: dict[str, list[str]] = {}
        for e in self.cand.values():
            provider_wanted.setdefault(e.src, []).append(e.dst)
        requests = []
        for r in reqs:
            cands = [{"edge": e.id, "provider": self.nodes[e.src].brief(), "proposed_by": e.proposed_by,
                      "reasons": e.reasons, "creates_cycle": self.times([e]) is None}
                     for e in self.candidates_of(r.id)]
            requests.append({"request": r.brief(), "candidates": cands, "if_unserved": self.lost_if_unserved(r.id),
                             "infeasible_answers": self.infeasible_for.get(r.id, [])})
        conflicts = []
        by_item: dict[tuple[str, str], list[str]] = {}
        for n in self.nodes.values():
            if self.active(n.id) and n.type in (PASS, RECEIVE) and n.item:
                by_item.setdefault((n.type, norm(n.item)), []).append(n.id)
        conflicts += [{"same_object": item, "type": t, "steps": ids} for (t, item), ids in by_item.items()
                      if len(ids) > 1]
        load = {a: {"steps": sum(self.active(i) for i in p.order),
                    "candidate_links_as_provider": sum(self.nodes[e.src].agent == a for e in self.cand.values())}
                for a, p in self.plans.items()}
        self.analysis = {"requests": requests, "conflicts": conflicts, "load": load,
                         "infeasible_answers": self.infeasible}
        return self.analysis

    def lost_if_unserved(self, rid: str) -> list[str]:
        """Steps removed directly if this request stays unserved: the request and its enables chain.
        (Cleanup also follows PASS "after" steps; this report-only view does not.)"""
        out, todo = [], [rid]
        while todo:
            x = todo.pop()
            if x in out or not self.active(x):
                continue
            out.append(x)
            n = self.nodes[x]
            if n.enables:
                todo.append(n.enables)
        return out

    def graph_text(self) -> str:
        """The Graph LLM's input: the robots' plans and the Stage-3 answers, nothing computed by code."""
        answers: dict[str, list[Edge]] = {}
        for e in self.cand.values():
            if self.active(e.src):
                answers.setdefault(e.dst, []).append(e)
        lines = ["ROBOTS AND STEPS"]
        for aid, p in self.plans.items():
            x = self.cfg.agent(aid)
            lines.append(f"{aid} ({x.profile.room}, {'mobile' if x.profile.mobile else 'FIXED'}) | {x.profile.embodiment}")
            lines.append("  goals: " + "  ".join(f"[{i}] {g}" for i, g in enumerate(p.goals)))
            for n in p.steps():
                if not self.active(n.id) or n.origin != "plan":
                    continue                   # answer steps are shown only under their request
                body = f"  {n.id} {n.type:<8} " + (f"{n.item} from {n.target} | " if n.type == RECEIVE else "") + n.text
                if n.type == ASK_HELP and n.condition:
                    body += f"  (helper must: {n.condition})"
                tags = ([f"goal [{n.serves}]"] if n.serves is not None else []) + \
                       ([f"needed by {n.enables}"] if n.enables and self.active(n.enables) else [])
                if tags:
                    body += "  {" + ", ".join(tags) + "}"
                lines.append(body)
                if n.type not in REQUEST_TYPES:
                    continue
                cs = sorted(answers.get(n.id, []), key=lambda e: step_key(e.src))
                if not cs:
                    lines.append("      answers: none")
                for e in cs:
                    an = self.nodes[e.src]
                    what = f"gives {an.item}: " if an.type == PASS else ""
                    extra = ([f"after {an.after}: {self.nodes[an.after].text}"] if an.after else []) + \
                            (["named by the requester"] if e.proposed_by == BY_BOTH else []) + \
                            [f"reason: {r.split(': ', 1)[-1]}" for r in e.reasons]
                    lines.append(f"      answer {an.id} by {an.agent} [{an.type}] {what}{an.text}"
                                 + (f"  ({' | '.join(extra)})" if extra else ""))
        return "\n".join(lines)

    # ------------------------------------------------------------ 4.4 verification
    def try_link(self, e: Edge, decided_by: str, reason: str = "") -> str:
        """Accept a link or return why it is rejected."""
        if e.dst in self.chosen:
            return f"request {e.dst} already has a link"
        if any(x.src == e.src for x in self.chosen.values()):
            return f"provider step {e.src} already serves another request"
        ok, why = self.body_ok(e)
        if not ok:
            return why
        s = self.nodes[e.src]
        if s.type == PASS and s.item:              # one object is given once
            for x in self.chosen.values():
                o = self.nodes[x.src]
                if o.type == PASS and o.agent == s.agent and norm(o.item) == norm(s.item) and self.active(x.src):
                    return f"{s.agent} already gives the {s.item} in {x.src} (one object is given only once)"
        if self.times([e]) is None:
            return "creates a cycle"
        e.decided_by = decided_by
        self.chosen[e.dst] = e
        self.decisions.append({"request": e.dst, "edge": e.id, "decided_by": decided_by,
                               "proposed_by": e.proposed_by, "reason": reason})
        return ""

    def apply_llm(self, d: dict, log: EventLog) -> set[str]:
        """Apply the Graph LLM output in the order drops -> choices -> orders. Returns the requests
        the LLM decided (link or null)."""
        decided: set[str] = set()

        def reject(kind: str, item, why: str):
            self.rejected.append({"kind": kind, "output": item, "why": why})
            log.log("graph", "rule", "rejected", kind=kind, why=why)

        for x in d.get("drops") or []:
            x = x if isinstance(x, dict) else {}
            sid, why_kind = str(x.get("step") or ""), str(x.get("reason") or "").lower()
            if not self.active(sid):
                reject("drop", x, f"{sid} is not an active step")
                continue
            if self.nodes[sid].origin != "plan":
                reject("drop", x, f"{sid} is an answer step: it is decided by the choices "
                                  f"(an unchosen answer is removed automatically)")
                continue
            if why_kind == "duplicate":
                dup = str(x.get("duplicate_of") or "")
                if dup == sid or not self.active(dup):
                    reject("drop", x, "duplicate_of must be another active step")
                    continue
                if (dup, sid) in self.cand or (sid, dup) in self.cand:
                    reject("drop", x, f"{sid} and {dup} are a request and its own answer, not duplicates; "
                                      f"choose the answer for the request instead")
                    continue
                text = f"duplicate of {dup}" + (f": {x['why']}" if x.get("why") else "")
            elif why_kind == "unneeded":
                if self.nodes[sid].type not in REQUEST_TYPES:
                    reject("drop", x, "only a request (RECEIVE / ASK_HELP) can be dropped as unneeded")
                    continue
                if not str(x.get("why") or "").strip():
                    reject("drop", x, "an unneeded drop must say why the next step does not need it")
                    continue
                text = f"unneeded: {x['why']}"
            elif why_kind == "constraint":
                if self.nodes[sid].type in REQUEST_TYPES:
                    reject("drop", x, "a request can be dropped only as a duplicate; "
                                      "if nobody can serve it, its choice must be null")
                    continue
                if not str(x.get("why") or "").strip():
                    reject("drop", x, "a constraint drop must say which limit is broken")
                    continue
                text = f"constraint: {x['why']}"
            else:
                reject("drop", x, "reason must be 'duplicate', 'unneeded' or 'constraint'")
                continue
            n = self.nodes[sid]
            n.status, n.status_reason = "dropped", text
            self.drops.append({"step": sid, "robot": n.agent, "type": n.type, "text": n.text, "why": text})
            log.log("graph", "llm", "drop", step=sid)

        # same_work: carry out the LLM's own "keep" decision. Every other step of a group is dropped
        # as a duplicate of the kept one, except a request and its own answer (they are a pair,
        # decided by the choices) and answer steps (decided by the choices too).
        for grp in d.get("same_work") or []:
            if not isinstance(grp, dict):
                continue
            keep = str(grp.get("keep") or "")
            ids = [str(i) for i in grp.get("steps") or []]
            if keep not in ids or not self.active(keep):
                if ids:
                    reject("same_work", grp, f"keep={keep or None} is not an active step of the group")
                continue
            for sid in ids:
                if sid == keep or not self.active(sid) or self.nodes[sid].origin != "plan":
                    continue
                if (keep, sid) in self.cand or (sid, keep) in self.cand:
                    continue
                n = self.nodes[sid]
                why = f"duplicate of {keep} (same work, kept by the Graph LLM): {grp.get('what', '')}".strip()
                n.status, n.status_reason = "dropped", why
                self.drops.append({"step": sid, "robot": n.agent, "type": n.type, "text": n.text, "why": why})
                log.log("graph", "llm", "drop", step=sid, by="same_work")

        for x in d.get("choices") or []:
            x = x if isinstance(x, dict) else {}
            rid, edge, reason = str(x.get("request") or ""), x.get("edge"), str(x.get("reason") or "")
            if rid in self.nodes and self.nodes[rid].status == "dropped":
                self.ignored.append({"output": x, "why": f"{rid} was dropped in the same answer"})
                continue
            if not (self.active(rid) and self.nodes[rid].type in REQUEST_TYPES):
                reject("choice", x, f"{rid} is not an active request")
                continue
            if rid in decided:
                reject("choice", x, f"{rid} was already decided")
                continue
            if edge in (None, "", "null", "none"):
                decided.add(rid)
                self.unresolved[rid] = f"Graph LLM chose no link: {reason}".strip()
                self.decisions.append({"request": rid, "edge": None, "decided_by": "graph_llm", "reason": reason})
                continue
            edge = str(edge)
            src = edge.split("->")[0].strip()
            e = self.cand.get((src, rid))
            if e is None:
                reject("choice", x, f"{edge} is not a candidate link of {rid}")
                continue
            if not self.active(src):
                reject("choice", x, f"provider step {src} is not active")
                continue
            why = self.try_link(e, "graph_llm", reason)
            if why:
                reject("choice", x, why)
                self.choice_rejected[rid] = f"{e.id}: {why}"
                continue
            decided.add(rid)
            log.log("graph", "llm", "link", edge=e.id)

        for x in d.get("orders") or []:
            x = x if isinstance(x, dict) else {}
            b, a = str(x.get("before") or ""), str(x.get("after") or "")
            if not (self.active(b) and self.active(a)):
                reject("order", x, "both steps must be active")
                continue
            if self.nodes[b].agent == self.nodes[a].agent:
                reject("order", x, "an ORDER links steps of two different robots")
                continue
            e = Edge(b, a, ORDER, reasons=[str(x.get("reason") or "")], decided_by="graph_llm")
            if self.times([e]) is None:
                reject("order", x, "creates a cycle")
                continue
            self.orders.append(e)
            log.log("graph", "llm", "order", edge=e.id)
        return decided

    def apply_default(self, decided: set[str], log: EventLog, llm_used: bool = True) -> None:
        """Requests the Graph LLM did not decide.
        - with the Graph LLM: they stay unresolved (the LLM must decide every request)
        - rules only (ablation): the first answer, in robot order, that passes the rules is taken"""
        for r in [n for n in self.nodes.values() if self.active(n.id) and n.type in REQUEST_TYPES]:
            if r.id in decided or r.id in self.chosen:
                continue
            cands = self.candidates_of(r.id)
            if llm_used:
                if r.id in self.choice_rejected:
                    cause = f"the Graph LLM's choice was rejected ({self.choice_rejected[r.id]})"
                elif not cands and r.id in self.infeasible_for:
                    cause = "every answer was physically impossible (" + "; ".join(self.infeasible_for[r.id]) + ")"
                elif not cands:
                    cause = "no robot answered this request, and the Graph LLM did not resolve it"
                else:
                    cause = "the Graph LLM did not decide this request"
            else:
                why_not = []
                for e in sorted(cands, key=lambda e: step_key(e.src)):
                    why = self.try_link(e, "rule", "first valid answer (rules only)")
                    if not why:
                        log.log("graph", "rule", "link", edge=e.id, by="rule")
                        break
                    why_not.append(f"{e.id}: {why}")
                else:
                    cause = ("every answer was physically impossible (" + "; ".join(self.infeasible_for[r.id]) + ")"
                             if not cands and r.id in self.infeasible_for
                             else "no robot answered this request" if not cands
                             else "every answer broke a rule (" + "; ".join(why_not) + ")")
                    self.unresolved[r.id] = cause
                    self.decisions.append({"request": r.id, "edge": None, "decided_by": "rule", "reason": cause})
                continue
            self.unresolved[r.id] = cause
            self.decisions.append({"request": r.id, "edge": None, "decided_by": "rule", "reason": cause})

    # ------------------------------------------------------------ 4.5 cleanup
    def _remove(self, nid: str, why: str, log: EventLog) -> bool:
        if not self.active(nid):
            return False
        n = self.nodes[nid]
        n.status, n.status_reason = "removed", why
        self.removed.append({"step": nid, "robot": n.agent, "type": n.type, "text": n.text, "why": why})
        log.log("cleanup", n.agent, "removed", step=nid, why=why)
        return True

    def _gone(self, nid: str) -> str:
        n = self.nodes[nid]
        return f"{nid} was {n.status}" + (f" ({n.status_reason})" if n.status_reason else "")

    def cleanup(self, log: EventLog) -> None:
        changed = True
        while changed:
            changed = False
            # links whose ends are gone
            for rid, e in list(self.chosen.items()):
                if not (self.active(e.src) and self.active(e.dst)):
                    del self.chosen[rid]
                    if self.active(rid):
                        self.unresolved[rid] = f"its provider step {e.src} was removed"
                    if self.active(e.src):
                        self.provider_note[e.src] = f"its request {rid} was removed"
                    changed = True
            used = {e.src for e in self.chosen.values()} | set(self.chosen)
            for n in list(self.nodes.values()):
                if not self.active(n.id):
                    continue
                if n.type in PROVIDER_TYPES and n.id not in used:
                    why = self.provider_note.get(n.id) or (
                        "answer added in Stage 3, not chosen" if n.origin == FROM_STAGE3
                        else "central draft answer, not chosen" if n.origin == "center"
                        else "not linked to any request")
                    changed |= self._remove(n.id, why, log)
                elif n.type == PASS and n.after and not self.active(n.after):
                    # the object it gives was to be made / received by n.after, which is gone
                    changed |= self._remove(n.id, f"the object comes from {n.after}, but {self._gone(n.after)}", log)
                elif n.type in REQUEST_TYPES and n.enables and not self.active(n.enables):
                    # the step that would use what this request brings is gone: nothing needs it any more
                    changed |= self._remove(n.id, f"the step it was for is gone: {self._gone(n.enables)}", log)
                elif n.type in REQUEST_TYPES and n.id not in self.chosen:
                    if n.origin == FROM_STAGE3:
                        why = "added in Stage 3 for a link that was not chosen"
                    else:
                        why = "request not served: " + self.unresolved.setdefault(n.id, "no link")
                    if self._remove(n.id, why, log):
                        changed = True
                        if n.enables and self.active(n.enables):
                            self._remove(n.enables, f"needs {n.id} ({n.type}), which was not served", log)

    # ------------------------------------------------------------ 4.6 schedule
    def schedule(self) -> None:
        t = self.times()
        if t is None:                                  # should not happen: every link was cycle-checked
            self.violations.append("cycle at scheduling time: links and orders ignored for timing")
            keep_c, keep_o = self.chosen, self.orders
            self.chosen, self.orders = {}, []
            t = self.times() or {}
            self.chosen, self.orders = keep_c, keep_o
        for nid, (s, e) in t.items():
            self.nodes[nid].t_start, self.nodes[nid].t_end = s, e

    def makespan_min(self) -> float:
        return max((n.t_end or 0 for n in self.nodes.values() if self.active(n.id)), default=0)

    # ------------------------------------------------------------ coverage
    def finish_coverage(self, llm_rows: list | None) -> None:
        rows: dict[tuple[str, int], dict] = {}
        for x in llm_rows or []:
            if not isinstance(x, dict):
                continue
            a, gi = str(x.get("robot") or "").upper(), x.get("goal")
            if a in self.plans and isinstance(gi, int) and 0 <= gi < len(self.plans[a].goals):
                rows[(a, gi)] = {"robot": a, "goal": gi, "text": self.plans[a].goals[gi],
                                 "status": str(x.get("status") or "uncovered"),
                                 "evidence": [str(i) for i in x.get("evidence") or []],
                                 "cause": str(x.get("cause") or ""), "by": "graph_llm"}
        for a, p in self.plans.items():
            for gi, goal in enumerate(p.goals):
                serving = [n.id for n in p.steps() if self.active(n.id) and n.serves == gi]
                if (a, gi) not in rows:
                    rows[(a, gi)] = {"robot": a, "goal": gi, "text": goal,
                                     "status": "covered" if serving else "uncovered", "evidence": serving,
                                     "cause": "" if serving else "no active step serves this goal", "by": "rule"}
                    continue
                r = rows[(a, gi)]
                gone = [i for i in r["evidence"] if not self.active(i)]
                if gone and r["status"] != "uncovered":
                    alive = [i for i in r["evidence"] if self.active(i)]
                    r["evidence"] = alive
                    r["status"] = "partial" if alive else "uncovered"
                    r["cause"] = (r["cause"] + "; " if r["cause"] else "") + f"evidence removed in cleanup: {gone}"
        self.coverage = [rows[k] for k in sorted(rows)]

    # ------------------------------------------------------------ output
    def to_dict(self) -> dict:
        from dataclasses import asdict
        return {"nodes": {k: asdict(v) for k, v in self.nodes.items()},
                "order": {a: p.order for a, p in self.plans.items()},
                "candidates": [{"edge": e.id, "kind": e.kind, "proposed_by": e.proposed_by, "reasons": e.reasons}
                               for e in self.cand.values()],
                "links": [{"edge": e.id, "kind": e.kind, "proposed_by": e.proposed_by, "decided_by": e.decided_by}
                          for e in self.links()],
                "orders": [{"edge": e.id, "reason": e.reasons} for e in self.orders]}


# ================================================================================================
# Stage 4 entry
# ================================================================================================
async def graph_alignment(cfg: TaskConfig, plans: dict[str, Plan], cand: dict[tuple[str, str], Edge],
                          offers: dict[str, Offer], llm: BaseLLM | None, log: EventLog) -> PlanGraph:
    g = PlanGraph(cfg, plans, cand)                                    # 4.1
    g.prefilter(log)                                                   # 4.2 impossible answers out
    a = g.analyse()                                                    # 4.2 report-only facts
    log.log("graph", "rule", "analysed", requests=len(a["requests"]), candidates=len(g.cand),
            infeasible=len(g.infeasible), no_candidate=sum(not r["candidates"] for r in a["requests"]))
    decided: set[str] = set()
    llm_out: dict = {}
    graph_text = g.graph_text()
    if llm is not None:                                                # 4.3
        user = GRAPH_USER.format(task=cfg.task, deadline=cfg.deadline_min, graph=graph_text)
        llm_out = await llm.complete(GRAPH_SYSTEM, user, key="graph")
        decided = g.apply_llm(llm_out, log)                            # 4.4 (LLM part)
    g.apply_default(decided, log, llm is not None)                     # 4.4 (undecided requests)
    g.cleanup(log)                                                     # 4.5
    g.schedule()                                                       # 4.6
    g.finish_coverage(None)                                            # goal coverage by rule (report only)
    g.broken_orders = [{"before": e.src, "after": e.dst, "reason": " ".join(e.reasons),
                        "note": f"{g._gone(e.src)}; {e.dst} no longer waits for anything there"}
                       for e in g.orders if not g.active(e.src) and g.active(e.dst)]
    dup_no_order = []
    gdag = g.dag()
    for x in g.drops:
        n = g.nodes[x["step"]]
        dup = x["why"].split(":")[0].replace("duplicate of ", "").split(" (")[0].strip() if x["why"].startswith("duplicate of") else None
        if n.type in REQUEST_TYPES and dup and n.enables and g.active(n.enables) and g.active(dup):
            if not nx.has_path(gdag, dup, n.enables):
                dup_no_order.append({"request": n.id, "duplicate_of": dup, "waiting_step": n.enables,
                                     "note": f"{n.enables} does not wait for {dup}"})
    open_overlaps = []
    for grp in (llm_out.get("same_work") or []) if isinstance(llm_out, dict) else []:
        ids = [str(i) for i in (grp.get("steps") or [])] if isinstance(grp, dict) else []
        alive = [i for i in ids if g.active(i)]
        linked = {e.src for e in g.links() if e.dst in alive} | {e.dst for e in g.links() if e.src in alive}
        alive = [i for i in alive if i not in linked or not any(
            (e.src == i and e.dst in alive) or (e.dst == i and e.src in alive) for e in g.links())]
        if len(alive) > 1:
            open_overlaps.append({"steps": ids, "still_active": alive, "what": grp.get("what", "")})
    g.report = {
        "decisions": g.decisions,
        "unresolved_requests": [{"request": r, "robot": g.nodes[r].agent, "type": g.nodes[r].type,
                                 "text": g.nodes[r].text, "why": why} for r, why in g.unresolved.items()],
        "rejected_llm_outputs": g.rejected,
        "dropped": g.drops,
        "orders": [{"before": e.src, "after": e.dst, "reason": " ".join(e.reasons)} for e in g.orders],
        "removed": g.removed,
        "infeasible_answers": g.infeasible,
        "broken_orders": g.broken_orders,
        "coverage": g.coverage,
        "violations": g.violations,
        "makespan_min": g.makespan_min(),
        "deadline_min": cfg.deadline_min,
        "graph_input": graph_text,
        "same_work": llm_out.get("same_work", []) if isinstance(llm_out, dict) else [],
        "same_work_still_active": open_overlaps,
        "duplicate_without_order": dup_no_order,
        "ignored_llm_outputs": g.ignored,
        "graph_llm_output": llm_out,
        "analysis": a,
    }
    log.log("graph", "rule", "done", links=len(g.links()), unresolved=len(g.unresolved),
            dropped=len(g.drops), removed=len(g.removed), makespan=g.makespan_min())
    return g
