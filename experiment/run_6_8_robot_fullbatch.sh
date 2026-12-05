#!/bin/bash
export PYTHONIOENCODING=utf-8
cd "$(dirname "$0")"
for nr in 6 8; do
  for n in 1 2 3 4 5 6 7 8 9 10; do
    echo "=== ${nr}robot task${n}_abstract (cda) ==="
    python run_cda_jabung.py --task task${n}_abstract --n-robots ${nr} --run 999
    python fill_method_judge.py --task task${n}_abstract --n-robots ${nr} --run 999 --method cda
  done
done
echo "=== baselines (new rubric, run999 copy of run1 plans, 6/8 robot) ==="
for nr in 6 8; do
  for n in 1 2 3 4 5 6 7 8 9 10; do
    for m in central independent lamma_p smart_llm; do
      echo "--- ${nr}robot task${n}_abstract / ${m} ---"
      python fill_method_judge.py --task task${n}_abstract --n-robots ${nr} --run 999 --method ${m}
    done
  done
done
echo "ALL_DONE"
