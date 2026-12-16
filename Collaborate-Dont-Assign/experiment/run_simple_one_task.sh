#!/usr/bin/env bash
# One simple task, all five methods (Central, Independent, SMART-LLM, LaMMA-P, CDA), one robot count.
# Results: results/final/run{RUN}/{N}robot/simple/task{K}/ (baseline_*.json, ours_cda.json)
# Usage (from experiment/):
#   bash run_simple_one_task.sh 1 4              # simple task1, 4 robots
#   bash run_simple_one_task.sh 1 4 --dry-run    # no API call, inputs only
# Key: OPENAI_API_KEY if set, else ../LaMMA-P/api_key.txt. Runs one method at a time (LaMMA-P shares a work folder).
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
K="${1:?task number}"; N="${2:?robot count}"; EXTRA="${3:-}"
RUN=1
LOG="run_simple_task${K}_n${N}.log"

echo "=== start $(date '+%F %T') task${K}_simple n=${N} $EXTRA" | tee -a "$LOG"
for s in run_central run_independent run_smart_llm run_lamma_p run_cda; do
  echo "--- task${K}_simple n=${N} $s" | tee -a "$LOG"
  if [ "$s" = "run_cda" ]; then Q="--quiet"; else Q=""; fi
  if "$PY" "$s.py" --task "task${K}_simple" --n-robots "$N" --run "$RUN" $Q $EXTRA >> "$LOG" 2>&1; then
    echo "    ok" | tee -a "$LOG"
  else
    echo "    FAILED (see $LOG)" | tee -a "$LOG"
  fi
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
