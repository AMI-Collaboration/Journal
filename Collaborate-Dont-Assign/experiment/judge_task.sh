#!/usr/bin/env bash
# LLM judge for one task (or several), all five methods in one call, result saved INTO the task folder:
#   results/final/run{RUN}/{N}robot/{KIND}/task{T}/judge.json   (overwritten on every run)
# Usage (from experiment/):
#   bash judge_task.sh RUN KIND TASK N
#   bash judge_task.sh 1 abstract 1 4          # run1, abstract task1, 4 robots
#   bash judge_task.sh 1 simple 1 2            # run1, simple task1, 2 robots
#   bash judge_task.sh 1 abstract 1,2,3 4      # several tasks (each saved in its own folder)
#   bash judge_task.sh 1 abstract all 4        # task1~10
# Key: GEMINI_API_KEY if set, else ../LaMMA-P/gemini_api_key.txt. Methods with no result file are skipped.
# Optional: REPS=2 (default 1; with more than one repetition the scores are means, so not integers), JUDGE_NAME=other.json (default judge.json).
set -u
cd "$(dirname "$0")"
if [ $# -ne 4 ]; then
  echo "usage: bash judge_task.sh RUN KIND(abstract|simple) TASK(1|1,2,3|all) N(2|4|6)" >&2
  echo "  e.g. bash judge_task.sh 1 abstract 1 4" >&2
  exit 2
fi
RUN="$1"; KIND="$2"; TASK="$3"; N="$4"
case "$KIND" in abstract|simple) ;; *) echo "KIND must be abstract or simple, got '$KIND'" >&2; exit 2;; esac
case "$N" in 2|4|6|8) ;; *) echo "N must be 2, 4, 6 or 8, got '$N'" >&2; exit 2;; esac
if [ "$TASK" = "all" ]; then TASKS="1 2 3 4 5 6 7 8 9 10"; else TASKS="${TASK//,/ }"; fi
if [ -z "${GEMINI_API_KEY:-}" ] && [ ! -f ../LaMMA-P/gemini_api_key.txt ]; then
  echo "GEMINI_API_KEY is not set. Run: export GEMINI_API_KEY=..." >&2
  exit 1
fi

../.venv/bin/python judge_v19.py --kinds "$KIND" --tasks $TASKS --n-robots "$N" \
  --reps "${REPS:-1}" --out-per-task --judge-name "${JUDGE_NAME:-judge.json}" --specs \
  baseline_central=run${RUN}:baseline_central \
  baseline_independent=run${RUN}:baseline_independent \
  baseline_smart_llm=run${RUN}:baseline_smart_llm \
  baseline_lamma_p=run${RUN}:baseline_lamma_p \
  ours_cda=run${RUN}:ours_cda 2>&1 | grep -E "^saved|rror|Traceback"

# scores only (mean over the repetitions), one table per task
../.venv/bin/python - "$RUN" "$KIND" "$N" "${JUDGE_NAME:-judge.json}" $TASKS <<'EOF'
import json, os, sys
run, kind, n, name, *tasks = sys.argv[1:]
C = ["TF", "GF", "SC", "CQ"]
for t in tasks:
    p = f"results/final/run{run}/{n}robot/{kind}/task{t}/{name}"
    if not os.path.exists(p):
        continue
    agg = {}
    for v in json.load(open(p, encoding="utf-8")).values():
        for m, s in v.get("scores", {}).items():
            agg.setdefault(m, {c: [] for c in C})
            for c in C:
                agg[m][c].append(s[c])
    print(f"\n== run{run} {kind} task{t}, {n} robots   ({p})")
    print(f"{'method':22}" + "  ".join(f"{c:>4}" for c in C) + "   mean")
    for m, s in sorted(agg.items(), key=lambda x: -sum(sum(v) / len(v) for v in x[1].values())):
        avg = [sum(s[c]) / len(s[c]) for c in C]
        print(f"{m:22}" + "  ".join(f"{int(x):4d}" if x == int(x) else f"{x:4.1f}" for x in avg) + f"   {sum(avg)/4:.2f}")
EOF
