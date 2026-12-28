"""
LaMMA-P with its own (official) input, one task at a time (original: scripts/pddlrun_llmseparate.py).

The original module is imported unchanged and the same calls as its main() "original workflow" are made:
load_dataset -> objects = AI2-THOR object list -> process_tasks -> log_results. Nothing is replaced:
  - task, robot list: one record of the official data/final_test file (robots from resources/robots.py),
  - objects: the object list of the scene (objectType + mass), as PDDLUtils.get_ai2_thor_objects returns it,
  - robot PDDL domains: the original resources/robot{k}.pddl,
  - temperature: the original default (0), no images.
Differences from running the original script directly (none changes what the LLM sees):
  - one record instead of every record of the floor plan file,
  - the object list is read from a file made beforehand by dump_objects.py (same call, other Python,
    because the planning environment has no AI2-THOR),
  - the work files go to cda_runs/<run id>/ instead of the LaMMA-P folder itself.

    python scripts/pddlrun_official.py --test-file <one-record file> --objects-file <json> --run-id <name>
"""
import argparse
import atexit
import glob
import json
import os
import sys
import types
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
LAMMA_DIR = os.path.abspath(os.path.join(HERE, ".."))

try:
    import ai2thor.controller  # noqa: F401
except Exception:                       # the original module imports ai2thor at the top; it is not used here
    _a = types.ModuleType("ai2thor")
    _c = types.ModuleType("ai2thor.controller")
    _a.controller = _c
    sys.modules["ai2thor"], sys.modules["ai2thor.controller"] = _a, _c

sys.path.insert(0, HERE)
os.chdir(LAMMA_DIR)
import pddlrun_llmseparate as lp  # noqa: E402


def make_run_dir(run_id):
    """Work folder with the original layout: data, downward and every resources file point to the originals."""
    run_dir = os.path.join(LAMMA_DIR, "cda_runs", run_id)
    res = os.path.join(run_dir, "resources")
    os.makedirs(res, exist_ok=True)
    for name in ("data", "downward"):
        link = os.path.join(run_dir, name)
        if not os.path.lexists(link):
            os.symlink(os.path.join(LAMMA_DIR, name), link)
    src = os.path.join(LAMMA_DIR, "resources")
    for f in os.listdir(src):
        p, link = os.path.join(src, f), os.path.join(res, f)
        if os.path.isfile(p) and not os.path.lexists(link):
            os.symlink(p, link)
    for d in ("generated_subtask", "validated_subtask", "each_run"):
        os.makedirs(os.path.join(res, d), exist_ok=True)
    return run_dir


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-file", required=True, help="file with ONE official record (one JSON line)")
    ap.add_argument("--objects-file", required=True, help="object list of the scene (dump_objects.py)")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--gpt-version", default="gpt-4o")
    ap.add_argument("--api-key-file", default="api_key")
    ap.add_argument("--prompt-decompse-set", default="pddl_train_task_decomposesep")
    ap.add_argument("--prompt-allocation-set", default="pddl_train_task_allocationsep")
    args = ap.parse_args()

    run_dir = make_run_dir(args.run_id)
    if os.environ.get("OPENAI_API_KEY"):
        lp.openai.api_key = os.environ["OPENAI_API_KEY"]
        api_key_file = os.path.join(run_dir, "api_key")        # setup_api wants a file; removed at exit
        Path(api_key_file + ".txt").write_text(os.environ["OPENAI_API_KEY"])
        atexit.register(lambda p=api_key_file + ".txt": os.path.exists(p) and os.remove(p))
    else:
        api_key_file = args.api_key_file

    tm = lp.TaskManager(base_path=run_dir, gpt_version=args.gpt_version, api_key_file=api_key_file,
                        prompt_decompse_set=args.prompt_decompse_set,
                        prompt_allocation_set=args.prompt_allocation_set)
    tasks, robots, gts, trans, mins = tm.load_dataset(os.path.abspath(args.test_file))
    if len(tasks) != 1:
        raise SystemExit(f"expected one record, got {len(tasks)}")
    objects = json.loads(Path(args.objects_file).read_text(encoding="utf-8"))
    objects_ai = f"\n\nobjects = {objects}"
    print(f"\n----Task----\n{tasks[0]}\nrobots: {len(robots[0])}, objects: {len(objects)}")
    print("[ROBOTS] " + json.dumps(robots[0]))

    before = set(glob.glob(os.path.join(tm.logs_path, "*")))
    tm.process_tasks(tasks, robots, objects_ai)
    # the original process_tasks does not fill validated_plan, so the original log_results stops half way;
    # fill the blank for the record only (same as pddlrun_cda.py; no effect on the plan)
    while len(tm.validated_plan) < 1:
        tm.validated_plan.append("")
    tm.log_results(task=tasks[0], idx=0, available_robots=robots, gt_test_tasks=gts, trans_cnt_tasks=trans,
                   min_trans_cnt_tasks=mins, objects_ai=objects_ai)
    new = sorted(set(glob.glob(os.path.join(tm.logs_path, "*"))) - before, key=os.path.getmtime)
    if new:
        print(f"[LOG_FOLDER] {os.path.abspath(new[-1])}")
    t = getattr(lp.openai, "_total_tokens", {"prompt": 0, "completion": 0})
    print(f"[TOKEN_USAGE] prompt={t['prompt']} completion={t['completion']} total={t['prompt'] + t['completion']}")
