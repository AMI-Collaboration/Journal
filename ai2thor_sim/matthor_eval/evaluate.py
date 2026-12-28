"""MAT-THOR evaluation of the project's plans (all methods, same code, same scene, same ground truth).

  python evaluate.py --run run1 --n-robots 4                       # every MatThor task, every method
  python evaluate.py --tasks mat_compound_7 mat_complex_3 --methods ours_cda
  python evaluate.py --reuse-trace                                 # recompute metrics, no simulator

Reads   experiment/results/final/<run>/<n>robot/matthor/<task>/<method>.json  (raw_result.joint_plan_text)
Writes  .../matthor/<task>/eval_matthor/<method>.<mode>.json     one result per evaluation mode
        .../matthor/<task>/eval_matthor/<method>.trace.json      adapter output, every action, final state
        experiment/results/final/<run>/eval_matthor/{per_task.csv, summary.csv, summary.json}
Nothing of the planning pipeline or of the existing result files is changed.
"""
import argparse
import csv
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import adapter          # noqa: E402
import gt as gtmod      # noqa: E402
import metrics as M     # noqa: E402

METRIC_KEYS = ("SR_SMART_LLM", "SR_LAMMA_P", "TCR", "GCR", "RU", "Exe", "Eff")
SKIP_FILES = ("_io_log", "judge")


# ------------------------------------------------------------------ project side
def matthor_dir(run, n_robots):
    return os.path.join(gtmod.EXPERIMENT_DIR, "results", "final", run, f"{n_robots}robot", "matthor")


def methods_of(task_dir):
    out = {}
    for p in sorted(glob.glob(os.path.join(task_dir, "*.json"))):
        stem = os.path.splitext(os.path.basename(p))[0]
        if any(s in stem for s in SKIP_FILES):
            continue
        out[stem] = p
    return out


