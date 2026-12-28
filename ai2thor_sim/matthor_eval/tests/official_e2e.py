"""End-to-end check against the official pipeline (optional, slow, needs the official clones).

Builds executable_plan.py exactly as SMART-LLM scripts/execute_plan.py does
(imports_aux_fn.py + robots + floor_no + ground_truth + no_trans_gt + max_trans + aithor_connect.py
+ code_plan + no_trans + end_thread.py; all official files unmodified), with the code plan our adapter
wrote for an already evaluated (task, method), runs it in AI2-THOR and compares the line it prints
(SR, TC, GCR, Exec, RU) with our original_code result.

  python tests/official_e2e.py <.../eval_matthor/<method>.trace.json> [...]

The official script deletes every folder next to itself and writes frames there, so it is run in a
fresh temporary directory. Robot start positions are random in the official code (unseeded).
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gt            # noqa: E402
import official      # noqa: E402


def build(trace_path, repo="SMART-LLM"):
    run = json.load(open(trace_path, encoding="utf-8"))
    ours = json.load(open(trace_path.replace(".trace.json", ".original_code.json"), encoding="utf-8"))
    rec = gt.load()[0][ours["ground_truth"]["gt_id"]]["record"]
    d = ours["details"]
    root = os.path.join(official.ROOT, repo)
    read = lambda rel: open(os.path.join(root, rel), encoding="utf-8").read()
    robots = [{"name": f"robot{i + 1}", "skills": []} for i in range(run["env"]["n_agents"])]
    code = run["plan"]["code_plan"]
    src = read("data/aithor_connect/imports_aux_fn.py") + "\n"
    src += f"robots = {robots}\n"
    src += f"floor_no = {run['env']['floor_plan']}\n\n"
    src += f"ground_truth = {rec['object_states']}\n"
    src += f"no_trans_gt = {d['ground_truth_transitions']}\n"
    src += f"max_trans = {d['max_transitions']}\n"
    src += read("data/aithor_connect/aithor_connect.py") + "\n"
    src += code + "\n"
    src += f"no_trans = {official.official_append_trans_ctr(repo)(code)}\n"
    src += read("data/aithor_connect/end_thread.py") + "\n"
    return src, ours


def main(paths):
    ok = True
    for p in paths:
        src, ours = build(p)
        with tempfile.TemporaryDirectory(prefix="matthor_official_") as tmp:
            exe = os.path.join(tmp, "executable_plan.py")
            open(exe, "w", encoding="utf-8").write(src)
            try:                                    # the official script opens cv2 windows: needs a display
                p = subprocess.run([sys.executable, exe], cwd=tmp, capture_output=True, text=True, timeout=900)
                out, err = p.stdout, p.stderr
            except subprocess.TimeoutExpired as e:
                out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
                err = "timeout after 900 s"
        log = os.environ.get("MATTHOR_E2E_LOG")       # keep the official script's full output
        if log:
            os.makedirs(log, exist_ok=True)
            name = os.path.join(log, f"{ours['task_id']}.{ours['method']}")
            open(name + ".stdout.txt", "w", encoding="utf-8").write(out)
            open(name + ".stderr.txt", "w", encoding="utf-8").write(err)
            open(name + ".executable_plan.py", "w", encoding="utf-8").write(src)
        m = re.search(r"SR:(\S+), TC:(\S+), GCR:(\S+), Exec:(\S+), RU:(\S+)", out)
        mine = ours["metrics"]
        print(f"{ours['task_id']} / {ours['method']}")
        if not m:
            print("  official script printed no metric line. Last output:\n   ", "\n    ".join(out.strip().splitlines()[-6:]))
            ok = False
            continue
        ref = dict(zip(("SR_SMART_LLM", "TCR", "GCR", "Exe", "RU"), map(float, m.groups())))
        for k, v in ref.items():
            same = mine[k] is not None and abs(mine[k] - v) < 1e-9
            ok &= same
            print(f"  {k:13} official {v:<6} ours {mine[k]!s:<6} {'same' if same else 'DIFFERENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
