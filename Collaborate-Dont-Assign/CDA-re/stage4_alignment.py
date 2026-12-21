"""Stage 4 - Graph-based Plan Alignment (4.3 Graph LLM, 4.4 verification / clean-up / scheduling).

The Graph LLM only chooses among what the robots wrote (SELECT / ADOPT / MERGE / DROP / ORDER on
existing ids) and answers every order check. Code approves or rejects each operation; it never
replaces an LLM decision with another value. Hand-over orders are added by code (graph.py).

Verify-and-repair: after the first round, code checks the aligned plan (same work done more than
once, objects carried that nobody has or makes, hands over the limit, objects still held, steps after
the deadline, objects brought into one room that may be the same thing under other names, requests
with answers that nobody chose). If it finds a problem, the Graph LLM gets ONE repair round with the
current plan and the problem list, and may only SELECT (an undecided request) / DROP / MERGE / ORDER /
MATCH / UNSELECT existing steps. Code verifies
those operations the same way; problems that remain are reported as unresolved.
"""
from __future__ import annotations

from core import HANDLING_VERBS, PICK_VERBS, RELEASE_VERBS, Candidate, EventLog, Offer, Plan, TaskConfig, human, norm_name
from graph import CARRY_VERBS, PlanGraph, Removal, hands_over_limit, held_at_end, summary_text, traverse
from llm import BaseLLM, prompt

DROP_KINDS = ("duplicate", "unneeded", "constraint")