def plan_text_of(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    rr = d.get("raw_result") or {}
    return rr.get("joint_plan_text")


def n_agents_of(task_n, n_robots):
    t = next(t for t in gtmod.project_mat_tasks() if t["task_n"] == task_n)
    cfg = (t.get("configs") or {}).get(str(n_robots))
    return len(cfg) if cfg else n_robots


# ------------------------------------------------------------------ one (task, method)
def simulate(runner, floor_plan, n_agents, plan_text, seed):
    env = runner.start(floor_plan, n_agents, seed)
    plan = adapter.build(plan_text, env["scene_types"])
    trace, final = runner.execute(plan)
    steps = [{k: s[k] for k in ("t", "robot", "agent", "tag", "text", "kind", "why", "calls")} for s in plan["steps"]]
    stages = [[{"name": b["name"], "robot": b["robot"], "t": [b["start"], b["end"]]} for b in st["blocks"]]
              for st in plan["stages"]]
    return {"env": env, "simulator_stopped": runner.dead, "plan": {"steps": steps, "stages": stages, "code_plan": plan["code_plan"],
                                 "action_steps": plan["action_steps"], "makespan": plan["makespan"]},
            "trace": trace, "final_objects": final}


def score(run, mode, fields, max_trans):
    """Metrics of one executed plan in one mode. Values that cannot be computed are None with a reason."""
    plan, trace, final = run["plan"], run["trace"], run["final_objects"]
    reasons = {}
    no_trans = M.append_trans_ctr(plan["code_plan"])
    acting = [s for s in plan["steps"] if s["kind"] not in adapter.NO_ACTION]
    try:
        g = (M.gcr_original if mode == "original_code" else M.gcr_paper)(final, fields["object_states"])
        if g["GCR"] is None:
            reasons["GCR"] = g.get("GCR_null_reason")
    except Exception as e:
        g = {"GCR": None, "total_goal_conditions": None, "satisfied_goal_conditions": None, "unsatisfied_goals": []}
        reasons["GCR"] = f"object_states of the official record cannot be evaluated: {type(e).__name__}: {e}"
    x = M.exe_original(trace) if mode == "original_code" else M.exe_paper(trace, plan["steps"])
    if x["Exe"] is None:
        reasons["Exe"] = x["Exe_null_reason"]
    if not acting:
        ru, why = None, "the plan has no action, so it has no transition count"
    else:
        ru, why = M.ru_original(no_trans, fields["trans"], max_trans)
    if ru is None:
        reasons["RU"] = why
    s = M.success(g["GCR"], ru)
    for k in ("TCR", "SR_SMART_LLM", "SR_LAMMA_P"):
        if s[k] is None:
            reasons[k] = reasons.get("GCR") if g["GCR"] is None else "GCR is 1 but RU is not computable"
    metrics = {"SR_SMART_LLM": s["SR_SMART_LLM"], "SR_LAMMA_P": s["SR_LAMMA_P"], "TCR": s["TCR"],
               "GCR": g["GCR"], "RU": ru, "Exe": x["Exe"], "Eff": None}
    reasons["Eff"] = ("no public implementation of Eff exists (scripts/count_actions.py only counts parentheses); "
                      + ("see Eff_reconstructed" if mode == "paper_definition" else "not part of the original code"))
    if mode == "paper_definition":
        eff, why = M.eff_reconstructed(fields["min_trans"], plan["action_steps"])
        metrics["Eff_reconstructed"] = eff
        if eff is None:
            reasons["Eff_reconstructed"] = why
    details = {
        "total_goal_conditions": g["total_goal_conditions"],
        "satisfied_goal_conditions": g["satisfied_goal_conditions"],
        "attempted_actions": x["attempted_actions"], "successful_actions": x["successful_actions"],
        "ground_truth_transitions": fields["trans"], "max_transitions": max_trans,
        "actual_transitions": no_trans if acting else None,
        "ground_truth_action_steps": fields["min_trans"], "actual_action_steps": plan["action_steps"],
        "plan_makespan": plan["makespan"],
        "failed_actions": x["failed_actions"], "unsatisfied_goals": g["unsatisfied_goals"],
        "goal_checks": g.get("per_goal"),
        "navigation_failures": [a for a in trace if a["action"] == "GoToObject" and a["success"] is False],
        "unsupported_plan_steps": [{"t": s["t"], "robot": s["robot"], "text": s["text"], "why": s["why"]}
                                   for s in plan["steps"] if s["kind"] in ("unsupported", "official_noop")],
        "messages_not_evaluated": sum(s["kind"] == "communication" for s in plan["steps"]),
        "unresolved_object_names": sorted({str(p) for s in plan["steps"] for c in s["calls"] for p in c["unresolved"]}),
        "simulator_stopped": run.get("simulator_stopped"),
        "official_would_crash": any(a.get("official_would_crash") for a in trace),
        "RU_lamma_p_public_execute_plan_defaults": M.ru_lamma_p_public_defaults(no_trans) if acting else None,
    }
    return metrics, reasons, details


def evaluate(task_n, method, path, records, mapping, runner, args):
    row = mapping.get(task_n)
    base = {"task_id": task_n, "task_type": gtmod.task_type(task_n), "method": method,
            "robot_count": args.n_robots, "run": args.run,
            "floor_plan": f"FloorPlan{row['project_floor_plan']}" if row else None}
    why = None
    if row is None:
        why = "task is not in task.json"
    elif row["match"] == "none":
        why = "no official ground truth: " + (row["reason"] or "")
    elif row["match"] == "near" and args.strict_mapping:
        why = "command differs from the official one (near match) and --strict-mapping is set"
    text = plan_text_of(path)
    if why is None and text is None:
        why = "result file has no raw_result.joint_plan_text"
    out_dir = os.path.join(os.path.dirname(path), "eval_matthor")
    os.makedirs(out_dir, exist_ok=True)
    results = []
    if why:
        for mode in args.modes:
            results.append(dict(base, evaluation_mode=mode, evaluable=False, not_evaluable_reason=why,
                                metrics={k: None for k in METRIC_KEYS}, null_reasons={k: why for k in METRIC_KEYS},
                                details={}))
    else:
        rec = records[row["gt_id"]]
        fields = gtmod.gt_fields(rec["record"])
        trace_path = os.path.join(out_dir, f"{method}.trace.json")
        if (args.reuse_trace or args.resume) and os.path.exists(trace_path):
            with open(trace_path, encoding="utf-8") as f:
                run = json.load(f)
        else:
            run = simulate(runner, row["project_floor_plan"], n_agents_of(task_n, args.n_robots), text, args.seed)
            run.update(task_id=task_n, method=method, source_plan=os.path.relpath(path, gtmod.EXPERIMENT_DIR))
            with open(trace_path, "w", encoding="utf-8") as f:
                json.dump(run, f, indent=1, ensure_ascii=False)
        gt_info = {"gt_id": rec["gt_id"], "repo": rec["repo_url"], "commit": rec["commit"], "file": rec["file"],
                   "line": rec["line"], "parser": rec["parser"], "match": row["match"],
                   "official_task": row["official_task"], "project_task": row["project_task"],
                   "official_robot_list": fields["robot_list"], "max_trans_source": row.get("max_trans_source"),
                   "notes": fields["notes"]}
        for mode in args.modes:
            metrics, reasons, details = score(run, mode, fields, row.get("max_trans"))
            results.append(dict(base, evaluation_mode=mode, evaluable=True, metrics=metrics,
                                null_reasons={k: v for k, v in reasons.items() if v}, details=details,
                                ground_truth=gt_info,
                                environment={k: run["env"][k] for k in ("ai2thor_version", "seed", "n_agents",
                                                                        "initial_state_sha256")}))
    for r in results:
        with open(os.path.join(out_dir, f"{method}.{r['evaluation_mode']}.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1, ensure_ascii=False)
    return results


# ------------------------------------------------------------------ aggregation
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs)) if xs else None


def aggregate(results):
    """Per method x evaluation mode x robot count x task type (and ALL). Every mean comes with its
    denominator; RU and Eff are also given on successful executions only (LaMMA-P V-B)."""
    rows = []
    keys = sorted({(r["method"], r["evaluation_mode"], r["robot_count"]) for r in results})
    for method, mode, n in keys:
        mine = [r for r in results if (r["method"], r["evaluation_mode"], r["robot_count"]) == (method, mode, n)]
        for ttype in sorted({r["task_type"] for r in mine}) + ["ALL"]:
            rs = [r for r in mine if ttype == "ALL" or r["task_type"] == ttype]
            ev = [r for r in rs if r["evaluable"]]
            row = {"method": method, "evaluation_mode": mode, "robot_count": n, "task_type": ttype,
                   "n_tasks": len(rs), "n_evaluable": len(ev)}
            for k in ("SR_SMART_LLM", "SR_LAMMA_P", "TCR", "GCR", "RU", "Exe"):
                vals = [r["metrics"][k] for r in ev if r["metrics"][k] is not None]
                row[k] = _mean(vals)
                row[f"{k}_n"] = len(vals)
            for k in ("SR_SMART_LLM", "SR_LAMMA_P"):
                row[f"{k}_successes"] = sum(r["metrics"][k] == 1 for r in ev)
            ok = [r for r in ev if r["metrics"]["SR_LAMMA_P"] == 1]
            ru_ok = [r["metrics"]["RU"] for r in ok if r["metrics"]["RU"] is not None]
            row["RU_on_successful"], row["RU_on_successful_n"] = _mean(ru_ok), len(ru_ok)
            row["Eff"] = None
            if mode == "paper_definition":
                pairs = [(r["details"]["ground_truth_action_steps"], r["details"]["actual_action_steps"]) for r in ok
                         if r["details"]["ground_truth_action_steps"] is not None and r["details"]["actual_action_steps"]]
                row["Eff_reconstructed"] = (sum(a for a, _ in pairs) / sum(b for _, b in pairs)) if pairs else None
                row["Eff_reconstructed_n"] = len(pairs)
                tp = [(r["details"]["ground_truth_transitions"] + 1, r["details"]["actual_transitions"]) for r in ok
                      if r["details"]["ground_truth_transitions"] is not None and r["details"]["actual_transitions"]]
                row["RU_LAMMA_P_reconstructed"] = (sum(a for a, _ in tp) / sum(b for _, b in tp)) if tp else None
                row["RU_LAMMA_P_reconstructed_n"] = len(tp)
            rows.append(row)
    return rows


def write_tables(results, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    per_task = []
    for r in results:
        d, m = r.get("details") or {}, r["metrics"]
        per_task.append({
            "task_id": r["task_id"], "task_type": r["task_type"], "method": r["method"],
            "robot_count": r["robot_count"], "floor_plan": r["floor_plan"], "evaluation_mode": r["evaluation_mode"],
            "evaluable": r["evaluable"], **{k: m.get(k) for k in METRIC_KEYS},
            "Eff_reconstructed": m.get("Eff_reconstructed"),
            **{k: d.get(k) for k in ("total_goal_conditions", "satisfied_goal_conditions", "attempted_actions",
                                     "successful_actions", "ground_truth_transitions", "max_transitions",
                                     "actual_transitions", "ground_truth_action_steps", "actual_action_steps")},
            "n_unsupported_plan_steps": len(d.get("unsupported_plan_steps") or []),
            "unresolved_object_names": "; ".join(d.get("unresolved_object_names") or []),
            "null_reasons": json.dumps(r.get("null_reasons") or {}, ensure_ascii=False) if r["evaluable"]
            else r.get("not_evaluable_reason"),
        })
    summary = aggregate(results)
    for name, rows in (("per_task.csv", per_task), ("summary.csv", summary)):
        cols = []
        for row in rows:
            cols += [k for k in row if k not in cols]
        with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "per_task": per_task}, f, indent=1, ensure_ascii=False)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="run1")
    ap.add_argument("--n-robots", type=int, default=4)
    ap.add_argument("--tasks", nargs="*", help="task names (default: every mat_* folder)")
    ap.add_argument("--methods", nargs="*", help="result file stems, e.g. ours_cda baseline_lamma_p (default: all)")
    ap.add_argument("--modes", nargs="*", default=list(M.MODES), choices=M.MODES)
    ap.add_argument("--seed", type=int, default=0, help="robot start positions (same for every method)")
    ap.add_argument("--nav", default="expert", choices=["expert", "teleport"],
                    help="expert = ObjectNavExpertAction as in the original; teleport = jump to the goal node")
    ap.add_argument("--strict-mapping", action="store_true", help="skip tasks whose command differs from the official text")
    ap.add_argument("--reuse-trace", action="store_true", help="recompute metrics from saved traces, no simulator")
    ap.add_argument("--resume", action="store_true",
                    help="simulate only the runs that have no saved trace yet (continue an interrupted evaluation)")
    args = ap.parse_args(argv)

    records, mapping = gtmod.load()
    root = matthor_dir(args.run, args.n_robots)
    tasks = args.tasks or sorted(n for n in os.listdir(root) if n.startswith("mat_") and os.path.isdir(os.path.join(root, n)))
    runner = None
    if not args.reuse_trace:
        from executor import ThorRunner
        runner = ThorRunner(nav=args.nav)
    results = []
    try:
        for task_n in tasks:
            found = methods_of(os.path.join(root, task_n))
            for method, path in found.items():
                if args.methods and method not in args.methods:
                    continue
                rs = evaluate(task_n, method, path, records, mapping, runner, args)
                results += rs
                for r in rs:
                    m = r["metrics"]
                    print(f"{task_n:16} {method:18} {r['evaluation_mode']:16} " +
                          " ".join(f"{k}={'-' if m[k] is None else round(m[k], 3)}" for k in METRIC_KEYS[:-1]), flush=True)
    finally:
        if runner:
            runner.stop()
    if not args.tasks and not args.methods:
        out_dir = os.path.join(gtmod.EXPERIMENT_DIR, "results", "final", args.run, "eval_matthor")
    else:
        out_dir = os.path.join(gtmod.EXPERIMENT_DIR, "results", "final", args.run, "eval_matthor", "partial")
    summary = write_tables(results, out_dir)
    print("\nwrote", out_dir)
    for row in summary:
        if row["task_type"] == "ALL":
            print(row["method"], row["evaluation_mode"], {k: (None if row[k] is None else round(row[k], 3))
                                                           for k in ("SR_SMART_LLM", "SR_LAMMA_P", "GCR", "RU", "Exe")},
                  f"evaluable {row['n_evaluable']}/{row['n_tasks']}")
    return results


if __name__ == "__main__":
    main()
