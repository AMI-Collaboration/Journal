#!/usr/bin/env bash
# abstract task1~10, n=4, run 1: CDA (CDA-re) only. Same tasks / robots / run as
# run_abstract_n4_baselines.sh, so the results sit next to the baselines:
#   results/final/run1/4robot/abstract/task{K}/ours_cda.json
# A failed run is logged and the batch goes on. Usage (from experiment/):
#   export OPENAI_API_KEY=...
#   bash run_abstract_n4_cda.sh
# Then the table:
#   ../.venv/bin/python compare_run.py --run 1
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN=1
LOG="run_abstract_n4_cda.log"

if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "OPENAI_API_KEY is not set. Run: export OPENAI_API_KEY=..." >&2
  exit 1
fi

echo "=== start $(date '+%F %T')" | tee -a "$LOG"
for k in 1 2 3 4 5 6 7 8 9 10; do
  echo "--- task${k}_abstract cda" | tee -a "$LOG"
  if "$PY" run_cda.py --task "task${k}_abstract" --n-robots 4 --run "$RUN" --quiet >> "$LOG" 2>&1; then
    echo "    ok" | tee -a "$LOG"
  else
    echo "    FAILED (see $LOG)" | tee -a "$LOG"
  fi
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
