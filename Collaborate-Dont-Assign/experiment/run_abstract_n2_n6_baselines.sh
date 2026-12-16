#!/usr/bin/env bash
# abstract task1~10, n=2 and n=6, run 1: baselines only (Central, Independent, SMART-LLM, LaMMA-P).
# Same layout as run_abstract_n4_baselines.sh:
#   results/final/run1/{2,6}robot/abstract/task{K}/baseline_*.json
# A failed run is logged and the batch goes on. Usage (from experiment/):
#   bash run_abstract_n2_n6_baselines.sh                              # all four, n=2 then n=6
#   bash run_abstract_n2_n6_baselines.sh run_central run_independent  # only these
#   N_LIST="6" bash run_abstract_n2_n6_baselines.sh run_smart_llm     # only some robot counts
# Key: OPENAI_API_KEY if set, else ../LaMMA-P/api_key.txt (the runners read it themselves).
# LaMMA-P needs Fast Downward built once: cd ../LaMMA-P/downward && ../../.venv/bin/python build.py
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN=1
LOG="run_abstract_n2_n6_baselines.log"
N_LIST="${N_LIST:-2 6}"
METHODS="${*:-run_central run_independent run_smart_llm run_lamma_p}"

echo "=== start $(date '+%F %T') n=[$N_LIST] methods=[$METHODS]" | tee -a "$LOG"
for n in $N_LIST; do
  for k in 1 2 3 4 5 6 7 8 9 10; do
    for s in ${METHODS}; do
      echo "--- task${k}_abstract n=${n} $s" | tee -a "$LOG"
      if "$PY" "$s.py" --task "task${k}_abstract" --n-robots "$n" --run "$RUN" >> "$LOG" 2>&1; then
        echo "    ok" | tee -a "$LOG"
      else
        echo "    FAILED (see $LOG)" | tee -a "$LOG"
      fi
    done
  done
done
echo "=== done $(date '+%F %T')" | tee -a "$LOG"