class Aligner:
    def __init__(self, cfg: TaskConfig, plans: dict[str, Plan], candidates: list[Candidate],
                 decisions: list[dict], log: EventLog, offers: dict[str, Offer] | None = None):
        self.cfg = cfg
        # what exists in the home, by the robots' own offers (has_items and can_do entries)
        self.offer_entries = [norm_name(x) for o in (offers or {}).values() for x in o.has_items + o.can_do]
        self.g = PlanGraph(cfg, plans, candidates, offers)
        self.log = log
        self.decisions = decisions
        self.selection: dict[str, str | None] = {}
        self.decided_by: dict[str, str] = {}
        self.select_reason: dict[str, str] = {}
        self.removed_ops: dict[str, Removal] = {}      # removals decided by MERGE / DROP
        self.drop_reasons: dict[str, str] = {}
        self.orders: list[tuple[str, str]] = []
        self.adopted: set[str] = set()
        self.adopt_log: dict[str, dict] = {}            # proposal -> {adopted, by, reason}
        self.check_answers: dict[str, dict] = {}        # order check id -> {answer, reason, status}
        self.batches: list[list[str]] = []
        self.capability_kept: list[dict] = []
        self.batch_answers: dict[str, dict] = {}        # batch id -> {together, reason, status}
        self.copy_answers: dict[str, dict] = {}         # copies check id -> {need, keep, reason, status}
        self.rejected: list[dict] = []
        self.select_rejected: dict[str, str] = {}   # request -> why its SELECT was rejected
        self.applied: list[dict] = []
        stage3_no = {}
        for d in decisions:
            if d.get("status") == "no":
                stage3_no.setdefault(d["request"], []).append({"robot": d["robot"], "reason": d["reason"]})
        self.stage3_no = stage3_no
        self.info = traverse(self.g, stage3_no)
        self.summary = summary_text(self.g, self.info)
        if cfg.deadline_min:
            self.summary = (f"DEADLINE: {cfg.deadline_min} minutes = time steps t=0..{cfg.deadline_min - 1}\n\n"
                            + self.summary)
        self.summary = cfg.main_room_line + "\n\n" + self.summary
        self.copy_of = {i: c["id"] for c in self.info["copies"] for ch in c["chains"] for i in ch["steps"]}
        self.round = "first"

    # ------------------------------------------------------------------ helpers
    def _reject(self, op: str, data: dict, why: str) -> None:
        if op == "select" and data.get("request") in self.g.requests:
            self.select_rejected.setdefault(data["request"], why)
        self.rejected.append({"op": op, "input": data, "why": why})
        self.log.add("stage4", "op_rejected", op=op, input=data, why=why)

    def _current(self, extra_sel=None, extra_removed=None, extra_orders=None, extra_adopt=None, extra_batch=None):
        sel = {q: None for q in self.g.requests}
        sel.update(self.selection)
        sel.update(extra_sel or {})
        rem = dict(self.removed_ops)
        rem.update(extra_removed or {})
        return self.g.scenario(sel, rem, self.orders + (extra_orders or []),
                               self.adopted | set(extra_adopt or []),
                               self.batches + ([extra_batch] if extra_batch else []))

    def _also_removed(self, rem: dict) -> list[str]:
        """Stage 2 steps that a MERGE / DROP would remove besides the steps it names
        (for example steps that come after a dropped step)."""
        before = set(self._current().removed)
        after = self._current(extra_removed=rem).removed
        return [i for i in after if i not in before and i not in rem and self.g.steps[i].origin == "plan"]

    def _alive_now(self, sid: str) -> bool:
        return sid in self.g.steps and sid not in self.removed_ops

    # ------------------------------------------------------------------ SELECT
    def try_select(self, qid: str, cand: str | None, reason: str, by: str) -> bool:
        data = {"request": qid, "candidate": cand}
        if qid not in self.g.requests:
            self._reject("select", data, "unknown request id")
            return False
        if qid in self.decided_by:
            self._reject("select", data, "request already decided")
            return False
        if cand is None:
            self.selection[qid] = None
            self.decided_by[qid], self.select_reason[qid] = by, reason
            self.applied.append({"op": "select", **data, "by": by, "reason": reason})
            return True
        ids = [c.answer for c in self.g.candidates[qid]]
        if cand not in ids:
            self._reject("select", data, "not a candidate of this request (the robot did not answer it)")
            return False
        a = self.g.steps[cand]
        for q2, c2 in self.selection.items():
            if c2 and self.g.steps[c2].type == "PASS" and a.type == "PASS" and self.g.steps[c2].robot == a.robot \
                    and self.g.steps[c2].keys & a.keys:
                self._reject("select", data, f"{a.object} is already given by {c2}")
                return False
        if self._current(extra_sel={qid: cand}).cycle:
            self._reject("select", data, "creates a cycle")
            return False
        self.selection[qid] = cand
        self.decided_by[qid], self.select_reason[qid] = by, reason
        self.applied.append({"op": "select", **data, "by": by, "reason": reason})
        return True

    # ------------------------------------------------------------------ ADOPT (proposals)
    def try_adopt(self, pid: str, adopt: bool, reason: str, by: str) -> bool:
        data = {"proposal": pid, "adopt": adopt}
        if pid not in self.g.proposals:
            self._reject("adopt", data, "not a proposal id")
            return False
        if pid in self.adopt_log:
            self._reject("adopt", data, "proposal already decided")
            return False
        if adopt and self._current(extra_adopt=[pid]).cycle:
            self._reject("adopt", data, "creates a cycle")
            return False
        if adopt:
            self.adopted.add(pid)
        self.adopt_log[pid] = {"adopted": adopt, "by": by, "reason": reason}
        self.applied.append({"op": "adopt", **data, "by": by, "reason": reason})
        return True

    # ------------------------------------------------------------------ MATCH
    def try_match(self, qid: str, sid: str, reason: str) -> bool:
        """The Graph LLM says a request is met by a step that is not one of its Stage 3 answers: a
        proposal, or another robot's own Stage 2 step that already does that work. Code checks that it
        is the same work (same objects, same room, same action), then pairs them like a selected answer."""
        data = {"request": qid, "step": sid}
        g = self.g
        if qid not in g.requests or not self._alive_now(qid):
            self._reject("match", data, "unknown or removed request")
            return False
        if self.selection.get(qid):
            self._reject("match", data, f"already answered by {self.selection[qid]}")
            return False
        q, s = g.requests[qid], g.steps.get(sid)
        listed = sid in self.info.get("match_candidates", {}).get(qid, [])
        if s is None:
            self._reject("match", data, "unknown step")
            return False
        if s.robot == q.robot:
            # the robot's own carrying meets its own RECEIVE: the request is covered by that step
            if not listed:
                self._reject("match", data, "not a match candidate of this request")
                return False
            rem = {qid: Removal("met by the robot's own step", qid, covered_by=sid)}
            if self._current(extra_removed=rem).cycle:
                self._reject("match", data, "creates a cycle")
                return False
            self.removed_ops.update(rem)
            self.drop_reasons[qid] = f"met by {sid} - {reason}"
            self.decided_by[qid], self.select_reason[qid] = "graph_llm", reason
            self.applied.append({"op": "match", **data, "by": "graph_llm", "reason": reason})
            self.log.add("stage4", "match", request=qid, step=sid, reason=reason)
            return True
        is_prop = sid in g.proposals
        if not is_prop and not (s.origin == "plan" and s.type == "LOCAL" and self._alive_now(sid)):
            self._reject("match", data, "only a proposal or another robot's own LOCAL step can be matched")
            return False
        if listed:
            pass                       # code already checked room and action; names may differ
        elif q.keys and not (q.keys & s.keys):
            self._reject("match", data, "different objects")
            return False
        elif q.type == "ASK_HELP":
            carry = {"bring", "carry", "deliver", "transport"}
            same = norm_name(s.verb) == norm_name(q.verb) or (norm_name(q.verb) == "bring" and norm_name(s.verb) in carry)
            if not same or s.room != q.room:
                self._reject("match", data, "not the same work (action or room differs)")
                return False
        elif not listed and not (is_prop and s.target == q.robot):
            self._reject("match", data, "a RECEIVE can only be matched with a proposal for the same robot")
            return False
        if self._current(extra_sel={qid: sid}, extra_adopt=[sid] if is_prop else None).cycle:
            self._reject("match", data, "creates a cycle")
            return False
        self.selection[qid] = sid
        self.decided_by[qid], self.select_reason[qid] = "graph_llm", reason
        if is_prop:
            self.adopted.add(sid)
            if not self.adopt_log.get(sid, {}).get("adopted"):
                self.adopt_log[sid] = {"adopted": True, "by": "graph_llm", "reason": f"(matched with {qid}) {reason}"}
        self.applied.append({"op": "match", **data, "by": "graph_llm", "reason": reason})
        self.log.add("stage4", "match", request=qid, step=sid, reason=reason)
        return True

    # ------------------------------------------------------------------ COPIES (same kind of object, different places)
    def _copy_guard(self, op: str, data: dict, ids: list[str]) -> bool:
        """Steps on one of several physical objects of the same kind are never merged or dropped one
        by one (that leaves a robot holding its object): the copies check decides for the whole chain."""
        hit = [i for i in ids if i in self.copy_of]
        if hit:
            self._reject(op, data, f"{hit[0]} handles one of several objects of the same kind in different places: "
                                   f"they are different objects. Answer copies check {self.copy_of[hit[0]]} instead")
        return bool(hit)

    def try_copies(self, cid: str, need: str, keep: str | None, reason: str) -> None:
        data = {"check": cid, "need": need, "keep": keep}
        c = next((x for x in self.info["copies"] if x["id"] == cid), None)
        if c is None:
            return self._reject("copies", data, "unknown copies check id")
        if self.copy_answers.get(cid, {}).get("status") == "applied":
            return self._reject("copies", data, "already answered")

        def no(why):
            self.copy_answers[cid] = {"need": need, "keep": keep, "reason": reason, "status": "rejected"}
            self._reject("copies", data, why)
        if need == "all":
            self.copy_answers[cid] = {"need": "all", "keep": None, "reason": reason, "status": "applied"}
            return
        robots = [ch["robot"] for ch in c["chains"]]
        if need != "one":
            return no('need must be "all" or "one"')
        if keep not in robots:
            return no(f"keep must be one of {', '.join(robots)}")
        ids = [i for ch in c["chains"] if ch["robot"] != keep for i in ch["steps"] if self._alive_now(i)]
        multi = [i for i in ids if len(self.g.steps[i].keys) > 1]
        if multi:
            return no(f"{', '.join(multi)} also handle other objects")
        for rid in {self.g.steps[i].robot for i in ids}:      # a robot left with nothing to do does not walk either
            rest = [s for s in self.g.plans[rid].steps if self._alive_now(s.id) and s.id not in ids]
            if all(s.is_move for s in rest):
                ids += [s.id for s in rest]
        rem = {i: Removal("dropped (one is enough)", i, bridge=True) for i in ids}
        if self._current(extra_removed=rem).cycle:
            return no("creates a cycle")
        extra = self._also_removed(rem)
        if extra:
            return no(f"would also remove {', '.join(extra)}")
        self.removed_ops.update(rem)
        for i in ids:
            self.drop_reasons[i] = reason
        self.copy_answers[cid] = {"need": "one", "keep": keep, "reason": reason, "status": "applied", "removed": ids}
        self.applied.append({"op": "copies", **data, "removed": ids, "reason": reason})
        self.log.add("stage4", "copies", check=cid, object=c["object"], keep=keep, removed=ids, reason=reason)

    # ------------------------------------------------------------------ MERGE / DROP / ORDER
    def try_merge(self, keep: str, drop: list[str], reason: str) -> None:
        data = {"keep": keep, "drop": drop}
        if not self._alive_now(keep):
            return self._reject("merge", data, "keep is not an existing step")
        if not drop or any(not self._alive_now(d) for d in drop):
            return self._reject("merge", data, "drop must list existing steps")
        if keep in drop:
            return self._reject("merge", data, "keep is also in drop")
        if self._copy_guard("merge", data, [keep] + drop):
            return
        k = self.g.steps[keep]
        for d in drop:
            s = self.g.steps[d]
            if s.origin == "stage3" or k.origin == "stage3":
                return self._reject("merge", data, "Stage 3 answers are chosen with select, not merged")
            if s.robot == k.robot:
                return self._reject("merge", data, "merge is for steps of different robots")
            if s.room != k.room:
                return self._reject("merge", data, f"{d} and {keep} are in different rooms, so they are not the same work")
        rem = {d: Removal("merged (same work)", d, covered_by=keep) for d in drop}
        if self._current(extra_removed=rem).cycle:
            return self._reject("merge", data, "creates a cycle")
        extra = self._also_removed(rem)
        if extra:
            return self._reject("merge", data, f"would also remove {', '.join(extra)}")
        self.removed_ops.update(rem)
        for d in drop:
            self.drop_reasons[d] = reason
        self.applied.append({"op": "merge", **data, "reason": reason})

    def try_drop(self, sid: str, kind: str, dup_of: str | None, reason: str) -> None:
        data = {"step": sid, "kind": kind, "duplicate_of": dup_of}
        st = self.g.steps[sid] if sid in self.g.steps else None
        if st is not None and st.proposal and not self.adopt_log.get(sid, {}).get("adopted"):
            # dropping a proposal that is not adopted means "do not adopt it": not an error
            if sid not in self.adopt_log:
                self.adopt_log[sid] = {"adopted": False, "by": "graph_llm", "reason": reason}
                self.applied.append({"op": "adopt", "proposal": sid, "adopt": False, "reason": f"(from drop) {reason}"})
            return
        if not self._alive_now(sid):
            return self._reject("drop", data, "not an existing step")
        if self.g.steps[sid].origin == "stage3":
            return self._reject("drop", data, "Stage 3 answers and proposals are chosen with select / adopt")
        if kind not in DROP_KINDS:
            return self._reject("drop", data, f"kind must be one of {DROP_KINDS}")
        if kind in ("duplicate", "unneeded") and self._copy_guard("drop", data, [sid]):
            return
        cov = None
        if kind == "duplicate":
            if not dup_of or not self._alive_now(dup_of) or dup_of == sid:
                return self._reject("drop", data, "duplicate needs duplicate_of = another existing step")
            if self.g.steps[dup_of].room != self.g.steps[sid].room:
                return self._reject("drop", data, f"{sid} and {dup_of} are in different rooms, so they are not the same work")
            cov = dup_of
        rem = {sid: Removal(f"dropped ({kind})", sid, covered_by=cov, bridge=kind != "duplicate")}
        if self._current(extra_removed=rem).cycle:
            return self._reject("drop", data, "creates a cycle")
        extra = self._also_removed(rem)
        if extra:
            return self._reject("drop", data, f"would also remove {', '.join(extra)}")
        self.removed_ops.update(rem)
        self.drop_reasons[sid] = reason
        self.applied.append({"op": "drop", **data, "reason": reason})

    def try_order(self, before: str, after: str, reason: str, op: str = "order",
                  same_robot_ok: bool = False) -> bool:
        data = {"before": before, "after": after}
        if not (self._alive_now(before) and self._alive_now(after)):
            self._reject(op, data, "both steps must exist")
            return False
        if self.g.steps[before].robot == self.g.steps[after].robot and not same_robot_ok:
            self._reject(op, data, "order is for steps of different robots")
            return False
        if self._current(extra_orders=[(before, after)]).cycle:
            self._reject(op, data, "creates a cycle")
            return False
        self.orders.append((before, after))
        self.applied.append({"op": op, **data, "reason": reason})
        return True

    def answer_check(self, cid: str, answer: str, reason: str) -> None:
        checks = {c["id"]: c for c in self.info["order_checks"]}
        if cid not in checks:
            return self._reject("order_check", {"check": cid}, "unknown order check id")
        if cid in self.check_answers:
            return self._reject("order_check", {"check": cid}, "already answered")
        c = checks[cid]
        if answer == "independent":
            self.check_answers[cid] = {"answer": "independent", "reason": reason, "status": "applied"}
            return
        if answer != "first":
            return self._reject("order_check", {"check": cid, "answer": answer},
                                'answer must be "first" or "independent"')
        # the delivery that is chosen now (selections and adoptions come before order checks)
        sel = {q: None for q in self.g.requests}
        sel.update(self.selection)
        chosen = [d["step"] for d in self.g.deliveries(sel, self.adopted) if d["step"] in c["deliveries"]]
        if not chosen:
            self.check_answers[cid] = {"answer": "first", "reason": reason, "status": "no delivery chosen"}
            return
        # also when the delivery is the same robot's own answer (R2 brings a chair, then R2 arranges chairs)
        ok = all([self.try_order(d, c["step"], reason, op="order_check", same_robot_ok=True)
                  for d in chosen if d != c["step"]])
        self.check_answers[cid] = {"answer": "first", "reason": reason, "status": "applied" if ok else "rejected"}

    # ------------------------------------------------------------------ requests nobody decided
    # ------------------------------------------------------------------ BATCH
    def try_batch(self, bid: str, together: bool, reason: str) -> None:
        """Do a run of one robot's same-action steps in one time step. Nothing is created or changed;
        the steps only share one t. Rejected if a member is no longer in the plan or if it makes a cycle."""
        b = next((x for x in self.info["batches"] if x["id"] == bid), None)
        if b is None:
            return self._reject("batch", {"batch": bid}, "unknown batch id")
        if bid in self.batch_answers:
            return self._reject("batch", {"batch": bid}, "already answered")
        if not together:
            self.batch_answers[bid] = {"together": False, "reason": reason, "status": "kept separate"}
            self.applied.append({"op": "batch", "batch": bid, "together": False, "reason": reason})
            return
        live = [i for i in b["steps"] if self._alive_now(i)]
        if len(live) < 2:     # merge / drop already removed its steps: nothing left to do together
            self.batch_answers[bid] = {"together": True, "reason": reason, "status": "steps dropped"}
            self.log.add("stage4", "batch_skipped", batch=bid, why="fewer than two of its steps are still in the plan")
            return
        if self._current(extra_batch=live).cycle:
            return self._reject("batch", {"batch": bid}, "doing these steps together creates a cycle")
        self.batches.append(live)
        self.batch_answers[bid] = {"together": True, "reason": reason, "status": "batched", "steps": live}
        self.applied.append({"op": "batch", "batch": bid, "together": True, "steps": live, "reason": reason})
        self.log.add("stage4", "batch", batch=bid, steps=live, reason=reason)

    def rule_capability(self) -> None:
        """Verification of the final plan: a step that breaks its robot's body (a fixed robot working
        in another room) cannot stay. If the Graph LLM left one, code drops it (bridged, so steps that
        only come after it are kept). If even that would remove other plan steps, it stays and is
        reported as unresolved."""
        for sid in self.g.ordered_ids():
            s = self.g.steps[sid]
            if not self._alive_now(sid) or s.origin != "plan" or sid in self._current().removed:
                continue
            if not any(f.startswith("capability:") for f in s.flags):
                continue
            rem = {sid: Removal("dropped (constraint, by rule)", sid, bridge=True)}
            extra = self._also_removed(rem)
            if self._current(extra_removed=rem).cycle or extra:
                self.capability_kept.append({"step": sid, "why": "would also remove " + ", ".join(extra)
                                             if extra else "creates a cycle"})
                continue
            self.removed_ops.update(rem)
            self.drop_reasons[sid] = "; ".join(f for f in s.flags if f.startswith("capability:"))
            self.log.add("stage4", "rule_drop", step=sid, why=self.drop_reasons[sid])

    def defaults(self) -> None:
        for b in self.info["batches"]:
            if b["id"] not in self.batch_answers:
                self.batch_answers[b["id"]] = {"together": False, "reason": "", "status": "not answered"}
        for pid in self.g.proposals:
            if pid not in self.adopt_log:
                self.adopt_log[pid] = {"adopted": False, "by": "unresolved", "reason": "Graph LLM made no decision"}
        for c in self.info["order_checks"]:
            if c["id"] not in self.check_answers:
                self.check_answers[c["id"]] = {"answer": None, "reason": "", "status": "not answered"}
        for c in self.info["copies"]:        # no answer: every object is kept (change as little as possible)
            if c["id"] not in self.copy_answers:
                self.copy_answers[c["id"]] = {"need": "all", "keep": None, "reason": "", "status": "not answered"}
        for qid in self.g.ordered_ids():
            if qid not in self.g.requests or qid in self.decided_by:
                continue
            if qid in self.select_rejected:      # the Graph LLM's choice was rejected: do not retry
                self.selection[qid] = None
                self.decided_by[qid] = "unresolved"
                self.select_reason[qid] = f"Graph LLM choice rejected: {self.select_rejected[qid]}"
                continue
            cs = self.g.candidates[qid]
            if len(cs) == 1 and cs[0].targeted:
                if not self.try_select(qid, cs[0].answer, "only candidate, addressed by the request", "rule_default"):
                    self.selection[qid] = None
                    self.decided_by[qid] = "unresolved"
                    self.select_reason[qid] = f"default choice rejected: {self.select_rejected[qid]}"
            else:
                why = "no candidates" if not cs else "Graph LLM made no decision"
                self.selection[qid] = None
                self.decided_by[qid] = "unresolved"
                self.select_reason[qid] = why

    def rules_only(self) -> None:
        """Ablation use_graph_llm=False: first candidate (robot number order) that passes the checks,
        every proposal that does not create a cycle, no merge / drop / order checks."""
        for pid in self.g.proposals:
            n_rej = len(self.rejected)
            if not self.try_adopt(pid, True, "rules only: adopt when valid", "rule_ablation"):
                del self.rejected[n_rej:]
                self.adopt_log[pid] = {"adopted": False, "by": "rule_ablation", "reason": "creates a cycle"}
        for qid in self.g.ordered_ids():
            if qid not in self.g.requests:
                continue
            ok = False
            for c in self.g.candidates[qid]:
                n_rej = len(self.rejected)
                if self.try_select(qid, c.answer, "first valid candidate (rules only)", "rule_ablation"):
                    ok = True
                    break
                del self.rejected[n_rej:]   # trying the next candidate is not a rejected LLM operation
                self.select_rejected.pop(qid, None)
            if not ok:
                self.selection[qid] = None
                self.decided_by[qid] = "unresolved"
                self.select_reason[qid] = "no candidates" if not self.g.candidates[qid] else "no valid candidate"

    # ------------------------------------------------------------------ LLM output
    def apply_llm(self, out: dict) -> None:
        def lst(k):
            v = out.get(k)
            return v if isinstance(v, list) else []
        for op in lst("select"):
            if not isinstance(op, dict):
                continue
            qid = str(op.get("request") or "").strip().upper()
            cand = op.get("candidate")
            cand = None if cand in (None, "", "null") else str(cand).strip().upper()
            self.try_select(qid, cand, str(op.get("reason") or ""), "graph_llm")
        for op in lst("adopt"):
            if isinstance(op, dict):
                pid = str(op.get("proposal") or "").strip().upper()
                self.try_adopt(pid, bool(op.get("adopt")), str(op.get("reason") or ""), "graph_llm")
        for op in lst("match"):
            if isinstance(op, dict):
                self.try_match(str(op.get("request") or "").strip().upper(),
                               str(op.get("step") or "").strip().upper(), str(op.get("reason") or ""))
        for op in lst("copies"):
            if isinstance(op, dict):
                keep = op.get("keep")
                self.try_copies(str(op.get("check") or "").strip().upper(), str(op.get("need") or "").strip().lower(),
                                None if keep in (None, "", "null") else str(keep).strip().upper(),
                                str(op.get("reason") or ""))
        for op in lst("merge"):
            if isinstance(op, dict):
                drop = op.get("drop") if isinstance(op.get("drop"), list) else [op.get("drop")]
                self.try_merge(str(op.get("keep") or "").upper(), [str(d or "").upper() for d in drop],
                               str(op.get("reason") or ""))
        for op in lst("drop"):
            if isinstance(op, dict):
                dup = op.get("duplicate_of")
                self.try_drop(str(op.get("step") or "").upper(), str(op.get("kind") or "").lower(),
                              None if dup in (None, "", "null") else str(dup).upper(), str(op.get("reason") or ""))
        for op in lst("order"):
            if isinstance(op, dict):
                self.try_order(str(op.get("before") or "").upper(), str(op.get("after") or "").upper(),
                               str(op.get("reason") or ""))
        for op in lst("batch"):
            if isinstance(op, dict):
                tg = op.get("together")
                tg = tg if isinstance(tg, bool) else str(tg).strip().lower() in ("true", "yes", "1")
                self.try_batch(str(op.get("batch") or "").strip().upper(), tg, str(op.get("reason") or ""))
        for op in lst("order_check"):
            if isinstance(op, dict):
                self.answer_check(str(op.get("check") or "").strip().upper(),
                                  str(op.get("answer") or "").strip().lower(), str(op.get("reason") or ""))

    # ------------------------------------------------------------------ verify-and-repair
    def _exists(self, k: str, s, sc) -> bool:
        """Some source of object k for carrying step s: a robot's offer names it, or a live step makes,
        handles or gives it (not only carries or asks for it), or s's robot receives it."""
        if any(f"_{k}_" in f"_{e}_" for e in self.offer_entries):
            return True
        for i in sc.alive:
            o = self.g.steps[i]
            if i == s.id or k not in o.keys:
                continue
            if o.type == "PASS" or (o.type == "RECEIVE" and o.robot == s.robot):
                return True
            if o.type == "LOCAL" and norm_name(o.verb) not in CARRY_VERBS:
                return True
        return False

    def problems(self) -> list[dict]:
        """Code check of the current aligned plan. Each problem: {kind, steps, text}."""
        g, sc = self.g, self._current()
        if sc.times is None:
            return []
        out = []
        tl = lambda i: (f"{i} ({g.steps[i].robot} {g.steps[i].type} {g.steps[i].verb} {g.steps[i].object}"
                        f" @{g.steps[i].room}, t={sc.times[i]})")
        copy_sets = [{i for ch in c["chains"] for i in ch["steps"]} for c in self.info["copies"]]
        groups: dict[tuple, list[str]] = {}
        for i in sc.alive:
            st = g.steps[i]
            if st.type in ("LOCAL", "HELP") and st.origin not in ("handover", "support") and st.keys:
                groups.setdefault((norm_name(st.verb), tuple(sorted(st.keys))), []).append(i)
        for (verb, _), ids in sorted(groups.items()):
            robots = {g.steps[i].robot for i in ids}
            if any(set(ids) <= cs for cs in copy_sets):     # different physical objects (see copies checks)
                continue
            if len(ids) >= 2 and (len(robots) >= 2 or verb not in HANDLING_VERBS):
                out.append({"kind": "duplicate", "steps": ids,
                            "text": "same work more than once: " + "; ".join(tl(i) for i in ids)})
        for i in sc.alive:
            st = g.steps[i]
            if st.type in ("LOCAL", "HELP") and st.origin not in ("handover", "support") and norm_name(st.verb) in CARRY_VERBS:
                miss = [k for k in sorted(st.keys) if not self._exists(k, st, sc)]
                if miss:
                    via = (f" (answer to {st.answers})" if st.answers else "") + (" (proposal)" if st.proposal else "")
                    out.append({"kind": "no_source", "steps": [i],
                                "text": f"{tl(i)}{via} carries {', '.join(human(k) for k in miss)}, "
                                        f"but no robot's offer or step has or makes it"})
        # objects that arrive in a room (carried there, or handled there after being handled elsewhere):
        # two of them may be the same thing under different names ("mug" / "warm drink")
        arrivals: dict[str, list[str]] = {}
        for i in sorted(sc.alive, key=lambda i: (sc.times[i], g.prio[i])):
            st = g.steps[i]
            if not st.keys or st.is_request or st.type == "RECEIVE" or st.origin in ("handover", "support"):
                continue
            away = st.room != self.cfg.robot(st.robot).room
            moved = ((norm_name(st.verb) in CARRY_VERBS or st.type == "PASS") and away) or (st.type != "PASS" and any(
                sc.times[o] < sc.times[i] and g.steps[o].keys & st.keys and g.steps[o].room != st.room
                for o in sc.alive))
            if moved and not any(g.steps[j].keys & st.keys for j in arrivals.get(st.room, [])):
                arrivals.setdefault(st.room, []).append(i)
        for room, ids in sorted(arrivals.items()):
            if len(ids) >= 2:
                out.append({"kind": "arrivals", "steps": ids,
                            "text": f"objects brought into the {human(room)}: " + "; ".join(tl(i) for i in ids)
                                    + ". Check whether two of them are the same thing under different names"
                                      " (for example a mug and a warm drink)"})
        for qid, q in g.requests.items():
            cs = [c.answer for c in g.candidates[qid]]
            if cs and self.decided_by.get(qid) == "unresolved" and qid not in self.select_rejected:
                out.append({"kind": "unmet", "steps": [qid],
                            "text": f"{qid} ({q.robot} {q.type} {q.verb} {q.object} @{q.room}) has answers "
                                    f"{', '.join(cs)} but none was chosen, so the request is not met"})
        for h in hands_over_limit(g, sc):
            out.append({"kind": "hands", "steps": [h["step"]],
                        "text": f"{h['robot']} holds {len(h['objects'])} objects at t={h['t']} "
                                f"({', '.join(human(o) for o in h['objects'])}); a robot has two hands"})
        for h in held_at_end(g, sc):
            out.append({"kind": "held", "steps": [h["step"]],
                        "text": f"{h['robot']} still holds {', '.join(human(o) for o in h['objects'])} at the end "
                                f"(picked up in {h['step']})"})
        # a robot lets go of an object (gives, carries, puts down) that it does not hold: it let go of
        # it before, or the step that picked it up is no longer in the plan
        for rid, plan in g.plans.items():
            own = [i for i in sorted(sc.alive, key=lambda i: (sc.times[i], g.prio[i])) if g.steps[i].robot == rid]
            picks = {k for s in plan.steps if s.type == "LOCAL" and norm_name(s.verb) in PICK_VERBS for k in s.keys}
            held, let_go = set(), {}
            for i in own:
                st, v = g.steps[i], norm_name(g.steps[i].verb)
                keys = g.steps[sc.handovers[i]].keys if i in sc.handovers else st.keys
                if st.type == "RECEIVE" or (st.type == "LOCAL" and v in PICK_VERBS):
                    held |= keys
                elif i in sc.handovers or st.type == "PASS" or (st.type in ("LOCAL", "HELP") and v in RELEASE_VERBS):
                    for k in sorted(keys - held):
                        why = (f"it let go of it in {let_go[k]}" if k in let_go else
                               "the step that picked it up is not in the plan" if k in picks else None)
                        if why:
                            out.append({"kind": "not_held", "steps": [i],
                                        "text": f"{tl(i)}: {rid} does not hold the {human(k)} then ({why})"})
                    if v not in CARRY_VERBS or st.type == "PASS" or i in sc.handovers:   # carrying keeps it in hand
                        for k in keys:
                            let_go[k] = i
                        held -= keys
        d = self.cfg.deadline_min
        late = sorted((i for i in sc.alive if d and sc.times[i] >= d and not g.steps[i].is_request),
                      key=lambda i: sc.times[i])
        if late:
            # what code can compute: the same plan with the requests spread over the robots that offered help
            hint = ""
            base = self.g.default_selection()
            alt = {q: (base[q] if a else None) for q, a in self.selection.items()}
            if alt != self.selection:
                sc2 = self._current(extra_sel=alt)
                if not sc2.cycle and sc2.makespan < sc.makespan:
                    hint = (f". Makespan now {sc.makespan}; with " + ", ".join(
                        f"{q} -> {a}" for q, a in alt.items() if a and a != self.selection.get(q))
                        + f" it is {sc2.makespan}")
            out.append({"kind": "deadline", "steps": late,
                        "text": f"after the deadline ({d} minutes = t=0..{d - 1}): " + "; ".join(tl(i) for i in late) + hint})
        return out

    def plan_text(self) -> str:
        g, sc = self.g, self._current()
        rows = []
        for i in sorted(sc.alive, key=lambda i: (sc.times[i], g.prio[i])):
            st = g.steps[i]
            note = (f" (answers {st.answers})" if st.answers else "") + \
                   (f" (proposal for {st.target})" if st.proposal else "") + \
                   (" (hand-over)" if st.origin == "handover" else "") + \
                   (" (added by code)" if st.origin == "support" else "")
            tgt = f" -> {st.target}" if st.type in ("PASS", "HELP") and st.target else ""
            rows.append(f"t={sc.times[i]} {i} {st.robot} {st.type} {st.verb} {st.object}{tgt} @{st.room}{note}")
        return "\n".join(rows) or "(empty)"

    def try_unselect(self, sid: str, reason: str) -> None:
        """Repair: take back a chosen answer (by request id or answer id) or an adopted proposal."""
        data = {"unselect": sid}
        qid = sid if sid in self.g.requests else next((q for q, a in self.selection.items() if a == sid), None)
        if qid and self.selection.get(qid):
            new_sel = {**self.selection, qid: None}
            before = set(self._current().removed)
            sel = {q: None for q in self.g.requests}
            sel.update(new_sel)
            after = self.g.scenario(sel, dict(self.removed_ops), self.orders, self.adopted, self.batches).removed
            extra = [i for i in after if i not in before and i != qid and self.g.steps[i].origin == "plan"]
            if self._current(extra_sel={qid: None}).cycle:
                return self._reject("unselect", data, "creates a cycle")
            self.selection[qid] = None
            self.decided_by[qid], self.select_reason[qid] = "graph_llm", f"(repair: answer taken back) {reason}"
            # steps that only used the delivered object leave with it (they are listed, not hidden)
            self.applied.append({"op": "unselect", "request": qid, "reason": reason, "also_removed": extra})
            return None
        if sid in self.adopted:
            self.adopted.discard(sid)
            self.adopt_log[sid] = {"adopted": False, "by": "graph_llm", "reason": f"(repair: taken back) {reason}"}
            self.applied.append({"op": "unselect", "proposal": sid, "reason": reason})
            return None
        return self._reject("unselect", data, "not a chosen answer, request with an answer, or adopted proposal")

    def apply_repair(self, out: dict) -> None:
        self.round = "repair"
        n = len(self.applied)
        late = any(p["kind"] == "deadline" for p in self.problems())
        for op in out.get("select") if isinstance(out.get("select"), list) else []:
            if not isinstance(op, dict):
                continue
            qid = str(op.get("request") or "").strip().upper()
            cand = op.get("candidate")
            cand = None if cand in (None, "", "null") else str(cand).strip().upper()
            if late and qid in self.g.requests and qid in self.decided_by and cand != self.selection.get(qid):
                # the plan is late: a decided request may get another answer, or none
                old = (self.selection.get(qid), self.decided_by.pop(qid), self.select_reason.get(qid, ""))
                if not self.try_select(qid, cand, str(op.get("reason") or ""), "graph_llm"):
                    self.selection[qid], self.decided_by[qid], self.select_reason[qid] = old
            elif cand and self.decided_by.get(qid) == "unresolved":   # only requests nobody decided
                self.decided_by.pop(qid)
                if not self.try_select(qid, cand, str(op.get("reason") or ""), "graph_llm"):
                    self.decided_by[qid] = "unresolved"
            else:
                self._reject("select", {"request": qid, "candidate": cand}, "repair select is only for an undecided request")
        allowed = {k: out.get(k) for k in ("copies", "drop", "merge", "order", "match")}
        self.apply_llm(allowed)
        for op in out.get("unselect") if isinstance(out.get("unselect"), list) else []:
            if isinstance(op, dict):
                self.try_unselect(str(op.get("step") or op.get("request") or "").strip().upper(),
                                  str(op.get("reason") or ""))
        for a in self.applied[n:]:
            a["round"] = "repair"

    # ------------------------------------------------------------------ final result
    def finish(self) -> dict:
        final = self._current()
        if final.cycle:      # every accepted operation was cycle-checked; this is only a guard
            self.log.add("stage4", "final_cycle", detail="dropping ORDER edges")
            self.orders = []
            self.batches = []
            final = self._current()
        alive = set(final.alive)
        g = self.g

        collaborations = []
        for qid in g.ordered_ids():
            if qid not in g.requests:
                continue
            q = g.requests[qid]
            chosen = self.selection.get(qid)
            merged_into = g.covered(qid, final.removed) if qid in final.removed else None
            collaborations.append({
                "request": qid, "requester": q.robot, "type": q.type, "verb": q.verb, "object": q.object,
                "target": q.target,
                "candidates": [{"answer": c.answer, "robot": c.provider, "targeted": c.targeted,
                                "reason": c.reason} for c in g.candidates[qid]],
                "stage3_no": self.stage3_no.get(qid, []),
                "selected": chosen if chosen in alive else None,
                "decided_by": self.decided_by.get(qid, "unresolved"),
                "reason": self.select_reason.get(qid, ""),
                "in_plan": qid in alive,
                "merged_into": merged_into,
            })

        not_selected, dropped = [], []
        for sid, r in final.removed.items():
            s = g.steps[sid]
            if s.origin in ("handover", "support"):   # follows its HELP answer; never reported on its own
                continue
            row = {"step": sid, "robot": s.robot, "text": f"{s.type} {s.verb} {s.object}", "why": r.why,
                   "covered_by": r.covered_by, "reason": self.drop_reasons.get(sid, "")}
            if r.why in ("candidate not selected", "proposal not adopted"):
                not_selected.append(row)
            else:
                dropped.append(row)
        proposals = []
        for pid, st in g.proposals.items():
            a = self.adopt_log.get(pid, {"adopted": False, "by": "unresolved", "reason": ""})
            proposals.append({"proposal": pid, "robot": st.robot, "for": st.target, "goal": st.for_goal,
                              "text": f"{st.verb} {st.object} @{st.room}", "proposal_reason": st.reason,
                              "adopted": a["adopted"] and pid in alive, "decided_by": a["by"],
                              "reason": a["reason"]})
        checks = []
        for c in self.info["order_checks"]:
            a = self.check_answers.get(c["id"], {"answer": None, "reason": "", "status": "not answered"})
            checks.append({**c, **a})

        batches = []
        for b in self.info["batches"]:
            a = self.batch_answers.get(b["id"], {"together": False, "reason": "", "status": "not answered"})
            done = [x for x in final.batches if set(x) <= set(b["steps"])]
            if a.get("status") == "batched" and not done:
                a = {**a, "status": "steps dropped"}
            batches.append({"batch": b["id"], "robot": b["robot"], "steps": b["steps"],
                            "batched": done[0] if done else [], **{k: v for k, v in a.items() if k != "steps"}})

        held = held_at_end(g, final)
        over_hands = hands_over_limit(g, final)
        unresolved = [{"kind": "rejected_op", **x} for x in self.rejected]
        for h in over_hands:
            unresolved.append({"kind": "hands", "step": h["step"], "robot": h["robot"], "objects": h["objects"],
                               "why": f"holds {len(h['objects'])} objects at t={h['t']} (two hands)"})
        for h in held:
            unresolved.append({"kind": "held", "step": h["step"], "robot": h["robot"], "objects": h["objects"],
                               "why": "picked up and never put down, carried or given"})
        for c in self.capability_kept:
            unresolved.append({"kind": "capability", "step": c["step"], "why": c["why"]})
        left = [p for p in self.problems() if p["kind"] != "arrivals"]   # arrivals are a check, not an error
        for pr in left:
            if pr["kind"] in ("duplicate", "no_source", "deadline"):
                unresolved.append({"kind": pr["kind"], "steps": pr["steps"], "why": pr["text"]})
        for b in batches:
            if b["status"] == "not answered":
                unresolved.append({"kind": "batch", "batch": b["batch"], "why": "not answered"})
        for c in checks:
            if c["status"] == "not answered":
                unresolved.append({"kind": "order_check", "check": c["id"], "why": "not answered"})
        for c in collaborations:
            if not c["in_plan"] and not c["merged_into"]:
                unresolved.append({"kind": "unmet_request", "request": c["request"],
                                   "why": c["reason"] or "request not met"})

        coverage, uncovered = [], []
        for r in self.cfg.robots:
            p = g.plans[r.id]
            for gi, goal in enumerate(p.goals):
                serving = [s.id for s in p.steps if s.serves == gi]
                live = [i for i in serving if i in alive]
                row = {"robot": r.id, "goal": gi, "text": goal}
                if p.helper:     # goal "help other robots": met by its answers / proposals in the plan
                    helps = [a.id for a in p.answers if a.id in alive]
                    row["status"] = "helping" if helps else "no help used"
                    row["helps"] = helps
                elif live:
                    row["status"] = "covered"
                else:
                    cov = next((g.covered(i, final.removed) for i in serving
                                if g.covered(i, final.removed)), None)
                    if cov:
                        row["status"], row["covered_by"] = "covered", cov
                    else:
                        row["status"] = "uncovered"
                        row["cause"] = "; ".join(f"{i}: {final.removed[i].why}" for i in serving) or "no step serves it"
                        uncovered.append(row)
                coverage.append(row)

        copies = [{**c, **self.copy_answers.get(c["id"], {"need": "all", "keep": None, "reason": "",
                                                           "status": "not answered"})}
                  for c in self.info["copies"]]
        self._current()      # the hand-over objects written on the graph are those of the final plan
        return {"scenario": final, "copies": copies, "collaborations": collaborations, "not_selected": not_selected,
                "proposals": proposals, "order_checks": checks, "auto_orders": final.auto_orders,
                "batches": batches, "handovers": final.handovers, "held": held, "over_hands": over_hands,
                "dropped": dropped, "unresolved": unresolved, "coverage": coverage,
                "uncovered": uncovered, "applied_ops": self.applied, "rejected_ops": self.rejected,
                "orders": self.orders, "selection": self.selection, "problems_left": left}


