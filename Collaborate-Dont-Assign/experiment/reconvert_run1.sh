#!/usr/bin/env bash
# Re-run ONLY the format conversion for SMART-LLM and LaMMA-P (abstract task1~10, n=4, run 1).
# Plans are not generated again. One small LLM call per result (about 2 minutes in all).
# Usage (from experiment/):  export OPENAI_API_KEY=... ; bash reconvert_run1.sh
set -u
cd "$(dirname "$0")"
PY="../.venv/bin/python"
if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "OPENAI_API_KEY is not set. Run: export OPENAI_API_KEY=..." >&2
  exit 1
fi
for k in 1 2 3 4 5 6 7 8 9 10; do
  for m in smart_llm lamma_p; do
    echo "--- task${k}_abstract $m"
    "$PY" convert_to_joint_plan.py --task "task${k}_abstract" --method "$m" --n-robots 4 --run 1 | tail -2
  done
done
