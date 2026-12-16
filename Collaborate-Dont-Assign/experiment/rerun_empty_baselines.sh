#!/usr/bin/env bash
# Re-run baseline results whose Joint Plan has 0 steps (empty). Tries each up to MAX_TRY times and stops at the
# first non-empty result. Runs one at a time (LaMMA-P uses a shared work folder).
# Usage (from experiment/):  bash rerun_empty_baselines.sh
# Key: OPENAI_API_KEY if set, else ../LaMMA-P/api_key.txt.
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN=1
MAX_TRY=3
LOG="rerun_empty_baselines.log"

# "n task method"  (add or remove lines to change what is re-run)
JOBS="
2 6 run_smart_llm
2 7 run_smart_llm
2 3 run_lamma_p
2 7 run_lamma_p
4 8 run_smart_llm
4 5 run_lamma_p
6 8 run_smart_llm
"

steps_of() {  # print number of step lines in the saved result (0 if missing)
  "$PY" - "$1" <<'EOF'
import json, re, sys
try:
    r = json.load(open(sys.argv[1], encoding="utf-8"))["raw_result"]
    print(len(re.findall(r"^\s*-\s*R\d+", r.get("joint_plan_text") or "", re.M)))
except Exception:
    print(0)
EOF
}

echo "=== start $(date '+%F %T')" | tee -a "$LOG"
echo "$JOBS" | while read -r n k s; do
  [ -z "${n:-}" ] && continue
  name="${s#run_}"; f="results/final/run${RUN}/${n}robot/abstract/task${k}/baseline_${name}.json"
  for try in $(seq 1 "$MAX_TRY"); do
    echo "--- n=${n} task${k}_abstract $s (try ${try})" | tee -a "$LOG"
    "$PY" "$s.py" --task "task${k}_abstract" --n-robots "$n" --run "$RUN" >> "$LOG" 2>&1
    c=$(steps_of "$f")
    echo "    steps=${c}" | tee -a "$LOG"
    [ "$c" -gt 0 ] && break
  done
  [ "$c" -gt 0 ] || echo "    STILL EMPTY after ${MAX_TRY} tries: n=${n} task${k} $s" | tee -a "$LOG"
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
