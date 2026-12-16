"""
LaMMA-P를 CDA 실험의 공통 입력으로 돌리는 버전 (원본: scripts/pddlrun_llmseparate.py).

원본 코드는 한 줄도 바꾸지 않는다. 원본 모듈을 그대로 import해서 TaskManager.process_tasks()
(분해 -> 할당 -> 문제 요약 -> PDDL problem 생성 -> LLM 검증 -> Fast Downward -> 합치기 -> 참조 맞추기)를
그대로 부르고, 아래 입력 부분만 바꾼다.

1) 물체 목록: AI2-THOR main room 물체 목록(objects_ai) 대신 다른 방법과 같은 관측을 준다.
   objects_ai 자리에 관측 설명(안 보이는 물건 목록)을 넣고, 이 설명이 들어간 모든 LLM 호출에
   로봇별 사진을 첨부한다 (detail "low", CDA와 같은 방식).
2) 로봇: resources/robots.py 대신 입력 파일의 로봇(방, 고정 여부, 같은 능력 문장, skill 이름).
3) 로봇 PDDL domain: 원본은 할당된 로봇 번호 k로 resources/robot{k}.pddl을 읽는다. 실행용 작업 폴더를
   따로 만들고, 그 안의 robot{k}.pddl을 k번째 로봇의 능력에 맞는 domain(원본 robot1.pddl에서 못 하는
   행동을 뺀 것)으로 둔다. 원본 resources 폴더의 파일은 건드리지 않는다.
4) temperature: --temperature (기본 0.5, 원본은 0).
5) AI2-THOR를 켜지 않는다.

사용법 (LaMMA-P 폴더에서):
    python scripts/pddlrun_cda.py --input <입력 json> --gpt-version gpt-4o
입력 json: {"task_id", "task", "robots": [...], "observations": [{"label", "room", "images", "hidden"}]}
"""
import argparse
import base64
import glob
import json
import mimetypes
import os
import re
import sys
import types
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
LAMMA_DIR = os.path.abspath(os.path.join(HERE, ".."))

# 원본 모듈은 맨 위에서 ai2thor를 import한다. 이 버전은 AI2-THOR를 쓰지 않으므로, 설치돼 있지 않으면 빈 모듈로 대신한다.
try:
    import ai2thor.controller  # noqa: F401
except Exception:
    _a = types.ModuleType("ai2thor")
    _c = types.ModuleType("ai2thor.controller")
    _a.controller = _c
    sys.modules["ai2thor"], sys.modules["ai2thor.controller"] = _a, _c

sys.path.insert(0, HERE)
os.chdir(LAMMA_DIR)                      # 원본은 LaMMA-P 폴더를 기준으로 resources / logs를 찾는다
import pddlrun_llmseparate as lp  # noqa: E402

OBS_MARKER = "# OBSERVATIONS"


# ---------------------------------------------------------------- 관측 (SMART-LLM CDA 버전과 같은 형식)
def image_part(path, detail="low"):
    if not os.path.exists(path):
        return None
    mime = mimetypes.guess_type(os.path.basename(path))[0] or "image/png"
    b64 = base64.b64encode(Path(path).read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail}}


def observation_text(observations):
    hidden = {o["label"]: list(o["hidden"]) for o in observations}
    return "\n".join(["\n\n" + OBS_MARKER,
                      "# There is no object list. Each robot's room is shown in the attached images",
                      "# (the images are labeled with the robot that sees them).",
                      "# Objects that are not visible in the images (for example inside a closed cabinet), per robot:",
                      f"hidden_objects = {hidden}"])


def image_blocks(observations):
    blocks = []
    for o in observations:
        parts = [p for p in (image_part(path) for path in o["images"]) if p]
        if parts:
            blocks.append({"type": "text", "text": f"Images from {o['label']} ({o['room']}):"})
            blocks += parts
    return blocks


# ---------------------------------------------------------------- LLM 호출: 사진 첨부 + temperature
_usage = {"calls": 0, "calls_with_images": 0}


def patch_llm(images, temperature):
    original = lp.LLMHandler.query_model

    def query_model(self, prompt, gpt_version, *a, **kw):
        kw["temperature"] = temperature
        if isinstance(prompt, list):
            new = []
            for m in prompt:
                c = m.get("content")
                if m.get("role") == "user" and isinstance(c, str) and OBS_MARKER in c and images:
                    m = dict(m, content=[{"type": "text", "text": c}] + images)
                    _usage["calls_with_images"] += 1
                new.append(m)
            prompt = new
        _usage["calls"] += 1
        return original(self, prompt, gpt_version, *a, **kw)

    lp.LLMHandler.query_model = query_model


# ---------------------------------------------------------------- 로봇별 PDDL domain
def _split_actions(text):
    """domain 텍스트 -> (머리말, [(행동 이름, 블록)], 꼬리). 괄호 짝으로 (:action ...) 블록을 자른다."""
    starts = [m.start() for m in re.finditer(r"\(:action\s", text)]
    if not starts:
        return text, [], ""
    head, blocks, end = text[:starts[0]], [], starts[0]
    for s in starts:
        depth, i = 0, s
        while i < len(text):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
            if depth == 0:
                break
        name = re.match(r"\(:action\s+(\S+)", text[s:]).group(1)
        blocks.append((name, text[s:i]))
        end = i
    return head, blocks, text[end:]


