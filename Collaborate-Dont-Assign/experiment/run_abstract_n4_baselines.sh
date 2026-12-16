#!/usr/bin/env bash
# abstract task1~10, n=4, run 1: Central, Independent, SMART-LLM, LaMMA-P (baselines only, no CDA).
# Needs OPENAI_API_KEY in the environment. Results: results/final/run1/4robot/abstract/task{K}/
# A failed run is logged and the batch goes on. Usage (from experiment/):
#   export OPENAI_API_KEY=...
#   bash run_abstract_n4_baselines.sh                              # all four
#   bash run_abstract_n4_baselines.sh run_central run_independent  # only these
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN=1
LOG="run_abstract_n4_baselines.log"
# Methods to run (default: all four). Only some, e.g.:  bash run_abstract_n4_baselines.sh run_central run_independent
METHODS="${*:-run_central run_independent run_smart_llm run_lamma_p}"

if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "OPENAI_API_KEY is not set. Run: export OPENAI_API_KEY=..." >&2
  exit 1
fi

echo "=== start $(date '+%F %T')" | tee -a "$LOG"
for k in 1 2 3 4 5 6 7 8 9 10; do
  for s in ${METHODS}; do
    echo "--- task${k}_abstract $s" | tee -a "$LOG"
    if "$PY" "$s.py" --task "task${k}_abstract" --n-robots 4 --run "$RUN" >> "$LOG" 2>&1; then
      echo "    ok" | tee -a "$LOG"
    else
      echo "    FAILED (see $LOG)" | tee -a "$LOG"
    fi
  done
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