async def run_stage4(cfg: TaskConfig, plans: dict[str, Plan], candidates: list[Candidate],
                     decisions: list[dict], llm: BaseLLM, log: EventLog, use_graph_llm: bool = True,
                     offers: dict[str, Offer] | None = None) -> dict:
    al = Aligner(cfg, plans, candidates, decisions, log, offers)
    llm_out = None
    repair = {"problems": [], "llm_output": None}
    if use_graph_llm:
        llm_out = await llm.complete(prompt("graph_system"),
                                     prompt("graph_user", task=cfg.task, graph_summary=al.summary), key="graph")
        if llm_out is None:
            log.add("stage4", "invalid_json", detail="Graph LLM output unusable; no operations applied")
        else:
            al.apply_llm(llm_out)
        al.defaults()
        al.rule_capability()
        found = al.problems()
        repair["problems"] = found
        if found:
            dl = (f"{cfg.deadline_min} minutes = time steps t=0..{cfg.deadline_min - 1}"
                  if cfg.deadline_min else "none given")
            out2 = await llm.complete(prompt("repair_system"),
                                      prompt("repair_user", task=cfg.task, deadline=dl, main_room=cfg.main_room_line, plan=al.plan_text(),
                                             problems="\n".join(f"P{k}. [{p['kind']}] {p['text']}"
                                                                 for k, p in enumerate(found, 1))),
                                      key="repair")
            repair["llm_output"] = out2
            if out2 is None:
                log.add("stage4", "invalid_json", detail="repair output unusable; no operations applied")
            else:
                al.apply_repair(out2)
            log.add("stage4", "repair", found=len(found))
    else:
        al.rules_only()
        al.rule_capability()
    res = al.finish()
    repair["left"] = res["problems_left"]
    res.update({"graph": al.g, "summary": al.summary, "traversal": al.info, "llm_output": llm_out,
                "repair": repair})
    return res
