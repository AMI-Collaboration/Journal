"""Runs the UNMODIFIED official evaluation code on given inputs, for comparison with our port.

The official files are read from a local clone (MATTHOR_OFFICIAL_ROOT, default ~/matthor_ref) at
test time; they are not copied into this repository.
"""
import ast
import io
import os
import re
import contextlib
import types

ROOT = os.environ.get("MATTHOR_OFFICIAL_ROOT", os.path.expanduser("~/matthor_ref"))
REPOS = ("LaMMA-P", "SMART-LLM")


def available(repo="LaMMA-P"):
    return os.path.isfile(os.path.join(ROOT, repo, "data", "aithor_connect", "end_thread.py"))


def official_append_trans_ctr(repo="LaMMA-P"):
    """The function object of scripts/execute_plan.py:append_trans_ctr (the script itself is not run)."""
    src = open(os.path.join(ROOT, repo, "scripts", "execute_plan.py"), encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "append_trans_ctr")
    ns = {}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(ast.Module(body=[node], type_ignores=[]), "execute_plan.py", "exec"), ns)

    def call(plan):
        with contextlib.redirect_stdout(io.StringIO()):
            return ns["append_trans_ctr"](plan)
    return call


def run_end_thread(objs, ground_truth, success_exec, total_exec, no_trans, no_trans_gt, max_trans, repo="LaMMA-P"):
    """exec() of data/aithor_connect/end_thread.py as it is, with the variables the generated
    executable_plan.py defines before it. Only the simulator, the sleeps and the video are stubbed.
    -> {"SR","TC","GCR","Exec","RU"} parsed from the line the script prints."""
    src = open(os.path.join(ROOT, repo, "data", "aithor_connect", "end_thread.py"), encoding="utf-8").read()
    c = types.SimpleNamespace(last_event=types.SimpleNamespace(metadata={"objects": objs}))
    ns = {"action_queue": [], "time": types.SimpleNamespace(sleep=lambda s: None), "c": c,
          "ground_truth": ground_truth, "success_exec": success_exec, "total_exec": total_exec,
          "no_trans": no_trans, "no_trans_gt": no_trans_gt, "max_trans": max_trans,
          "generate_video": lambda: None}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(src, "end_thread.py", "exec"), ns)
    m = re.search(r"SR:(\S+), TC:(\S+), GCR:(\S+), Exec:(\S+), RU:(\S+)", out.getvalue())
    return {k: float(v) for k, v in zip(("SR", "TC", "GCR", "Exec", "RU"), m.groups())}
