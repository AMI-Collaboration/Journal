#!/bin/bash
export PYTHONIOENCODING=utf-8
cd "$(dirname "$0")"
for n in 1 2 3 4 5 6 7 8 9 10; do
  echo "=== task${n}_abstract ==="
  python run_cda_jabung.py --task task${n}_abstract --n-robots 4 --run 999
  python fill_method_judge.py --task task${n}_abstract --n-robots 4 --run 999 --method cda
done
echo "=== baselines (new rubric, run999 copy of run4 plans) ==="
for n in 1 2 3 4 5 6 7 8 9 10; do
  for m in central independent lamma_p smart_llm; do
    echo "--- task${n}_abstract / ${m} ---"
    python fill_method_judge.py --task task${n}_abstract --n-robots 4 --run 999 --method ${m}
  done
done
echo "ALL_DONE"
