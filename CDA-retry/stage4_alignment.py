"""Stage 4 - Graph-based Plan Alignment (graph reasoning).

    4.1 build the plan graph                                    code
        nodes = steps, edges = each robot's order (SEQ) + candidate links from Stage 3
    4.2 walk the graph                                          code
        per request: candidates, flags (fixed robot would move, cycle), the chain of steps that is
        lost if it stays unserved; graph summary (end times, longest chain, objects in several steps)
    4.3 ONE Graph LLM call on the graph written as text         LLM
        graph-level judgments:
          (1) choose links together (several answers to one request, the same object wanted twice)
          (2) weigh the chains: which requests matter most for the task
          (3) find overlapping work: a request already done by another robot's step -> drop it as
              a duplicate (its later steps then survive)
          (4) add cross-robot ORDER edges that no link expresses
    4.4 verify (rules only check, never rewrite)                code
        not a candidate / creates a cycle / provider step used twice / a fixed robot would have to move
        -> rejected and recorded. A request the LLM did not decide stays unresolved.
    4.5 clean up                                                code
        unchosen answer steps are removed; an unserved request is removed together with the step it
        enables (repeated until nothing changes). All recorded.
    4.6 schedule in minutes (5-minute blocks only for output)   code

Ablation use_graph_llm=False ("no graph reasoning"): rules only. For each request, in robot order,
the first answer that passes the rules is taken; no drops, no orders.

This is the standalone CDA-1129 snapshot of the Stage 2 "_2" lineage: offer-conditioned,
provisional local planning (stage2_local_plan here is _2's content, renamed) with no rule-based
duplicate suppression, no orphan-pickup removal, no need_from_others enforcement and no
code-injected cross-room producer request upstream -- so the capability_flags / shared_objects
(verb+object) / need_coverage / orphan_pickups checks below are this lineage's only backstop for
those, not a double check of something Stage 2 already did. Unlike the CDA_stage package version of
this file, there is no missing_transfer_requests check here: that one reuses the plain Stage 2's
heavily hardcoded, food/production-word-list-based cross-room-transfer detector, which does not fit
a folder whose whole point is to avoid that kind of task-specific rule machinery.
"""
from __future__ import annotations

import copy
import json
import re

import networkx as nx

from .core import (MAIN_ROOM_MEANING, ASK_HELP, DURATION_MIN, FROM_STAGE3, HELP, HELP_EDGE, LOCAL, MUTUAL, ORDER, PASS, PROVIDER_TYPES, RECEIVE,
                   REQUEST_TYPES, SEQ, Edge, EventLog, Node, Offer, Plan, TaskConfig, _j, norm)
from .llm import BaseLLM
from .stage1_offer import robot_verbs
from .stage3_edge_proposal import _ALL_VERBS, leading_verb, object_words

# ================================================================================================
# PROMPT
# ================================================================================================
GRAPH_SYSTEM = """You align a multi-robot plan by reasoning over its plan graph.
Every step was written by the robot that will do it. You never create work; you choose links,
remove duplicate steps and add waiting orders.

THE GRAPH (given as text)
- Each robot's steps run top to bottom.
- Under each request (RECEIVE / ASK_HELP) its candidate answers are listed ("answer <id> by R<n>"):
  PASS / HELP steps that other robots offered for it. They appear only there. "needed by" names the step that waits for the request; "if unserved, removed" lists
  every step that disappears if the request gets no link.
- (!) marks a problem the rules found; such a choice will be rejected.
- [code draft ...] marks an answer that no robot offered: code drafted it because the robot's body can
  do it. [source unverified ...] means nobody confirmed where the answer's object comes from. Both
  are valid choices; prefer a robot's own answer when one is equally good.
- GRAPH SUMMARY: end time per robot, the longest chain, objects that appear in several steps.

REASON OVER THE WHOLE GRAPH. First write "think" (a few sentences), then "states", then decide in
this order. Whatever you put in "keep" is carried out: the other steps of that group are dropped.
S. COMPLETED STATES (write them first; this is thinking only, nothing is executed): go through the
   plan in your head in time order and keep track of which robot holds which object after each
   step and what ends up where. Then list in "states", for EVERY requirement of the TASK (every
   clause of the task text, none skipped or merged away), the state the finished plan leaves
   ("<object> on the <place> in the <room>", "<lamp> on", "<objects> put away in the <container>")
   and the ONE chain of step ids that makes it ("by": the steps doing it, with the request and the
   answer you link for it). "by": [] if nothing in the plan makes it. In "also_by" list every OTHER
   step that makes the same state again (a second delivery, a second robot switching the same lamp
   on, a request for it): they are dropped as duplicates of the chain. Different objects can make
   the same state (two different drinks when the task needs only one). When two robots can make a
   state equally, keep the one already in that room, and spread the work: when one robot would make
   several states and another robot in the same room would make none, give the idle robot one of
   them (its step in "by", the busy robot's step in "also_by"). Use the states for 0-3:
   - a step that uses an object its robot never gets (its RECEIVE is not linked or is dropped, and no
     other step gives it the object) cannot happen: drop it as "constraint";
   - a step in a "by" chain is kept: do not drop it.
0. SAME WORK FIRST: robots wrote their plans at the same time, so the same work often appears
   several times in DIFFERENT robots' plans: two robots doing the same thing (two LOCAL steps),
   several robots requesting the same delivery, a robot doing itself what another robot requests,
   or a request for work another robot already does. List every such group in "same_work"
   (step ids). Then keep ONE step per group and drop the others as duplicates (question 3).
   Several requests for the same delivery are same work too: keep one request.
   A request and the answers to it are NOT same work: they are candidates, decided in question 1.
1. LINKS: for EVERY request choose one candidate or null. Choose links together: one answer step
   serves one request only, one object can be given only once. Check that the answer really gives
   what the request needs. Each candidate shows when its robot and the whole plan would end if it
   were chosen ("R2 ends 8 min, plan 8 min"): spread answers over robots when that ends the plan
   earlier, instead of giving every answer to the same robot. These times do not count travel:
   prefer an answer (or a whole chain) from a robot already in the room where the object is or the
   work happens ("same room") over one that has to travel there ("travels from ...").
2. CHAINS: when a request has no good candidate, look at what is lost ("if unserved, removed") and
   at question 3 before giving up.
3. OVERLAP: if a request, or any step, is already done by ANOTHER robot's step, drop it as a
   duplicate (give duplicate_of). A request dropped as a duplicate does not remove the step it
   enabled, so that step stays in the plan; then ALSO add an ORDER from duplicate_of to that step
   (e.g. "arrange the food" must wait until the other robot "places the food").
   - A request that its robot does not really need (the step after it can be done without it)
     can be dropped as "unneeded": the request goes, the step after it stays.
   - If a needed request has no good answer, choose null for it (then the step after it goes too).
   - "constraint" is only for a robot's own step that breaks its own physical limit.
   - Do NOT drop answer steps that you simply did not choose: they are removed automatically.
4. ORDER: add {"before": id, "after": id} when a step of one robot must wait for a step of ANOTHER
   robot and no link expresses it (e.g. "arrange the table" after another robot "places the food").
5. DEADLINE: if the summary says the plan is over the deadline, remove duplicate work first.

Every decision needs a short reason that refers to the graph (which steps, which chain).

Return JSON:
{"think":"<2-4 sentences: which work appears twice, which requests matter most, which robot is idle>",
 "states":[{"part":"<one requirement of the TASK>","state":"<object, state, place>","by":["<id>", ...],"also_by":["<id>", ...]}],
 "same_work":[{"steps":["<id>","<id>"],"keep":"<id>","what":"..."}],
 "choices":[{"request":"<id>","edge":"<answer id>-><request id>" or null,"reason":"..."}],
 "drops":[{"step":"<id>","reason":"duplicate"|"unneeded"|"constraint","duplicate_of":"<id or null>","why":"..."}],
 "orders":[{"before":"<id>","after":"<id>","reason":"..."}]}"""

