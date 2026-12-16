"""
실험 전 입력 점검 (API 호출 없음).
모든 태스크 x 로봇 수에 대해, 각 방법이 받는 입력이 같은지와 사진 파일이 맞는지 확인한다.
  - CDA(build_cda_task_config, run_cda_stage.py와 같은 함수), Central/Independent(build_agent_inputs),
    SMART-LLM/LaMMA-P(build_external_input)의 사진·안 보이는 물건·능력 문장·태스크 문장 비교
  - 사진 파일이 있는지, 파일 이름의 방(FP)·로봇 번호가 그 로봇과 맞는지
사용법: python check_inputs.py            (요약)
        python check_inputs.py --verbose  (문제 하나하나 출력)
"""
import argparse, os, re, sys, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from loader import load_all, build_agent_inputs, build_cda_task_config
from external_inputs import build_external_input

ap = argparse.ArgumentParser(); ap.add_argument("--verbose", action="store_true"); args = ap.parse_args()
data = load_all()
ROOM = lambda fp: "bathroom" if int(fp[2:]) >= 400 else "bedroom" if int(fp[2:]) >= 300 else "living_room" if int(fp[2:]) >= 200 else "kitchen"

problems = {"사진 없음": [], "사진 방 불일치": [], "사진 로봇번호 불일치": [], "방법 간 입력 다름": [],
            "숨은 물건 ID가 object.json에 없음": [], "task.json/room.json 숨은 물건 다름": []}
n_cfg = n_robot = 0
for tn, t in data["tasks"].items():
    if tn.startswith("mat_"): continue
    for n in sorted(t["configs"], key=int):
        n_cfg += 1; ni = int(n)
        a = build_agent_inputs(tn, data, n_robots=ni)
        e = build_external_input(tn, data, ni); e.pop("_agents")
        c = build_cda_task_config(tn, data, n_robots=ni)
        for i, (label, info) in enumerate(a.items(), 1):
            n_robot += 1; tag = f"{tn} n={n} {label}({info['room_type']})"
            ref = t["configs"][n][i - 1]
            # 사진
            for p in info["images"]:
                f = os.path.basename(p)
                if not os.path.exists(p): problems["사진 없음"].append(f"{tag}: {f}"); continue
                m = re.search(r"_(FP\d+)_R(\d+)_\d\.png$", f)
                if not m or m.group(1) != ref["room"] or ROOM(m.group(1)) != info["room_type"]:
                    problems["사진 방 불일치"].append(f"{tag}: {f}")
                if m and int(m.group(2)) != i: problems["사진 로봇번호 불일치"].append(f"{tag}: {f}")
            # 방법 간 비교
            ex_r, ex_o = e["robots"][i - 1], e["observations"][i - 1]
            hid = [ln.strip() for ln in info["hidden_info"].splitlines() if ln.strip()]
            diffs = []
            if ex_r["capability"] != info["capability"]: diffs.append("능력 문장")
            if [os.path.abspath(x) for x in info["images"]] != ex_o["images"]: diffs.append("사진")
            if hid != ex_o["hidden"]: diffs.append("숨은 물건")
            if ex_r["room"] != info["room_type"].replace("_", " "): diffs.append("방")
            if e["task"] != t["task"]: diffs.append("태스크 문장")
            ca = c["agents"][i - 1]
            if (ca["capability"], ca["images"], ca["hidden_info"]) != (info["capability"], info["images"], info["hidden_info"]):
                diffs.append("CDA와 다름")
            if c["task"] != t["task"]: diffs.append("CDA 태스크 문장")
            if diffs: problems["방법 간 입력 다름"].append(f"{tag}: {diffs}")
        # 숨은 물건: room.json vs task.json (방 단위, 한 번만)
    for fp, rinfo in t["rooms"].items():
        tj = sorted(o for v in rinfo.get("hidden_objects", {}).values() for o in v)
        rj = sorted(o for v in data["rooms"][fp].get("hidden_objects", {}).values() for o in v) if fp in data["rooms"] else []
        for o in rj:
            if o not in data["objects"]: problems["숨은 물건 ID가 object.json에 없음"].append(f"{tn} {fp}: {o}")
        if tj != rj: problems["task.json/room.json 숨은 물건 다름"].append(f"{tn} {fp}({ROOM(fp)}): task.json {len(tj)}개 / room.json {len(rj)}개")

print(f"점검: 구성 {n_cfg}개, 로봇 {n_robot}대")
for k, v in problems.items():
    print(f"- {k}: {len(v)}건")
    if args.verbose or len(v) <= 40:
        for x in v: print(f"    {x}")
