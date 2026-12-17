#!/usr/bin/env bash
# Judge every method of one run with judge_v19.py (Gemini, rubric TF / GF / SC / CQ, 0-5), then
# print the comparison table with the scores. Spec names = result file names (compare_run.py uses them).
# Usage (from experiment/):
#   export GEMINI_API_KEY=...
#   bash run_judge.sh          # run 1, abstract task1~10, 1 repetition (integer scores)
#   bash run_judge.sh 2        # another run number
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
RUN="${1:-1}"
OUT="results/final/run${RUN}/judge_run${RUN}.json"

if [ -z "${GEMINI_API_KEY:-}" ] && [ ! -f ../LaMMA-P/gemini_api_key.txt ]; then
  echo "GEMINI_API_KEY is not set. Run: export GEMINI_API_KEY=..." >&2
  exit 1
fi

"$PY" judge_v19.py --kinds abstract --reps 1 --out "$OUT" --specs \
  baseline_central=run${RUN}:baseline_central \
  baseline_independent=run${RUN}:baseline_independent \
  baseline_smart_llm=run${RUN}:baseline_smart_llm \
  baseline_lamma_p=run${RUN}:baseline_lamma_p \
  ours_cda=run${RUN}:ours_cda
"$PY" compare_run.py --run "$RUN" --judge "$OUT"