GRAPH_USER = """TASK: {task}
DEADLINE: {deadline} minutes
{main_room}

{graph}"""


MAIN_ROOM_GRAPH = """MAIN ROOM: {main_room}. Robots in the main room: {there}.
{meaning}
Context only, for weighing chains (question 2): objects the task's result needs end there, but
work in other rooms that the task needs is just as important."""


def main_room_graph(cfg: TaskConfig) -> str:
    if not cfg.main_room:
        return ""
    return MAIN_ROOM_GRAPH.format(main_room=cfg.main_room, meaning=MAIN_ROOM_MEANING.format(main_room=cfg.main_room),
                                  there=", ".join(cfg.robots_in_main_room()) or "none")


# ================================================================================================
# GRAPH
# ================================================================================================
class PlanGraph:
    def __init__(self, cfg: TaskConfig, plans: dict[str, Plan], cand: dict[tuple[str, str], Edge],
                 offers: dict[str, Offer] | None = None):
        self.cfg = cfg
        self.plans = plans
        self.nodes: dict[str, Node] = {nid: n for p in plans.values() for nid, n in p.nodes.items()}
        self.cand = cand
        self.offers = offers or {}
        self.cap_flags: dict[str, str] = {}        # node id -> why its own capability conflicts
        self.chosen: dict[str, Edge] = {}          # request id -> chosen collaboration edge
        self.orders: list[Edge] = []
        self.states: list[dict] = []          # Graph LLM's completed states (part, state, by)
        self.protected: dict[str, str] = {}   # step id -> the state whose chain it is in
        self.rejected: list[dict] = []             # LLM outputs rejected by the rules
        self.decisions: list[dict] = []            # per request: what happened and why
        self.drops: list[dict] = []
        self.removed: list[dict] = []              # removed in cleanup
        self.unresolved: dict[str, str] = {}       # request id -> cause
        self.violations: list[str] = []
        self.choice_rejected: dict[str, str] = {}  # request id -> why the Graph LLM's choice was rejected
        self.ignored: list[dict] = []              # LLM outputs about steps it dropped itself (not errors)
        self.corrections: list[dict] = []          # LLM outputs read with a fixed-up id (request taken from edge)
        self.orphaned: list[dict] = []             # active steps whose result no longer goes anywhere
        self.analysis: dict = {}
        self.coverage: list[dict] = []
        self.report: dict = {}
        self.vocab: set[str] = set()               # object names from the offers (for the overlap hint)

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
        """The step that waits for request `rid`: its enables, else the robot's next LOCAL step that
        is actually about the same thing (shares an object word) -- an unrelated later step is never
        forced to wait on a request it has nothing to do with (that can manufacture a cycle: e.g. a
        RECEIVE with no real following use would otherwise grab the next LOCAL by position alone)."""
        r = self.nodes[rid]
        if r.enables and self.active(r.enables):
            return r.enables
        order = self.plans[r.agent].order
        words = object_words(f"{r.text} {r.item or ''}")
        return next((i for i in order[order.index(rid) + 1:]
                     if self.active(i) and self.nodes[i].type == LOCAL
                     and (not words or words & object_words(f"{self.nodes[i].text} {self.nodes[i].item or ''}"))),
                    None)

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

    def capability_flags(self) -> dict[str, str]:
        """Rule-based check: does this own LOCAL/HELP step's leading verb conflict with what the
        acting robot's capability explicitly allows? Reject only an explicit mismatch (the same verb
        vocabulary Stage 1 built robot_verbs() from); an unrecognised verb is left for the LLM.
        Never removes a step itself -- the Graph LLM may still drop it (reason "constraint")."""
        out: dict[str, str] = {}
        for n in self.nodes.values():
            if not self.active(n.id) or n.type not in (LOCAL, HELP):
                continue
            o = self.offers.get(n.agent)
            if o is None:
                continue
            verb = leading_verb(n.text)
            if not verb or verb not in _ALL_VERBS:
                continue                            # unrecognised verb: leave it for the LLM
            mine = robot_verbs(o.capability, o.mobile)
            if verb not in mine:
                out[n.id] = f"'{verb}' is not among {n.agent}'s own capability verbs ({', '.join(mine) or 'none'})"
        return out

    def _goal_of(self, nid: str) -> dict | None:
        """Follow a request's `enables` chain to the goal it ultimately serves, if any."""
        seen: set[str] = set()
        while nid and nid not in seen and nid in self.nodes:
            seen.add(nid)
            n = self.nodes[nid]
            if n.serves is not None and 0 <= n.serves < len(self.plans[n.agent].goals):
                return {"robot": n.agent, "index": n.serves, "text": self.plans[n.agent].goals[n.serves]}
            nid = n.enables
        return None

    def need_coverage(self) -> list[dict]:
        """Was each Stage 1 need_from_others met ANYWHERE in the final plan? Team-wide: robot A's need
        "bring drink" is met by robot B's linked request or by any robot's own step. Identical needs
        of several robots are one row. A metric only; never adds or removes a step.
            served  : an active step of any robot does it -- a linked request, a PASS / HELP, or a
                      LOCAL step -- with the same leading verb and a shared object word
            stepped : some step (active or not, any robot) was ever about it"""
        groups: dict[str, dict] = {}
        for agent, o in self.offers.items():
            for need in getattr(o, "need_from_others", None) or []:
                key = norm(need)
                groups.setdefault(key, {"need": need, "robots": []})["robots"].append(agent)
        rows = []
        for key, grp in groups.items():
            verb, obj = leading_verb(grp["need"]), object_words(grp["need"])

            def about(n: Node) -> bool:
                return bool(obj) and bool(obj & object_words(f"{n.text} {n.item or ''}"))

            ever = [n.id for n in self.nodes.values() if about(n)]
            served = [n.id for n in self.nodes.values() if self.active(n.id) and about(n)
                      and (leading_verb(n.text) == verb or n.type in PROVIDER_TYPES)
                      and (n.type not in REQUEST_TYPES or n.id in self.chosen)]
            rows.append({"need": grp["need"], "robots": grp["robots"], "stepped": bool(ever),
                         "served": bool(served), "evidence": served})
        return rows

    def state_coverage(self) -> list[dict]:
        """The Graph LLM's completed states re-checked on the FINAL graph (no execution, ids only):
            covered   : every step of its chain is still active
            broken    : some step of its chain was dropped / removed afterwards
            unplanned : the LLM named no step (nothing in the plan makes it)"""
        rows = []
        for x in self.states:
            alive = [i for i in x["by"] if self.active(i)]
            gone = [i for i in x["by"] if not self.active(i)]
            status = "unplanned" if not x["by"] else "broken" if gone else "covered"
            rows.append({"part": x["part"], "state": x["state"], "status": status, "evidence": alive,
                         "lost_steps": [{"step": i, "why": self.nodes[i].status_reason} for i in gone]})
        return rows

    def task_coverage(self, llm_parts) -> list[dict]:
        """The TASK's own requirements (split by the Graph LLM) and whether the FINAL plan still does
        them: the LLM names the steps before cleanup, so code re-checks them on the final graph.
            covered   : at least one named step is still active
            lost      : steps were named but all of them were dropped / removed afterwards
            unplanned : no step was named (nothing in the plan does it)"""
        rows = []
        for x in llm_parts or []:
            if not isinstance(x, dict) or not str(x.get("part") or "").strip():
                continue
            named = [str(i) for i in x.get("steps") or [] if str(i) in self.nodes]
            alive = [i for i in named if self.active(i)]
            gone = [i for i in named if not self.active(i)]
            status = "covered" if alive else "lost" if named else "unplanned"
            rows.append({"part": str(x["part"]).strip(), "status": status, "evidence": alive,
                         "lost_steps": [{"step": i, "why": self.nodes[i].status_reason} for i in gone]})
        return rows

    def orphan_pickups(self) -> list[str]:
        """LOCAL pick_up steps with no later use (move/put_down, or an answer built on them) in the
        same robot's own plan -- reported only, never auto-dropped."""
        out = []
        for p in self.plans.values():
            ids = [i for i in p.order if self.active(i)]
            for idx, nid in enumerate(ids):
                n = self.nodes[nid]
                if n.type != LOCAL or leading_verb(n.text) != "pick_up":
                    continue
                obj = object_words(f"{n.text} {n.item or ''}")
                if obj and not any(obj & object_words(f"{self.nodes[j].text} {self.nodes[j].item or ''}")
                                   for j in ids[idx + 1:]):
                    out.append(nid)
        return out

    # ------------------------------------------------------------ 4.2 analysis
    def analyse(self) -> dict:
        base = self.times() or {}
        if not base:
            self.violations.append("the plans without links already contain a cycle")
        self.cap_flags = self.capability_flags()
        reqs = [n for n in self.nodes.values() if self.active(n.id) and n.type in REQUEST_TYPES]
        provider_wanted: dict[str, list[str]] = {}
        for e in self.cand.values():
            provider_wanted.setdefault(e.src, []).append(e.dst)
        requests = []
        for r in reqs:
            cands = []
            for e in self.candidates_of(r.id):
                ok, why = self.body_ok(e)
                cyc = self.times([e]) is None
                pe = base.get(e.src, (0, 0))[1]
                rs = max(base.get(r.id, (0, 0))[0], pe)
                tt = (self.times([e]) or {}) if ok and not cyc else {}
                pa = self.nodes[e.src].agent
                p_end = max((tt[i][1] for i in self.plans[pa].order if i in tt), default=0)
                plan_end = max((v[1] for v in tt.values()), default=0)
                cands.append({"edge": e.id, "provider": self.nodes[e.src].brief(), "proposed_by": e.proposed_by,
                              "kappa": e.kappa, "provider_robot_ends": p_end, "plan_ends": plan_end,
                              "reasons": e.reasons, "body_ok": ok, **({"body_problem": why} if not ok else {}),
                              "creates_cycle": cyc, "provider_ends_at": pe, "request_starts_at": rs,
                              "also_candidate_for": [x for x in provider_wanted.get(e.src, []) if x != r.id]})
            lost = self.lost_if_unserved(r.id)
            tg = self.dag(self.tentative_links())
            answers = {e.src for e in self.cand.values() if e.dst == r.id}
            affected = sorted(x for x in (nx.descendants(tg, r.id) if r.id in tg else set())
                              if x not in lost and x not in answers)
            requests.append({"request": r.brief(), "candidates": cands, "if_unserved": lost, "affected": affected,
                             "serves_goal": self._goal_of(r.id)})
        unlinked = [self.nodes[n].brief() for n in self.nodes
                    if self.active(n) and self.nodes[n].type in PROVIDER_TYPES and n not in provider_wanted]
        # conflicts: one provider step wanted by several requests; the same object in several PASS / RECEIVE
        conflicts = [{"provider_step": p, "wanted_by": rs} for p, rs in provider_wanted.items() if len(rs) > 1]
        by_item: dict[tuple[str, str], list[str]] = {}
        for n in self.nodes.values():
            if self.active(n.id) and n.type in (PASS, RECEIVE) and n.item:
                by_item.setdefault((n.type, norm(n.item)), []).append(n.id)
        conflicts += [{"same_object": item, "type": t, "steps": ids} for (t, item), ids in by_item.items()
                      if len(ids) > 1]
        load = {}
        for a, p in self.plans.items():
            ids = [i for i in p.order if self.active(i)]
            load[a] = {"steps": len(ids),
                       "candidate_links_as_provider": sum(self.nodes[e.src].agent == a for e in self.cand.values()),
                       "ends_at_without_links": max((base[i][1] for i in ids if i in base), default=0)}
        self.analysis = {"requests": requests, "unlinked_offers": unlinked, "conflicts": conflicts, "load": load}
        return self.analysis

    def lost_if_unserved(self, rid: str) -> list[str]:
        """Steps that would be removed if this request stays unserved (its enables chain, one level of
        broken links included). Used only for the analysis; cleanup recomputes it on the real graph."""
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

    def tentative_links(self) -> list[Edge]:
        """For the summary only: every candidate that passes the rules, added one by one."""
        out: list[Edge] = []
        for e in self.cand.values():
            if self.active(e.src) and self.active(e.dst) and self.body_ok(e)[0] and self.times(out + [e]) is not None:
                out.append(e)
        return out

    def longest_chain(self, extra: list[Edge]) -> tuple[list[str], float]:
        t = self.times(extra) or {}
        if not t:
            return [], 0.0
        g = self.dag(extra)
        cur = max(t, key=lambda i: t[i][1])
        chain = [cur]
        while True:
            prev = [p for p in g.predecessors(cur) if abs(t[p][1] - t[cur][0]) < 1e-9]
            if not prev:
                break
            cur = max(prev, key=lambda p: t[p][1])
            chain.append(cur)
        return chain[::-1], max(v[1] for v in t.values())

    def graph_text(self) -> str:
        """The plan graph written as text for the Graph LLM (4.2 results inline)."""
        a = self.analysis or self.analyse()
        req_info = {r["request"]["id"]: r for r in a["requests"]}
        answers_for: dict[str, list[str]] = {}
        for e in self.cand.values():
            answers_for.setdefault(e.src, []).append(e.dst)
        lines = ["ROBOTS AND STEPS"]
        for aid, p in self.plans.items():
            x = self.cfg.agent(aid)
            own = sum(self.active(i) and self.nodes[i].origin == "plan" for i in p.order)
            ans = sum(self.active(i) and self.nodes[i].origin != "plan" for i in p.order)
            lines.append(f"{aid} ({x.profile.room}, {'mobile' if x.profile.mobile else 'FIXED'}) "
                         f"— {own} own steps, answered {ans} requests | {x.profile.embodiment}")
            st = self.offers[aid].room_state if aid in self.offers else []
            if st:
                lines.append("  room state (seen): " + "; ".join(st))
            lines.append("  goals: " + "  ".join(f"[{i}] {g}" for i, g in enumerate(p.goals)))
            for n in p.steps():
                if not self.active(n.id) or n.origin != "plan":
                    continue                   # answer steps are shown only under their request
                head = f"  {n.id} {n.type:<8} "
                if n.type == LOCAL and n.room and n.room != x.profile.room:
                    head += f"in the {n.room} | "
                if n.type == RECEIVE:
                    head += f"{n.item} <- {n.target} | "
                elif n.type == PASS:
                    head += f"{n.item} -> {n.target} | "
                elif n.type == HELP:
                    head += f"for {n.target} in the {self.cfg.room_of(n.target)} | "
                body = head + n.text
                if n.type == ASK_HELP and n.condition:
                    body += f"  (helper must: {n.condition})"
                if n.id in self.cap_flags:
                    body += f"  (!) capability mismatch: {self.cap_flags[n.id]}"
                if n.origin != "plan":
                    body += f"  [answer added in Stage 3 for {', '.join(answers_for.get(n.id, []))}]"
                lines.append(body)
                if n.id in req_info:
                    r = req_info[n.id]
                    cs = []
                    for c in r["candidates"]:
                        src = c["edge"].split("->")[0]
                        if not c["body_ok"] or c["creates_cycle"] or src in self.cap_flags:
                            cs.append(f"{src} (!) " + (c.get("body_problem") or self.cap_flags.get(src)
                                                       or "creates a cycle"))
                        else:
                            cs.append(f"{src} ({self.nodes[src].agent} ends {c['provider_robot_ends']:g} min, "
                                      f"plan {c['plan_ends']:g} min)")
                    if not cs:
                        lines.append("      answers: none")
                    for c, txt in zip(r["candidates"], cs):
                        an = self.nodes[c["edge"].split("->")[0]]
                        what = (f"{an.item} -> {an.target}" if an.type == PASS
                                else f"with {an.item}" if an.item else "")
                        if an.source:
                            what = f"{what} (from {an.source})".strip()
                        what = f"{what}: " if what else ""
                        here = self.cfg.room_of(an.agent)
                        where = ("same room" if here == self.cfg.room_of(n.agent)
                                 else f"travels from the {here.replace('_', ' ')}")
                        lines.append(f"      answer {txt.split(' ', 1)[0]} by {an.agent} [{an.type}] "
                                     f"({c['kappa']}; {where}) {what}{an.text}"
                                     + (f"  [{an.note}]" if an.note else "")
                                     + f"  {txt.split(' ', 1)[1] if ' ' in txt else ''}")
                    goal = f" | serves goal: {r['serves_goal']['robot']}.g{r['serves_goal']['index']} " \
                          f"{r['serves_goal']['text']}" if r.get("serves_goal") else ""
                    lines.append(f"      if unserved, removed: {', '.join(r['if_unserved'])}"
                                 + (f" | later steps that wait for it: {', '.join(r['affected'])}" if r["affected"] else "")
                                 + goal)
        tl = self.tentative_links()
        t = self.times(tl) or {}
        chain, ms = self.longest_chain(tl)
        ends = {aid: max((t[i][1] for i in p.order if i in t), default=0) for aid, p in self.plans.items()}
        same_obj = [c for c in a["conflicts"] if "same_object" in c]
        over = (f"  (!) over the deadline by {ms - self.cfg.deadline_min:g} min: remove duplicate work first"
                if ms > self.cfg.deadline_min else None)
        lines += ["", "GRAPH SUMMARY (if every valid candidate were used)",
                  f"  ends at: " + ", ".join(f"{k} {v:g} min" for k, v in ends.items())
                  + f" | makespan {ms:g} / deadline {self.cfg.deadline_min} min"] + ([over] if over else []) + [
                  f"  longest chain: {' -> '.join(chain) if chain else '-'}",
                  "  objects in several steps: " + ("; ".join(f"{c['same_object']} ({', '.join(c['steps'])})"
                                                          for c in same_obj) if same_obj else "none")]
        shared = self.shared_objects()
        lines.append("  POSSIBLY THE SAME WORK (the same object in steps of different robots; check them for "
                     "question 0): " + ("; ".join(f"{o}: {', '.join(ids)}" for o, ids in shared) if shared else "none"))
        return "\n".join(lines)

    def shared_objects(self) -> list[tuple[str, list[str]]]:
        """Code-made hint for the overlap check: SAME object AND SAME leading verb (from the offers
        and the steps), appearing in the own steps (not answers) of two or more robots. Grouping by
        verb too keeps different operations on the same object ("wash the plate" vs "put the plate
        on the table") from being hinted as duplicates. The LLM still decides if it is the same work;
        this only points at candidates."""
        vocab = {norm(v) for v in self.vocab if v} | {norm(n.item) for n in self.nodes.values() if n.item}
        vocab = {v for v in vocab if len(v) >= 3}
        out = []
        for obj in sorted(vocab):
            # skip uses as part of furniture / appliance names ("coffee table", "coffee machine")
            pat = re.compile(r"\b" + re.escape(obj) + r"s?\b(?!\s+(table|machine|maker|counter|shelf|cabinet|box)\b)")
            ids = [n.id for n in self.nodes.values()
                   if self.active(n.id) and n.origin == "plan" and (pat.search(norm(n.text)) or norm(n.item) == obj)]
            groups: dict[str, list[str]] = {}
            for i in ids:
                groups.setdefault(leading_verb(self.nodes[i].text), []).append(i)
            for verb, grp in groups.items():
                if len({self.nodes[i].agent for i in grp}) >= 2:
                    out.append((f"{verb} {obj}" if verb else obj, grp))
        return out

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
        if self.times([e]) is None:
            return "creates a cycle"
        e.decided_by = decided_by
        self.chosen[e.dst] = e
        self.decisions.append({"request": e.dst, "edge": e.id, "decided_by": decided_by,
                               "proposed_by": e.proposed_by, "reason": reason})
        return ""

    def _auto_order(self, sid: str, dup: str, log: EventLog, how: str) -> None:
        """A request dropped as a duplicate of `dup` may have been what a later step of its own robot
        was waiting on (need_of). Make that step wait for `dup` instead, so it is not scheduled
        before the equivalent work is done. Used for both kinds of duplicate drop."""
        n = self.nodes[sid]
        if n.type not in REQUEST_TYPES or not self.active(dup):
            return
        if n.type == RECEIVE and n.item and self.nodes[dup].agent != n.agent \
                and self.nodes[dup].type == RECEIVE:
            # the object goes to the other robot: this robot's later steps using it cannot happen
            words, order = object_words(n.item), self.plans[n.agent].order
            for i in order[order.index(sid) + 1:]:
                s = self.nodes[i]
                if self.active(i) and s.type == LOCAL and i not in self.protected \
                        and words & object_words(f"{s.text} {s.item or ''}"):
                    self._remove(i, f"uses {n.item}, which goes to {self.nodes[dup].agent} ({dup}), not to "
                                    f"{n.agent} ({sid} was dropped as a duplicate)", log)
            return
        need = self.need_of(sid)
        if not need or not self.active(need) or need == dup or self.nodes[need].agent == self.nodes[dup].agent \
                and self.plans[self.nodes[dup].agent].order.index(dup) < self.plans[self.nodes[dup].agent].order.index(need):
            return
        if any(e.src == dup and e.dst == need for e in self.orders):
            return
        e = Edge(dup, need, ORDER, reasons=[f"{sid} ({n.text}) was dropped as a duplicate of {dup} ({how}); "
                                            f"{need} was waiting on {sid}"], decided_by="rule")
        if self.times([e]) is None:
            log.log("graph", "rule", "order_skipped", edge=e.id, why="would create a cycle")
            return
        self.orders.append(e)
        log.log("graph", "rule", "order", edge=e.id, why=f"auto ({how})")

    def apply_llm(self, d: dict, log: EventLog) -> set[str]:
        """Apply the Graph LLM output in the order states (also_by) -> same_work -> drops -> choices -> orders. Returns the requests
        the LLM decided (link or null)."""
        decided: set[str] = set()

        def reject(kind: str, item, why: str):
            self.rejected.append({"kind": kind, "output": item, "why": why})
            log.log("graph", "rule", "rejected", kind=kind, why=why)

        # Completed states (the LLM thought the plan through): a step in a state's chain is kept.
        self.states, self.protected = [], {}
        for x in d.get("states") or []:
            if not isinstance(x, dict):
                continue
            part = str(x.get("part") or "").strip()
            state = str(x.get("state") or "").strip()
            if not (part or state):
                continue
            by = [str(i) for i in x.get("by") or [] if str(i) in self.nodes]
            also = [str(i) for i in x.get("also_by") or [] if str(i) in self.nodes]
            self.states.append({"part": part or state, "state": state, "by": by, "also_by": also})
            for i in by:
                if self.active(i):
                    self.protected.setdefault(i, state or part)

        def protected_drop(kind: str, sid: str, item) -> bool:
            if sid in self.protected:
                reject(kind, item, f"{sid} is in the chain of the state '{self.protected[sid]}' "
                                   f"(states win over drops)")
                return True
            return False

        # also_by: other steps that make a state again are duplicates of the state's chain
        for st in self.states:
            keep = next((i for i in reversed(st["by"]) if self.active(i)), None)
            for sid in st["also_by"]:
                if not keep or not self.active(sid) or sid in st["by"]:
                    continue
                if protected_drop("also_by", sid, st):
                    continue
                if (keep, sid) in self.cand or (sid, keep) in self.cand:
                    continue
                n = self.nodes[sid]
                why = f"duplicate of {keep}: makes the state '{st['state'] or st['part']}' again"
                n.status, n.status_reason = "dropped", why
                self.drops.append({"step": sid, "robot": n.agent, "type": n.type, "text": n.text, "why": why})
                log.log("graph", "llm", "drop", step=sid, by="also_by")
                self._auto_order(sid, keep, log, "also_by")

        # same_work: carry out the LLM's own "keep" decision. Every other step of a group is dropped
        # as a duplicate of the kept one, except a request and its own answer (they are a pair,
        # decided by the choices) and answer steps (decided by the choices too).
        for grp in d.get("same_work") or []:
            if not isinstance(grp, dict):
                continue
            keep = str(grp.get("keep") or "")
            ids = [str(i) for i in grp.get("steps") or []]
            if not keep or keep.lower() in ("none", "null"):
                self.ignored.append({"output": grp, "why": "same_work without keep: nothing to carry out (see drops)"})
                continue
            if keep not in ids or not self.active(keep):
                if ids:
                    reject("same_work", grp, f"keep={keep} is not an active step of the group")
                continue
            for sid in ids:
                if sid == keep or not self.active(sid) or self.nodes[sid].origin != "plan":
                    continue
                if protected_drop("same_work", sid, grp):
                    continue
                if (keep, sid) in self.cand or (sid, keep) in self.cand:
                    continue
                n = self.nodes[sid]
                why = f"duplicate of {keep} (same work, kept by the Graph LLM): {grp.get('what', '')}".strip()
                n.status, n.status_reason = "dropped", why
                self.drops.append({"step": sid, "robot": n.agent, "type": n.type, "text": n.text, "why": why})
                log.log("graph", "llm", "drop", step=sid, by="same_work")
                self._auto_order(sid, keep, log, "same_work")

        for x in d.get("drops") or []:
            x = x if isinstance(x, dict) else {}
            sid, why_kind = str(x.get("step") or ""), str(x.get("reason") or "").lower()
            if sid in self.nodes and self.nodes[sid].status == "dropped":
                self.ignored.append({"output": x, "why": f"{sid} was already dropped (also_by / same_work)"})
                continue
            if not self.active(sid):
                reject("drop", x, f"{sid} is not an active step")
                continue
            if protected_drop("drop", sid, x):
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
                    # nobody can serve it: that is a null choice, not a drop
                    if not isinstance(d.get("choices"), list):
                        d["choices"] = []
                    d["choices"].append({"request": sid, "edge": None,
                                         "reason": f"constraint: {x.get('why') or ''}".strip()})
                    self.corrections.append({"output": x, "fix": f"constraint drop of request {sid} read as choice null"})
                    log.log("graph", "rule", "corrected", request=sid, to="null")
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
            if why_kind == "duplicate":
                self._auto_order(sid, dup, log, "duplicate drop")

        for x in d.get("choices") or []:
            x = x if isinstance(x, dict) else {}
            rid, edge, reason = str(x.get("request") or "").strip(), x.get("edge"), str(x.get("reason") or "")
            is_null = edge is None or str(edge).strip().lower() in ("", "null", "none")
            e = None
            if not is_null:
                # The edge names exactly one candidate even when the "request" field is a slip
                # ("request": "r2_s2" with "edge": "r1_s2->r2_s3"): the edge wins.
                src, _, dst = str(edge).partition("->")
                src, dst = src.strip(), dst.strip()
                if dst and (src, dst) in self.cand:
                    e = self.cand[(src, dst)]
                elif (src, rid) in self.cand:
                    e = self.cand[(src, rid)]
                elif not dst:
                    hits = [c for c in self.cand.values() if c.src == src]
                    e = hits[0] if len(hits) == 1 else None
                if e is not None and e.dst != rid:
                    self.corrections.append({"output": x, "fix": f"request {rid or None} -> {e.dst} (taken from the edge)"})
                    log.log("graph", "rule", "corrected", request=rid, to=e.dst)
                    rid = e.dst
            if rid in self.nodes and self.nodes[rid].status == "dropped":
                self.ignored.append({"output": x, "why": f"{rid} was dropped in the same answer"})
                continue
            if not (self.active(rid) and self.nodes[rid].type in REQUEST_TYPES):
                reject("choice", x, f"{rid} is not an active request")
                continue
            if rid in decided:
                reject("choice", x, f"{rid} was already decided")
                continue
            if is_null:
                decided.add(rid)
                self.unresolved[rid] = f"Graph LLM chose no link: {reason}".strip()
                self.decisions.append({"request": rid, "edge": None, "decided_by": "graph_llm", "reason": reason})
                continue
            if e is None:
                reject("choice", x, f"{edge} is not a candidate link of {rid}")
                continue
            if not self.active(e.src):
                reject("choice", x, f"provider step {e.src} is not active")
                continue
            why = self.try_link(e, "graph_llm", reason)
            if why:
                reject("choice", x, why)
                self.choice_rejected[rid] = f"{e.id}: {why}"
                continue
            decided.add(rid)
            log.log("graph", "llm", "link", edge=e.id)

        self._mixed_chains(log)

        for x in d.get("orders") or []:
            x = x if isinstance(x, dict) else {}
            b, a = str(x.get("before") or ""), str(x.get("after") or "")
            if not (self.active(b) and self.active(a)):
                reject("order", x, "both steps must be active")
                continue
            if self.nodes[b].agent == self.nodes[a].agent:
                reject("order", x, f"both steps are {self.nodes[b].agent}'s: its own step order already sets this")
                continue
            e = Edge(b, a, ORDER, reasons=[str(x.get("reason") or "")], decided_by="graph_llm")
            if self.times([e]) is None:
                reject("order", x, "creates a cycle")
                continue
            self.orders.append(e)
            log.log("graph", "llm", "order", edge=e.id)
        return decided

    def _mixed_chains(self, log: EventLog) -> None:
        """A state's chain names its own request (linked to an answer outside the chain) and an answer
        that is linked to ANOTHER request outside the chain: the LLM linked two deliveries of the same
        state and mixed their ids. Keep the chain's own request (its earlier steps are in the chain);
        the other request is a duplicate of it, and the chain is read with the right answer."""
        for st in self.states:
            chain = set(st["by"])
            own = [r for r in st["by"] if r in self.chosen and self.active(r)]
            if not own:
                continue
            keep = own[0]
            right = self.chosen[keep].src
            for q, e in list(self.chosen.items()):
                if q == keep or q in chain or e.src not in chain or e.src == right or q in self.protected:
                    continue
                n = self.nodes[q]
                why = f"duplicate of {keep}: a second delivery of the state '{st['state'] or st['part']}'"
                n.status, n.status_reason = "dropped", why
                self.drops.append({"step": q, "robot": n.agent, "type": n.type, "text": n.text, "why": why})
                self.corrections.append({"output": st, "fix": f"state chain named {e.src} (answer of {q}); "
                                                             f"read as {right} (answer of {keep})"})
                del self.chosen[q]
                st["by"] = [right if i == e.src else i for i in st["by"]]
                self.protected.pop(e.src, None)
                self.protected.setdefault(right, st["state"] or st["part"])
                log.log("graph", "rule", "drop", step=q, why="mixed state chain")

    def _fallback(self, r: Node, log: EventLog, reason: str) -> list[str]:
        """Link `r` to the best candidate that passes the rules: the answer of the robot the request
        named (mutual) first, then the one with the earliest plan end (from the 4.2 analysis), then
        robot order. Returns [] when linked, else why each candidate failed."""
        ends = {c["edge"]: c.get("plan_ends", 0) for q in (self.analysis or {}).get("requests", [])
                if q["request"]["id"] == r.id for c in q["candidates"]}
        why_not = []
        for e in sorted(self.candidates_of(r.id), key=lambda e: (e.kappa != MUTUAL, ends.get(e.id, 1e9), e.src)):
            why = self.try_link(e, "rule_fallback", reason)
            if not why:
                log.log("graph", "rule", "link", edge=e.id, by="rule_fallback")
                return []
            why_not.append(f"{e.id}: {why}")
        return why_not or ["no candidate"]

    def apply_default(self, decided: set[str], log: EventLog, llm_used: bool = True) -> None:
        """Requests the Graph LLM did not decide.
        - with the Graph LLM: a request it explicitly set to null stays unserved (its decision). One it
          left out, or whose choice the rules rejected, gets the best candidate that passes the rules
          (rule_fallback), so an omission or a slip does not delete the work behind the request.
        - rules only (ablation): the first answer, in robot order, that passes the rules is taken"""
        for r in [n for n in self.nodes.values() if self.active(n.id) and n.type in REQUEST_TYPES]:
            if r.id in decided or r.id in self.chosen:
                continue
            cands = self.candidates_of(r.id)
            if llm_used:
                was = (f"the Graph LLM's choice was rejected ({self.choice_rejected[r.id]})"
                       if r.id in self.choice_rejected else "the Graph LLM did not decide this request")
                if cands:
                    why_not = self._fallback(r, log, f"{was}; best valid candidate by rule "
                                                     f"(mutual first, then earliest plan end)")
                    if not why_not:
                        continue
                    cause = f"{was}, and no candidate passed the rules ({'; '.join(why_not)})"
                else:
                    cause = "no robot answered this request, and the Graph LLM did not resolve it"
            else:
                why_not = []
                for e in sorted(cands, key=lambda e: e.src):
                    why = self.try_link(e, "rule", "first valid answer (rules only)")
                    if not why:
                        log.log("graph", "rule", "link", edge=e.id, by="rule")
                        break
                    why_not.append(f"{e.id}: {why}")
                else:
                    cause = ("no robot answered this request" if not cands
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
                    changed = True
            used = {e.src for e in self.chosen.values()} | set(self.chosen)
            removed = lambda i: bool(i) and i in self.nodes and self.nodes[i].status == "removed"
            for n in list(self.nodes.values()):
                if not self.active(n.id):
                    continue
                if n.type in PROVIDER_TYPES and removed(n.source):
                    changed |= self._remove(n.id, f"its object came from {n.source}, which was removed", log)
                    continue
                if n.type in PROVIDER_TYPES and removed(n.after):
                    # "after" was only a guessed wait (no stated source): drop the wait, keep the step
                    log.log("cleanup", "rule", "drop_wait", step=n.id, after=n.after)
                    n.after = None
                    changed = True
                if n.type in PROVIDER_TYPES and n.id not in used:
                    why = ("answer added in Stage 3, not chosen" if n.origin == FROM_STAGE3
                           else "central draft answer, not chosen" if n.origin == "center"
                           else "not linked to any request")
                    changed |= self._remove(n.id, why, log)
                elif n.type in REQUEST_TYPES and n.id not in self.chosen:
                    if n.origin == FROM_STAGE3:
                        why = "added in Stage 3 for a link that was not chosen"
                    else:
                        why = "request not served: " + self.unresolved.setdefault(n.id, "no link")
                    if self._remove(n.id, why, log):
                        changed = True
                        self._cascade(n, log)
        self._find_orphans()

    def _cascade(self, req: Node, log: EventLog) -> None:
        """An unserved request takes with it what cannot happen without it: the step it enables, and
        (RECEIVE) every later step of the same robot that uses the object it never gets. Work before
        the request is kept; a provider whose object came from a removed step goes in the next
        cleanup round."""
        if req.enables and self.active(req.enables):
            self._remove(req.enables, f"needs {req.id} ({req.type}), which was not served", log)
        if req.type != RECEIVE or not req.item:
            return
        words = object_words(req.item)
        order = self.plans[req.agent].order
        for i in order[order.index(req.id) + 1:]:
            s = self.nodes[i]
            if self.active(i) and s.type == LOCAL and words & object_words(f"{s.text} {s.item or ''}"):
                self._remove(i, f"uses {req.item}, which {req.id} ({req.type}) would have provided", log)

    def _find_orphans(self) -> None:
        """Report only (nothing is removed): active steps that some removed answer was built on
        (its "after" / "source") and that no active answer uses any more -- e.g. "fill the cup" after
        the delivery of the cup was removed. Kept so that no meaningful work is deleted silently."""
        refs: dict[str, list[str]] = {}
        for n in self.nodes.values():
            if n.type in PROVIDER_TYPES:
                for r in {n.after, n.source} - {None}:
                    refs.setdefault(r, []).append(n.id)
        self.orphaned = []
        for sid, users in refs.items():
            if sid in self.nodes and self.active(sid) and self.nodes[sid].type == LOCAL \
                    and not any(sid in x["by"] for x in self.states) \
                    and not any(self.active(u) for u in users) \
                    and any(self.nodes[u].status == "removed" for u in users):
                n = self.nodes[sid]
                self.orphaned.append({"step": sid, "robot": n.agent, "text": n.text,
                                      "was_used_by": users})

    # ------------------------------------------------------------ 4.6 schedule
    def schedule(self) -> None:
        # an ORDER whose step was removed means nothing any more (timing already ignored it)
        self.orders = [e for e in self.orders if self.active(e.src) and self.active(e.dst)]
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
                "candidates": [{"edge": e.id, "kind": e.kind, "proposed_by": e.proposed_by, "kappa": e.kappa,
                               "reasons": e.reasons} for e in self.cand.values()],
                "links": [{"edge": e.id, "kind": e.kind, "proposed_by": e.proposed_by, "kappa": e.kappa,
                          "decided_by": e.decided_by} for e in self.links()],
                "orders": [{"edge": e.id, "reason": e.reasons} for e in self.orders]}


