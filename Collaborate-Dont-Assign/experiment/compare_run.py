"""Compare every method of one run in one table (no LLM, no cost).

Reads results/final/RUN/4robot/abstract/task*/ (baseline_*.json, ours_cda.json) and measures every
method the same way, from its Joint Plan text (the common format the judge also reads):
  makespan  = number of time steps [t=...]
  steps     = number of step lines
  robots    = robots that have at least one step
  collab    = PASS/RECEIVE + HELP/ASK_HELP lines (counted per line); CDA only - the baselines have no tags,
              so their collaboration is read from the sentences (shown as "-")
plus cost from each result's metrics: LLM calls, total tokens, wall time.
Judge scores (TF / GF / SC / CQ, 0-5) are added with --judge <judge_v19 output>, whose spec names
are the result file names (see run_judge.sh); the scores are averaged over the judge repetitions.

usage (from experiment/):
  python compare_run.py --run 1                # writes results/final/run1/compare_4robot_abstract.md / .csv
  python compare_run.py --run testing --tasks 1 4
  python compare_run.py --run 1 --judge results/final/run1/judge_run1.json
"""
import argparse
import csv
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from joint_plan_format import parse_plan  # noqa: E402

METHODS = [("Central", "baseline_central"), ("Independent", "baseline_independent"),
           ("SMART-LLM", "baseline_smart_llm"), ("LaMMA-P", "baseline_lamma_p"), ("CDA (ours)", "ours_cda")]
COLLAB = {"PASS", "RECEIVE", "HELP", "ASK_HELP"}

ap = argparse.ArgumentParser()
ap.add_argument("--run", default="1", help='run number, or "testing"')
ap.add_argument("--n-robots", type=int, default=4)
ap.add_argument("--kind", default="abstract", choices=["abstract", "simple", "matthor"])
ap.add_argument("--tasks", type=int, nargs="+", default=list(range(1, 11)))
ap.add_argument("--judge", help="judge_v19.py output (spec names = result file names)")
ap.add_argument("--models", nargs="+", default=[],
                help="also show CDA run with these models (ours_cda__<model>.json, see run_models.sh)")
a = ap.parse_args()
METHODS += [(f"CDA ({m})", f"ours_cda__{m}") for m in a.models]


def task_dir(k) -> str:
    """abstract / simple: task<k>; matthor: the task name itself (mat_compound, mat_compound_9, ...)."""
    return k if a.kind == "matthor" else f"task{k}"

run_dir = "testing" if a.run == "testing" else f"run{a.run}"
if a.kind == "matthor":
    _mb = os.path.join(HERE, "results", "final", run_dir, f"{a.n_robots}robot", "matthor")
    a.tasks = sorted(os.listdir(_mb)) if os.path.isdir(_mb) else []
base = os.path.join(HERE, "results", "final", run_dir, f"{a.n_robots}robot", a.kind)


def measure(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    d = json.load(open(path, encoding="utf-8"))
    r = d.get("raw_result", d)
    steps = parse_plan(r.get("joint_plan_text", ""))
    m = r.get("metrics", {}) or {}
    tok = m.get("total_tokens") or (m.get("prompt_tokens", 0) + m.get("completion_tokens", 0))
    row = {"makespan": len({s["t"] for s in steps}), "steps": len(steps),
           "robots": len({s["robot"] for s in steps}),
           "collab": sum(1 for s in steps if s["tag"] in COLLAB) if any(s["tag"] for s in steps) else "-",
           "calls": m.get("llm_calls"), "tokens": tok, "sec": round(m.get("wall_time_sec") or 0, 1)}
    judge = d.get("llm_judge")
    if isinstance(judge, dict):
        for k, v in judge.items():
            if isinstance(v, (int, float)):
                row[f"judge_{k}"] = v
    return row


judge: dict[tuple, dict[str, list]] = {}       # (task, file) -> criterion -> scores
if a.judge:
    for key, res in json.load(open(a.judge, encoding="utf-8")).items():
        kind, t, _rep = key.split("|")
        if kind != a.kind or "scores" not in res:
            continue
        for f, sc in res["scores"].items():
            for c, v in sc.items():
                if isinstance(v, (int, float)):
                    judge.setdefault((int(t), f), {}).setdefault(c, []).append(v)

rows = []
for k in a.tasks:
    for name, f in METHODS:
        r = measure(os.path.join(base, task_dir(k), f"{f}.json"))
        if r is not None:
            for c, vs in judge.get((k, f), {}).items():
                r[f"judge_{c}"] = round(statistics.mean(vs), 2)
            rows.append({"task": k, "method": name, **r})
if not rows:
    raise SystemExit(f"no results under {base}")

cols = ["makespan", "steps", "robots", "collab", "calls", "tokens", "sec"]
cols += sorted({c for r in rows for c in r if c.startswith("judge_")})


def mean(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    return round(statistics.mean(vals), 1) if vals else "-"


out = [f"# {run_dir} / {a.n_robots} robots / {a.kind}", "",
       "## Mean over tasks", "", "| method | n | " + " | ".join(cols) + " |",
       "|---|---|" + "---|" * len(cols)]
for name, _ in METHODS:
    rs = [r for r in rows if r["method"] == name]
    if rs:
        out.append(f"| {name} | {len(rs)} | " + " | ".join(str(mean([r.get(c) for r in rs])) for c in cols) + " |")
out += ["", "## Per task", "", "| task | method | " + " | ".join(cols) + " |", "|---|---|" + "---|" * len(cols)]
for r in rows:
    out.append(f"| {r['task']} | {r['method']} | " + " | ".join(str(r.get(c, "-")) for c in cols) + " |")
missing = [(k, n) for k in a.tasks for n, f in METHODS
           if not os.path.exists(os.path.join(base, task_dir(k), f"{f}.json"))]
if missing:
    out += ["", "Missing: " + ", ".join(f"{task_dir(k)} {n}" for k, n in missing)]

text = "\n".join(out)
print(text)
stem = os.path.join(HERE, "results", "final", run_dir, f"compare_{a.n_robots}robot_{a.kind}")
open(stem + ".md", "w", encoding="utf-8").write(text + "\n")
with open(stem + ".csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=["task", "method"] + cols)
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in ["task", "method"] + cols})
print(f"\nsaved: {stem}.md / .csv")
