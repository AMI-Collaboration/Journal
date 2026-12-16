#!/usr/bin/env bash
# abstract task1~10, n=2 and n=6, run 1: CDA (CDA-re) only. Same layout as run_abstract_n4_cda.sh:
#   results/final/run1/{2,6}robot/abstract/task{K}/ours_cda.json
# A failed run is logged and the batch goes on. Usage (from experiment/):
#   export OPENAI_API_KEY=...
#   bash run_abstract_n2_n6_cda.sh              # n=2 then n=6
#   bash run_abstract_n2_n6_cda.sh --dry-run    # loader only, no API call
#   N_LIST="6" bash run_abstract_n2_n6_cda.sh   # only some robot counts
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN=1
LOG="run_abstract_n2_n6_cda.log"
EXTRA="${1:-}"
N_LIST="${N_LIST:-2 6}"

if [ -z "${OPENAI_API_KEY:-}" ] && [ "$EXTRA" != "--dry-run" ]; then
  echo "OPENAI_API_KEY is not set. Run: export OPENAI_API_KEY=..." >&2
  exit 1
fi

echo "=== start $(date '+%F %T') n=[$N_LIST] $EXTRA" | tee -a "$LOG"
for n in $N_LIST; do
  for k in 1 2 3 4 5 6 7 8 9 10; do
    echo "--- task${k}_abstract n=${n} cda" | tee -a "$LOG"
    if "$PY" run_cda.py --task "task${k}_abstract" --n-robots "$n" --run "$RUN" --quiet $EXTRA >> "$LOG" 2>&1; then
      echo "    ok" | tee -a "$LOG"
    else
      echo "    FAILED (see $LOG)" | tee -a "$LOG"
    fi
  done
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