# ================================================================================================
# Stage 4 entry
# ================================================================================================
RETRY_USER = """

RULE CHECK OF YOUR PREVIOUS ANSWER (attempt {n}). The rules applied your answer and found these
problems in the resulting plan:
{problems}

Your previous answer:
{previous}

Answer again with the whole JSON (same format). Fix these problems with your own states, same_work,
choices, drops and orders, and keep what was fine. There are no new steps: choose among the existing
ones. One object can be carried only once: when two chains deliver it, keep one and drop the other."""


def _origins(g: PlanGraph, e: Edge) -> set[str]:
    """Steps the object of link `e` comes from: the provider's source / after, and for a HELP the
    requester's own step just before its ASK_HELP (the one that made the object)."""
    p, r = g.nodes[e.src], g.nodes[e.dst]
    out = {x for x in (p.source, p.after) if x and x in g.nodes}
    if p.type == HELP:
        order = g.plans[r.agent].order
        before = [i for i in order[:order.index(r.id)] if g.nodes[i].type == LOCAL and g.active(i)]
        if before:
            out.add(before[-1])
    return out


def graph_problems(g: PlanGraph) -> tuple[list[str], list[str]]:
    """Code-checkable problems of an aligned graph, written for the Graph LLM's retry. Ids only, no
    task words. Returns (plan problems, output problems):
      plan  : deadline, broken state chains, one object carried by two links, requests the LLM left
              to the rules, requests left unserved
      output: LLM outputs the rules rejected or had to correct"""
    plan = []
    ms = g.makespan_min()
    if ms > g.cfg.deadline_min:
        plan.append(f"the plan takes {ms:g} min, over the deadline of {g.cfg.deadline_min} min")
    for r in g.state_coverage():
        if r["status"] == "broken":
            lost = "; ".join(f"{x['step']} ({x['why']})" for x in r["lost_steps"])
            plan.append(f"state '{r['state'] or r['part']}' is broken: its chain lost {lost}")
    links = g.links()
    for i, a in enumerate(links):
        for b in links[i + 1:]:
            shared = _origins(g, a) & _origins(g, b)
            pa, pb = g.nodes[a.src], g.nodes[b.src]
            if shared and object_words(f"{pa.text} {pa.item or ''}") & object_words(f"{pb.text} {pb.item or ''}"):
                plan.append(f"the object made by {', '.join(sorted(shared))} is carried twice: by link {a.id} "
                            f"and by link {b.id}")
    for e in links:
        if e.decided_by == "rule_fallback":
            plan.append(f"request {e.dst} was not decided by you; the rules linked {e.id}")
    for r, why in g.unresolved.items():
        if not why.startswith("Graph LLM chose no link"):
            plan.append(f"request {r} is not served: {why}")
    for x in g.drops:                      # a rule (not the LLM) dropped a request of a state's chain
        if "a second delivery of the state" in x["why"]:
            plan.append(f"the rules dropped {x['step']} ({x['text']}) as a second delivery, because a state "
                        f"chain named the answer of another request; if {x['step']} is a later step of the "
                        f"same chain, name its own answer in the chain")
    # the object a link carries is made by another robot's step that nothing makes it wait for
    dag = g.dag()
    for e in links:
        p = g.nodes[e.src]
        src = p.source if p.source in g.nodes and g.active(p.source) else None
        r = g.nodes[e.dst]
        if src is None and p.source in g.plans:          # source names a robot: its last step making the object
            words = object_words(f"{p.item or ''} {p.text}")
            order = g.plans[p.source].order
            # the requester's own steps after its request use what the link brings: they do not make it
            upto = order.index(r.id) if r.agent == p.source else len(order)
            made = [i for i in order[:upto] if g.active(i) and g.nodes[i].type == LOCAL
                    and words & object_words(f"{g.nodes[i].text} {g.nodes[i].item or ''}")]
            src = made[-1] if made else None
        if src and g.nodes[src].agent == r.agent and                 g.plans[r.agent].order.index(src) > g.plans[r.agent].order.index(r.id):
            src = None
        if src and g.nodes[src].agent != p.agent and src in dag and e.src in dag                 and not nx.has_path(dag, src, e.src):
            plan.append(f"{e.src} carries the object made by {src}, but nothing makes it wait for {src} "
                        f"(add an order {src} -> {e.src})")
    # a robot's later step uses an object whose RECEIVE was dropped / removed: it never gets it
    for n in g.nodes.values():
        if n.type != RECEIVE or g.active(n.id) or not n.item:
            continue
        words = object_words(n.item)
        gets = any(g.active(x.id) and x.agent == n.agent and x.type in (RECEIVE, LOCAL)
                   and words & object_words(f"{x.text} {x.item or ''}")
                   and g.plans[n.agent].order.index(x.id) < g.plans[n.agent].order.index(n.id)
                   for x in g.plans[n.agent].steps())
        if gets:
            continue
        order = g.plans[n.agent].order
        for i in order[order.index(n.id) + 1:]:
            x = g.nodes[i]
            if g.active(i) and x.type == LOCAL and words & object_words(f"{x.text} {x.item or ''}"):
                plan.append(f"{i} uses the {n.item}, but {n.id} (RECEIVE of it) is {g.nodes[n.id].status}: "
                            f"{n.agent} never gets it (drop {i} too, or keep {n.id})")
    output = []
    for x in g.rejected:
        o = x["output"] if isinstance(x["output"], dict) else {}
        same = x["kind"] == "choice" and any(e.id == str(o.get("edge") or "").replace(" ", "") for e in links)
        if not same:                       # the same link written twice is not a problem
            output.append(f"your {x['kind']} {json.dumps(x['output'], ensure_ascii=False)} was rejected: {x['why']}")
    output += [f"your output was read with a corrected id: {x['fix']}" for x in g.corrections]
    return list(dict.fromkeys(plan)), list(dict.fromkeys(output))