def make_domain(base_text, robot_index, skills):
    """원본 robot1.pddl(모든 행동)에서 이 로봇의 skill에 없는 행동을 뺀 domain."""
    head, blocks, tail = _split_actions(base_text)
    allowed = {s.lower() for s in skills}
    kept = [b for name, b in blocks if name.lower() in allowed]
    head = re.sub(r"\(define \(domain \S+\)", f"(define (domain robot{robot_index})", head, count=1)
    return head + "\n\n  ".join(kept) + "\n" + tail.lstrip(), [n for n, _ in blocks if n.lower() in allowed]


def make_run_dir(run_id, robots):
    """원본 폴더 구조를 그대로 흉내 낸 실행용 작업 폴더. data/downward는 원본을 가리키고,
    resources는 원본 파일을 가리키되 robot{k}.pddl만 이 실행의 로봇 domain으로 둔다."""
    run_dir = os.path.join(LAMMA_DIR, "cda_runs", run_id)
    res = os.path.join(run_dir, "resources")
    os.makedirs(res, exist_ok=True)
    for name in ("data", "downward"):
        link = os.path.join(run_dir, name)
        if not os.path.lexists(link):
            os.symlink(os.path.join(LAMMA_DIR, name), link)
    src_res = os.path.join(LAMMA_DIR, "resources")
    own = {f"robot{i}.pddl" for i in range(1, len(robots) + 1)}
    for f in os.listdir(src_res):
        p = os.path.join(src_res, f)
        link = os.path.join(res, f)
        if os.path.isfile(p) and f not in own and not os.path.lexists(link):
            os.symlink(p, link)
    for d in ("generated_subtask", "validated_subtask", "each_run"):
        os.makedirs(os.path.join(res, d), exist_ok=True)
    base_text = Path(os.path.join(src_res, "robot1.pddl")).read_text()
    domains = {}
    for i, r in enumerate(robots, start=1):
        text, actions = make_domain(base_text, i, r["skills"])
        Path(os.path.join(res, f"robot{i}.pddl")).write_text(text)
        domains[f"robot{i}"] = actions
    return run_dir, domains


# ---------------------------------------------------------------- 실행
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--gpt-version", type=str, default="gpt-4o")
    parser.add_argument("--temperature", type=float, default=0.5)
    parser.add_argument("--api-key-file", type=str, default="api_key")
    parser.add_argument("--prompt-decompse-set", type=str, default="pddl_train_task_decomposesep")
    parser.add_argument("--prompt-allocation-set", type=str, default="pddl_train_task_allocationsep")
    args = parser.parse_args()

    inp = json.loads(Path(args.input).read_text(encoding="utf-8"))
    task, robots, observations = inp["task"], inp["robots"], inp["observations"]
    run_id = Path(args.input).stem
    run_dir, domains = make_run_dir(run_id, robots)
    images = image_blocks(observations)
    objects_ai = observation_text(observations)
    patch_llm(images, args.temperature)
    print(f"\n----Task----\n{task}\nrobots: {len(robots)}, images: {sum(1 for b in images if b['type'] == 'image_url')}")
    for name, acts in domains.items():
        print(f"  domain {name}: {acts}")

    if os.environ.get("OPENAI_API_KEY"):
        lp.openai.api_key = os.environ["OPENAI_API_KEY"]
        api_key_file = args.api_key_file if os.path.exists(args.api_key_file + ".txt") or os.path.exists(args.api_key_file) else None
    else:
        api_key_file = args.api_key_file
    if api_key_file is None:                        # setup_api가 파일을 요구하므로 환경변수 키를 임시 파일로 둔다
        api_key_file = os.path.join(run_dir, "api_key")
        Path(api_key_file + ".txt").write_text(os.environ["OPENAI_API_KEY"])
        # 임시 키 파일은 실행이 끝나면(오류로 끝나도) 지운다 (run1에서는 남아 있었음, 2026-12-07)
        import atexit
        atexit.register(lambda p=api_key_file + ".txt": os.path.exists(p) and os.remove(p))

    tm = lp.TaskManager(base_path=run_dir, gpt_version=args.gpt_version, api_key_file=api_key_file,
                        prompt_decompse_set=args.prompt_decompse_set,
                        prompt_allocation_set=args.prompt_allocation_set)
    before = set(glob.glob(os.path.join(tm.logs_path, "*")))
    tm.process_tasks([task], [robots], objects_ai)
    # 원본 process_tasks는 validated_plan 목록을 채우지 않아서, 원본 log_results가 중간에 멈추고
    # log.txt와 PDDL problem/plan 파일 복사를 건너뛴다. 기록만을 위해 빈 칸을 채운다 (계획 결과에는 영향 없음).
    while len(tm.validated_plan) < 1:
        tm.validated_plan.append("")
    tm.log_results(task=task, idx=0, available_robots=[robots], gt_test_tasks=[""], trans_cnt_tasks=[0],
                   min_trans_cnt_tasks=[0], objects_ai=objects_ai)
    new = sorted(set(glob.glob(os.path.join(tm.logs_path, "*"))) - before, key=os.path.getmtime)
    if new:
        print(f"[LOG_FOLDER] {os.path.abspath(new[-1])}")
    t = getattr(lp.openai, "_total_tokens", {"prompt": 0, "completion": 0})
    print(f"[TOKEN_USAGE] prompt={t['prompt']} completion={t['completion']} total={t['prompt'] + t['completion']} "
          f"calls={_usage['calls']} calls_with_images={_usage['calls_with_images']}")
