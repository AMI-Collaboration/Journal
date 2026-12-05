"""CDA-1129 run script (its folder name has a hyphen, so it is loaded via importlib, not imported
as a normal dotted package -- same trick run_cda_gc.py uses for CDA-1116_SHJ).

Usage (run one task/robot-count combo at a time):
    python run_cda1129.py --task task1_abstract --n-robots 2
    python run_cda1129.py --task task2_abstract --n-robots 2 --testing
    python run_cda1129.py --task task3_abstract --n-robots 6 --model gpt-4o

--testing  -> saved under results/final/testing/{n}robot/{mode}/task{N}/ (overwritten freely, never
              numbered)
(default)  -> saved under results/final/run{N}/... with N = next_run_n() (auto-incrementing)
"""
import argparse
import asyncio
import importlib.util
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
AAMAS_DIR = os.path.join(HERE, "..")
CDA_DIR = os.path.join(AAMAS_DIR, "CDA-1129")
sys.path.insert(0, AAMAS_DIR)
sys.path.insert(0, HERE)

pkg = types.ModuleType("cda1129")
pkg.__path__ = [CDA_DIR]
pkg.__package__ = "cda1129"
sys.modules["cda1129"] = pkg


def _load(name, relpath):
    path = os.path.join(CDA_DIR, relpath)
    spec = importlib.util.spec_from_file_location(f"cda1129.{name}", path, submodule_search_locations=[CDA_DIR])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"cda1129.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


for _name in ("core", "llm", "stage1_offer", "stage2_local_plan", "stage3_edge_proposal",
             "stage4_alignment", "render", "pipeline"):
    _load(_name, f"{_name}.py")

from cda1129.core import TaskConfig
from cda1129.llm import OpenAILLM
from cda1129.pipeline import run_pipeline
from loader import load_all, build_cda_task_config, final_task_dir, save_method_raw_result, log_usage_from_metrics, next_run_n

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True, help='e.g. task1_abstract')
ap.add_argument("--n-robots", type=int, default=4, choices=[2, 4, 6])
ap.add_argument("--mode", default="multi_room", choices=["multi_room", "single_room"])
ap.add_argument("--model", default="gpt-4o")
ap.add_argument("--testing", action="store_true", help="save under results/final/testing/ instead of a numbered run")
args = ap.parse_args()

key_path = os.path.join(AAMAS_DIR, "LaMMA-P", "api_key.txt")
os.environ["OPENAI_API_KEY"] = open(key_path, encoding="utf-8").read().strip()

data = load_all()
if args.task not in data["tasks"]:
    raise SystemExit(f"unknown task: {args.task}")

deadline = data["tasks"][args.task].get("deadline", 20)
cfg_dict = build_cda_task_config(args.task, data, mode=args.mode, deadline_min=deadline, n_robots=args.n_robots)
config = TaskConfig.from_notebook(task=cfg_dict["task"], agents=cfg_dict["agents"],
                                  deadline_min=cfg_dict["deadline_min"], task_id=cfg_dict["task_id"],
                                  main_room=cfg_dict.get("main_room", ""))
run = "testing" if args.testing else next_run_n()
print(f"Task: {config.task}")
print(f"Deadline: {config.deadline_min} min, robots: {config.ids}, run={run}")
print(f"Main room: {config.main_room or '-'}")
for _a in config.agents:
    print(f"  {_a.id} {_a.profile.room}: {len(_a.images)} image(s) {[os.path.basename(p) for p in _a.images]}")

llm = OpenAILLM(model=args.model)
result = asyncio.run(run_pipeline(config, llm, verbose=True))

print("\n" + result["joint_plan_text"])

result_record = {
    "task_n": args.task, "mode": args.mode, "model": args.model, "task_text": cfg_dict["task"],
    "joint_plan_text": result["joint_plan_text"], "offers": result.get("offers", {}),
    "local_plans": result.get("local_plans", {}), "proposal": result.get("proposal", {}),
    "graph": result.get("graph", {}), "report": result.get("report", {}), "metrics": result.get("metrics", {}),
}
out_path = save_method_raw_result(args.task, "cda", result_record, n_robots=args.n_robots, run=run)
task_dir = final_task_dir(args.task, n_robots=args.n_robots, run=run)
with open(os.path.join(task_dir, "ours_cda_io_log.json"), "w", encoding="utf-8") as f:
    json.dump(llm.io_log, f, ensure_ascii=False, indent=1)
log_usage_from_metrics("cda", args.task, result["metrics"])

u = llm.usage()
print(f"\n[usage] {u['llm_calls']} calls, {u['prompt_tokens']}+{u['completion_tokens']} tokens "
     f"(approx ${u['cost_usd']:.4f} / {u['cost_krw']:.0f} KRW, gpt-4o-class pricing assumed)")
print(f"saved to {out_path}")