def _score(g: PlanGraph, plan: list[str], output: list[str], n_states_before: int) -> tuple[int, int]:
    """Lower is better: plan problems first (a state the previous answer named but this one leaves
    out counts as one), then rejected / corrected outputs."""
    return len(plan) + max(0, n_states_before - len(g.states)), len(output)


async def graph_alignment(cfg: TaskConfig, plans: dict[str, Plan], cand: dict[tuple[str, str], Edge],
                          offers: dict[str, Offer], llm: BaseLLM | None, log: EventLog,
                          retries: int = 0) -> PlanGraph:
    """Stage 4. With `retries` > 0 (experimental): when the rule check of the result finds plan problems,
    the Graph LLM is called again with those problems and its previous answer, on a fresh copy of the
    Stage 3 graph. The attempt with the lower score is kept (`_score`; a tie keeps the newer one)."""
    if llm is None or retries <= 0:
        return await _align_once(cfg, plans, cand, offers, llm, log)
    pristine = copy.deepcopy((plans, cand))
    g = await _align_once(cfg, plans, cand, offers, llm, log)
    plan, output = graph_problems(g)
    score = _score(g, plan, output, 0)
    attempts = [{"key": "graph", "problems": plan + output, "score": list(score), "kept": True}]
    for n in range(1, retries + 1):
        if not plan:                       # rejected / corrected outputs alone do not pay for a retry
            break
        probs = plan + output
        log.log("graph", "rule", "retry", attempt=n, problems=len(probs))
        p2, c2 = copy.deepcopy(pristine)
        fb = RETRY_USER.format(n=n, problems=chr(10).join(f"- {x}" for x in probs),
                               previous=json.dumps(g.report.get("graph_llm_output", {}), ensure_ascii=False))
        g2 = await _align_once(cfg, p2, c2, offers, llm, log, key=f"graph:retry{n}", feedback=fb)
        plan2, output2 = graph_problems(g2)
        score2 = _score(g2, plan2, output2, len(g.states))
        better = score2 <= score
        attempts.append({"key": f"graph:retry{n}", "problems": plan2 + output2, "score": list(score2), "kept": better})
        log.log("graph", "rule", "retry_done", attempt=n, problems=len(plan2 + output2),
                kept="retry" if better else "previous")
        if not better:
            break
        for x in attempts[:-1]:
            x["kept"] = False
        g, plan, output, score = g2, plan2, output2, score2
    g.report["graph_attempts"] = attempts
    return g


