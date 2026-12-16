# Collaborate, Don't Assign (CDA) — experiment code

Allocation-free planning for heterogeneous household robots, compared with four baselines
(Central, Independent, SMART-LLM, LaMMA-P) on the same tasks, robots and photos.

## Folders

| Folder | What it is |
| --- | --- |
| `CDA-re/` | CDA pipeline: Stage 1 Offer → Stage 2 Local Plan → Stage 3 Edge Proposal → Stage 4 Graph-based Plan Alignment. Prompts in `CDA-re/prompts/`, tests in `CDA-re/tests/` |
| `experiment/` | Inputs, runners for all 5 methods, joint-plan format, comparison table, judge, results |
| `SMART-LLM/` | What `run_smart_llm.py` needs (script, skill list, few-shot prompts) |
| `LaMMA-P/` | What `run_lamma_p.py` needs (scripts, PDDL domains, prompts, Fast Downward source) |

`experiment/` holds:

- Inputs: `task/task.json`, `robot/robot.json`, `scene/`, `image/downscale/` (robot photos used in the runs), `ground_truth/goal_states.json`
- Shared code: `loader.py`, `joint_plan_format.py` (common Joint Plan format), `external_inputs.py`, `check_inputs.py`, `convert_to_joint_plan.py`
- Runners: `run_cda.py`, `run_central.py`, `run_independent.py`, `run_smart_llm.py`, `run_lamma_p.py`
- Batches: `run_abstract_n4_baselines.sh`, `run_abstract_n4_cda.sh` (abstract task1–10, 4 robots)
- Comparison: `compare_run.py` (same measures for every method, from the Joint Plan text, plus cost)
- Judge: `judge_v19.py` + `aggregate_results_jabung.py` + `judge_rubric_point_prompt.txt` (Gemini, TF / GF / SC / CQ, 0–5), batch `run_judge.sh`
- Results: `results/final/run1/4robot/abstract/task{1..10}/` (`baseline_*.json`, `ours_cda.json`, `ours_cda_io_log.json`)

## Setup (macOS and Windows)

Run this project natively on macOS, or on Windows through Ubuntu in WSL2. Native Windows
PowerShell/Command Prompt is not supported because the experiment scripts use Bash and
POSIX paths. Keep the project in WSL's Linux filesystem (for example, `~/journal_co/Collaborate-Dont-Assign`)
when running it from Windows.

Use Python 3.12 and create a separate virtual environment on each machine/OS. Do not copy
`.venv` between macOS and Linux/WSL; virtual environments contain machine-specific paths.

From the project root on macOS Terminal or Ubuntu/WSL:

```bash
bash setup.sh                    # creates .venv, installs requirements.txt, builds Fast Downward (LaMMA-P)
bash setup.sh --no-downward      # skip the Fast Downward build (LaMMA-P will not run)
```

After `git clone` this is all that is needed: the experiment inputs (task, robots, scenes, photos in
`experiment/image/downscale/`) and the existing results are in the repository. Only the API keys are not:
set `OPENAI_API_KEY` / `GEMINI_API_KEY`, or put the keys in `LaMMA-P/api_key.txt` / `LaMMA-P/gemini_api_key.txt`
(git-ignored). Check the setup without any API call: `cd experiment && DRY=1 bash gen_plan.sh 1 abstract 1 4`.

For the optional Fast Downward build, install a C++ compiler first (Xcode Command Line Tools on macOS;
`build-essential` on Ubuntu/WSL).

All methods use GPT-4o, temperature 0.5, image detail low.

## Run (from `experiment/`)

```bash
export OPENAI_API_KEY=...
bash run_abstract_n4_baselines.sh                 # 4 baselines, task1–10
bash run_abstract_n4_cda.sh                       # CDA, task1–10
../.venv/bin/python compare_run.py --run 1        # table -> results/final/run1/compare_4robot_abstract.md / .csv

export GEMINI_API_KEY=...
bash run_judge.sh 1                               # judge every method, then the table with scores
```

One task, or without cost:

```bash
../.venv/bin/python run_cda.py --task task1_abstract --n-robots 4            # real run (run 1)
../.venv/bin/python run_cda.py --task task1_abstract --n-robots 4 --testing  # real run, kept apart (results/final/testing/)
../.venv/bin/python run_cda.py --task task1_abstract --n-robots 4 --mock     # no API call
../.venv/bin/python run_central.py --task task1_abstract --n-robots 4 --dry-run
```

CDA ablations: `--no-offer`, `--no-proposal`, `--no-graph-llm`. Other model: `--model`, `--temperature`.

Tests (no API): `python CDA-re/tests/test_example.py` (also `test_handover.py`, `test_batch.py`, `test_run2_fixes.py`).

## What a CDA result records

`ours_cda.json`: Joint Plan (`joint_plan_text`, the text the judge reads), provenance (`joint_plan_full`),
each stage's output, the graph, and `metrics` (LLM calls, prompt / completion / total tokens, per-stage
calls · tokens · API time, stage times, wall time, makespan, collaborations, proposals, order checks,
batches, unresolved items). `settings` has model, temperature and image detail, as in the baselines.
`ours_cda_io_log.json` has every prompt and answer.

No API keys are stored in this folder.