async def _align_once(cfg: TaskConfig, plans: dict[str, Plan], cand: dict[tuple[str, str], Edge],
                      offers: dict[str, Offer], llm: BaseLLM | None, log: EventLog,
                      key: str = "graph", feedback: str = "") -> PlanGraph:
    g = PlanGraph(cfg, plans, cand, offers)
    g.vocab = {x for o in offers.values() for x in o.room_items()}
    a = g.analyse()                                                    # 4.1 + 4.2
    log.log("graph", "rule", "analysed", requests=len(a["requests"]), candidates=len(cand),
            no_candidate=sum(not r["candidates"] for r in a["requests"]))
    makespan_before = max((v[1] for v in (g.times() or {}).values()), default=0)
    g.finish_coverage(None)
    coverage_before = list(g.coverage)                                 # baseline: before any Graph edits
    decided: set[str] = set()
    llm_out: dict = {}
    graph_text = g.graph_text()
    if llm is not None:                                                # 4.3
        user = GRAPH_USER.format(task=cfg.task, main_room=main_room_graph(cfg), deadline=cfg.deadline_min, graph=graph_text)
        llm_out = await llm.complete(GRAPH_SYSTEM, user + feedback, key=key)
        decided = g.apply_llm(llm_out, log)                            # 4.4 (LLM part)
    g.apply_default(decided, log, llm is not None)                     # 4.4 (undecided requests)
    g.cleanup(log)                                                     # 4.5
    g.schedule()                                                       # 4.6
    g.finish_coverage(None)                                            # goal coverage by rule (report only)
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

    def _cov_counts(rows: list[dict]) -> dict:
        return {"covered": sum(r["status"] == "covered" for r in rows),
                "partial": sum(r["status"] == "partial" for r in rows),
                "uncovered": sum(r["status"] == "uncovered" for r in rows)}

    n_dup = sum(d["why"].startswith("duplicate of") for d in g.drops)
    n_unneeded = sum(d["why"].startswith("unneeded:") for d in g.drops)
    n_constraint = sum(d["why"].startswith("constraint:") for d in g.drops)
    need_cov = g.need_coverage()
    task_cov = g.state_coverage() if g.states else \
        g.task_coverage(llm_out.get("task_parts") if isinstance(llm_out, dict) else None)
    collaboration_stats = {
        "n_requests": len(a["requests"]),
        "n_candidates_total": len(cand),
        "n_candidates_by_request": {r["request"]["id"]: len(r["candidates"]) for r in a["requests"]},
        "n_duplicate_candidate_groups": (len(llm_out.get("same_work") or []) if isinstance(llm_out, dict) else 0)
                                        + len(g.shared_objects()),
        "n_dropped_duplicate": n_dup, "n_dropped_unneeded": n_unneeded, "n_dropped_constraint": n_constraint,
        "n_capability_flags": len(g.cap_flags),
        "n_orphan_pickups": len(g.orphan_pickups()),
        "n_needs_total": len(need_cov), "n_needs_stepped": sum(r["stepped"] for r in need_cov),
        "n_needs_served": sum(r["served"] for r in need_cov),
        "task_parts_total": len(task_cov),
        "task_parts_covered": sum(r["status"] == "covered" for r in task_cov),
        "task_parts_lost": sum(r["status"] in ("lost", "broken") for r in task_cov),
        "task_parts_unplanned": sum(r["status"] == "unplanned" for r in task_cov),
        "goal_coverage_before": _cov_counts(coverage_before), "goal_coverage_after": _cov_counts(g.coverage),
        "makespan_before_min": makespan_before, "makespan_after_min": g.makespan_min(),
    }
    g.report = {
        "decisions": g.decisions,
        "unresolved_requests": [{"request": r, "robot": g.nodes[r].agent, "type": g.nodes[r].type,
                                 "text": g.nodes[r].text, "why": why} for r, why in g.unresolved.items()],
        "rejected_llm_outputs": g.rejected,
        "dropped": g.drops,
        "orders": [{"before": e.src, "after": e.dst, "reason": " ".join(e.reasons)} for e in g.orders],
        "removed": g.removed,
        "coverage": g.coverage,
        "violations": g.violations,
        "makespan_min": g.makespan_min(),
        "deadline_min": cfg.deadline_min,
        "graph_input": graph_text,
        "same_work": llm_out.get("same_work", []) if isinstance(llm_out, dict) else [],
        "same_work_still_active": open_overlaps,
        "duplicate_without_order": dup_no_order,
        "ignored_llm_outputs": g.ignored,
        "corrected_llm_outputs": g.corrections,
        "orphaned_steps": g.orphaned,
        "graph_llm_output": llm_out,
        "analysis": a,
        "capability_flags": [{"step": nid, "robot": g.nodes[nid].agent, "text": g.nodes[nid].text, "why": why}
                             for nid, why in g.cap_flags.items()],
        "orphan_pickups": g.orphan_pickups(),
        "need_from_others_coverage": need_cov,
        "task_coverage": task_cov,
        "collaboration_stats": collaboration_stats,
    }
    log.log("graph", "rule", "done", links=len(g.links()), unresolved=len(g.unresolved),
            dropped=len(g.drops), removed=len(g.removed), makespan=g.makespan_min())
    return g
