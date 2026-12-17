"""
experiment 공통 로더.
task/, scene/, robot/, image/ 데이터를 읽어
C-DA의 TaskConfig 형식으로 변환한다.
"""
import base64
import io
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENT_DIR = BASE

# ---------------------------------------------------------------- final results layout
# results/final/run{1,2,3}/{4,6,8}robot/{abstract,simple}/task{N}/
#   ours_cda.json, baseline_{central,independent,lamma_p,smart_llm}.json, ablation.json (abstract only)
# run{N} = repetition index (1-3), NOT robot count. Each per-method file merges
# {"method", "task_n", "raw_result", "llm_judge"} -- the two are written by separate
# scripts (pipeline run vs. judge) at separate times, so every write here is a
# read-merge-write that preserves whichever half it isn't touching.
METHOD_FILE_NAME = {
    "cda": "ours_cda.json",
    "cda_retry": "ours_cda_retry.json",          # CDA-retry (experimental Graph LLM retry)
    "central": "baseline_central.json",
    "independent": "baseline_independent.json",
    "lamma_p": "baseline_lamma_p.json",
    "smart_llm": "baseline_smart_llm.json",
}


def next_run_n() -> int:
    """Next sequential run number under results/final/ (run1, run2, ...): max existing + 1, or 1 if
    there is none yet. Does not count the "testing" folder."""
    base = os.path.join(EXPERIMENT_DIR, "results", "final")
    nums = [int(m.group(1)) for name in (os.listdir(base) if os.path.isdir(base) else [])
            for m in [re.fullmatch(r"run(\d+)", name)] if m]
    return max(nums, default=0) + 1


def final_task_dir(task_n: str, n_robots: int = 4, run: "int | str" = 1) -> str:
    """run="testing": a separate results/final/testing/ tree for throwaway test runs, never counted
    by next_run_n() and never mixed with the numbered run{N} results."""
    run_dir = "testing" if run == "testing" else f"run{run}"
    if task_n.startswith("mat_"):          # MatThor: one folder per task (mat_compound, mat_compound_9, ...)
        out_dir = os.path.join(EXPERIMENT_DIR, "results", "final", run_dir, f"{n_robots}robot", "matthor", task_n)
        os.makedirs(out_dir, exist_ok=True)
        return out_dir
    task_type = "simple" if "simple" in task_n else "abstract"
    task_num = task_n.split("_")[0].replace("task", "")
    out_dir = os.path.join(EXPERIMENT_DIR, "results", "final", run_dir,
                            f"{n_robots}robot", task_type, f"task{task_num}")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def final_method_path(task_n: str, method: str, n_robots: int = 4, run: int = 1) -> str:
    return os.path.join(final_task_dir(task_n, n_robots, run), METHOD_FILE_NAME[method])


def _read_json(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_method_raw_result(task_n: str, method: str, raw_result: dict, n_robots: int = 4, run: int = 1) -> str:
    path = final_method_path(task_n, method, n_robots, run)
    doc = _read_json(path)
    doc["method"] = method
    doc["task_n"] = task_n
    doc["raw_result"] = raw_result
    doc.setdefault("llm_judge", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return path


def save_method_judge(task_n: str, method: str, judge: dict, n_robots: int = 4, run: int = 1) -> str:
    path = final_method_path(task_n, method, n_robots, run)
    doc = _read_json(path)
    doc["method"] = method
    doc["task_n"] = task_n
    doc["llm_judge"] = judge
    doc.setdefault("raw_result", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return path


def load_method_raw_result(task_n: str, method: str, n_robots: int = 4, run: int = 1):
    doc = _read_json(final_method_path(task_n, method, n_robots, run))
    return doc.get("raw_result")


def final_ablation_path(task_n: str, n_robots: int = 4, run: int = 1) -> str:
    return os.path.join(final_task_dir(task_n, n_robots, run), "ablation.json")


def save_ablation_raw(task_n: str, variant: str, raw_result: dict, n_robots: int = 4, run: int = 1) -> str:
    path = final_ablation_path(task_n, n_robots, run)
    doc = _read_json(path)
    doc.setdefault("task_n", task_n)
    doc.setdefault("variants", {})
    doc["variants"].setdefault(variant, {})
    doc["variants"][variant]["raw_result"] = raw_result
    doc["variants"][variant].setdefault("llm_judge", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return path


def load_ablation_raw(task_n: str, variant: str, n_robots: int = 4, run: int = 1):
    doc = _read_json(final_ablation_path(task_n, n_robots, run))
    return doc.get("variants", {}).get(variant, {}).get("raw_result")


def save_ablation_judge(task_n: str, variant: str, judge: dict, n_robots: int = 4, run: int = 1) -> str:
    path = final_ablation_path(task_n, n_robots, run)
    doc = _read_json(path)
    doc.setdefault("task_n", task_n)
    doc.setdefault("variants", {})
    doc["variants"].setdefault(variant, {})
    doc["variants"][variant]["llm_judge"] = judge
    doc["variants"][variant].setdefault("raw_result", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return path


def load_all():
    """experiment 데이터를 모두 읽어 반환."""
    with open(os.path.join(EXPERIMENT_DIR, "task", "task.json"), encoding="utf-8-sig") as f:
        tasks = json.load(f)["tasks"]
    with open(os.path.join(EXPERIMENT_DIR, "scene", "room.json"), encoding="utf-8-sig") as f:
        rooms = {r["floorplan_n"]: r for r in json.load(f)["rooms"]}
    with open(os.path.join(EXPERIMENT_DIR, "scene", "object.json"), encoding="utf-8-sig") as f:
        objects = {o["object_n"]: o for o in json.load(f)["objects"]}
    with open(os.path.join(EXPERIMENT_DIR, "robot", "robot.json"), encoding="utf-8-sig") as f:
        robots = {r["robot_n"]: r for r in json.load(f)["robots"]}
    with open(os.path.join(EXPERIMENT_DIR, "ground_truth", "goal_states.json"), encoding="utf-8-sig") as f:
        goal_states = json.load(f)

    return {
        "tasks": {t["task_n"]: t for t in tasks},
        "rooms": rooms,
        "objects": objects,
        "robots": robots,
        "goal_states": goal_states,
    }


def fp_to_room_type(fp: str) -> str:
    num = int(fp.replace("FP", ""))
    if num >= 400:
        return "bathroom"
    elif num >= 300:
        return "bedroom"
    elif num >= 200:
        return "living_room"
    else:
        return "kitchen"


def _matthor_image_paths(task_n: str, robot_label: str, fp: str) -> list:
    """MatThor tasks: image/<IMAGE_SET>/matthor/<mat_kind>/task<k>/<task_n>_<FP>_<R>_<i>.png
    ("mat_compound" is task1 of mat_compound, "mat_compound_9" is task9). Every robot stands in the same
    room; if this robot's label has no photos, the photos of the lowest label in that room are used."""
    m = re.match(r"^(mat_[a-z]+)(?:_(\d+))?$", task_n)
    kind, k = m.group(1), m.group(2) or "1"
    image_root = os.path.join(EXPERIMENT_DIR, "image", os.environ.get("IMAGE_SET", "downscale"))
    folder = os.path.join(image_root, "matthor", kind, f"task{k}")
    expected = [os.path.join(folder, f"{task_n}_{fp}_{robot_label}_{i}.png") for i in (1, 2)]
    if all(os.path.exists(p) for p in expected) or not os.path.isdir(folder):
        return expected
    pat = re.compile(rf"^{re.escape(task_n)}_{re.escape(fp)}_(R\d+)_(\d+)\.png$")
    sets: dict[str, list] = {}
    for name in os.listdir(folder):
        mm = pat.match(name)
        if mm:
            sets.setdefault(mm.group(1), []).append((int(mm.group(2)), os.path.join(folder, name)))
    if not sets:
        return expected
    return [p for _, p in sorted(sets[min(sets, key=lambda x: int(x[1:]))])]


def get_image_paths(task_n: str, robot_label: str, fp: str, mode: str = "multi_room", n_robots: int = 4,
                    robot_name=None):
    if task_n.startswith("mat_"):
        return _matthor_image_paths(task_n, robot_label, fp)
    parts = task_n.split("_")
    task_num = parts[0].replace("task", "")
    task_type = parts[1]
    folder_n = f"n_{n_robots}"

    # Experiments read the images in image/<IMAGE_SET>/ (default "downscale"). Set the environment
    # variable IMAGE_SET (e.g. "upscale") to read another set.
    image_root = os.path.join(EXPERIMENT_DIR, "image", os.environ.get("IMAGE_SET", "downscale"))
    if task_type == "simple":
        folder = os.path.join(image_root, task_type, f"task{task_num}")
    else:
        folder = os.path.join(image_root, task_type, f"task{task_num}", folder_n)
    prefix = f"task{task_num}_{task_type}_{fp}_{robot_label}"
    expected = [os.path.join(folder, f"{prefix}_1.png"), os.path.join(folder, f"{prefix}_2.png")]
    if all(os.path.exists(p) for p in expected):
        return expected

    # The images are photos of a ROOM (floorplan), but the R-label in a file name is the label the
    # robot had when the photo was taken, which often differs from its label in task.json's config
    # (e.g. n_4 task3: FP316 is R4 in the config, the file says R2). So match by floorplan:
    #   task{N}_{type}[_{type}]_{fp}_R{k}_{i}.png   (a doubled "_simple_simple" also occurs)
    # If several robots' photos of this floorplan exist, prefer the one whose positions.json
    # robot_type matches this robot (same camera height), else the lowest R-label.
    if not os.path.isdir(folder):
        return expected
    pat = re.compile(rf"^task{task_num}_(?:{task_type}_)+{re.escape(fp)}_(R\d+)_(\d+)\.png$")
    sets: dict[str, list[tuple[int, str]]] = {}
    for name in os.listdir(folder):
        m = pat.match(name)
        if m:
            sets.setdefault(m.group(1), []).append((int(m.group(2)), os.path.join(folder, name)))
    if not sets:
        return expected
    if robot_label in sets:
        label = robot_label
    else:
        label = None
        if robot_name:
            pos_path = os.path.join(folder, f"task{task_num}_{task_type}_{fp}_positions.json")
            try:
                with open(pos_path, encoding="utf-8") as f:
                    pos = json.load(f)
                same = sorted({v.get("robot_label") for v in pos.values()
                               if isinstance(v, dict) and v.get("robot_type") == robot_name} & set(sets),
                              key=lambda s: int(s[1:]))
                label = same[0] if same else None
            except (OSError, ValueError):
                pass
        label = label or min(sets, key=lambda s: int(s[1:]))
    return [p for _, p in sorted(sets[label])]


def build_cda_task_config(task_n: str, data: dict, mode: str = "multi_room",
                          deadline_min: int = 20, n_robots: int = 4) -> dict:
    """
    task.json 데이터를 C-DA TaskConfig 형식으로 변환.
    n_robots: 사용할 로봇 수 설정 (configs의 키)
    """
    task = data["tasks"][task_n]
    agents = []

    # configs에서 해당 n_robots 설정 가져오기
    n_str = str(n_robots)
    if n_str not in task["configs"]:
        available = list(task["configs"].keys())
        raise ValueError(f"{task_n}에 n={n_robots} 설정 없음. 사용 가능: {available}")

    robot_list = task["configs"][n_str]

    # main_room 찾기 (single_room 모드용)
    main_fp = next(fp for fp, info in task["rooms"].items() if info["main_room"])

    for i, robot_ref in enumerate(robot_list, 1):
        robot_label = f"R{i}"
        robot_type = data["robots"][robot_ref["robot_n"]]
        fp = robot_ref["room"]

        if mode == "single_room":
            fp_for_image = main_fp
        else:
            fp_for_image = fp

        agents.append(_build_agent(
            task_n, task, robot_label, robot_type,
            fp, fp_for_image, data, mode, n_robots
        ))

    return {
        "task_id": task_n,
        "task": task["task"],
        "deadline_min": deadline_min,
        "agents": agents,
        # the main room: the task text says "the room" / "my desk" / "me" without naming it
        "main_room": fp_to_room_type(main_fp),
    }


def _build_agent(task_n, task, robot_label, robot_type, fp, fp_for_image, data, mode, n_robots):
    can = robot_type.get("robot_can", [])
    cannot = robot_type.get("robot_cannot", [])

    mobile = "can_navigate" in can
    robot_name = robot_type["robot_name"]

    payload_map = {"Mobile_Heavy": 20.0, "Mobile_Light": 5.0, "Gripper": None}
    payload_kg = payload_map.get(robot_name)

    mobility_note = ""
    if not mobile:
        mobility_note = (
            " To pass an item to another robot, that other robot must come to "
            "this robot's own room first."
        )

    # The prompt shows robot.json's natural-language "description" (humanoid robots; only the limits
    # are stated, 2026-12-07 decision). The CAN/CANNOT lists stay in robot.json for the
    # SMART-LLM/LaMMA-P skill mapping (external_inputs.SKILL_MAP) and the judge.
    capability = f"{robot_name}. {robot_type['description']}{mobility_note}"

    # hidden_objects: scene/room.json의 방(floorplan)별 hidden_objects만 사용한다 (data["rooms"][fp]).
    # 로봇이 이미지로 볼 수 없는 객체(닫힌 서랍/냉장고 안 등)를 알려주는 유일한 경로이며,
    # task.json의 rooms[fp]["hidden_objects"]는 더 이상 읽지 않는다.
    room_info = data["rooms"].get(fp, {})
    hidden_objects = room_info.get("hidden_objects", {})
    hidden_lines = []
    for container, obj_ids in hidden_objects.items():
        for oid in obj_ids:
            if oid in data["objects"]:
                hidden_lines.append(f"{data['objects'][oid]['object_name']} (in {container})")
    hidden_info = "\n".join(hidden_lines)

    # object_catalog: this room's real object list (ground truth), so Stage 1 can be told to
    # name has_items/see_items/env_state items only from this set -- the same list the external
    # LLM judge already checks hallucination against (see aggregate_results_jabung.py). This is the
    # room's FULL object list (room.json "object_n"), unlike hidden_objects above (only the objects
    # a robot cannot see). Only CDA-1116_SHJ reads it; CDA_stage deliberately ignores it.
    object_catalog = sorted({data["objects"][oid]["object_name"]
                             for oid in data["rooms"].get(fp, {}).get("object_n", [])
                             if oid in data["objects"]})

    images = get_image_paths(task_n, robot_label, fp_for_image, mode=mode, n_robots=n_robots,
                             robot_name=robot_name)

    return {
        "room": fp_to_room_type(fp),
        "mobile": mobile,
        "capability": capability,
        "payload_kg": payload_kg,
        "images": images,
        "hidden_info": hidden_info,
        "object_catalog": object_catalog,
    }


def build_agent_inputs(task_n: str, data: dict, mode: str = "multi_room", n_robots: int = 4) -> dict:
    """central/independent 베이스라인용 agent 입력 생성."""
    task = data["tasks"][task_n]
    agents = {}

    n_str = str(n_robots)
    robot_list = task["configs"][n_str]
    main_fp = next(fp for fp, info in task["rooms"].items() if info["main_room"])

    for i, robot_ref in enumerate(robot_list, 1):
        robot_label = f"R{i}"
        robot_type = data["robots"][robot_ref["robot_n"]]
        fp = robot_ref["room"]
        fp_for_image = main_fp if mode == "single_room" else fp

        a = _build_agent(task_n, task, robot_label, robot_type,
                         fp, fp_for_image, data, mode, n_robots)
        agents[robot_label] = {
            "capability": a["capability"],
            "mobile": a["mobile"],
            "images": a["images"],
            "hidden_info": a["hidden_info"],
            "fp": fp,
            "room_type": a["room"],
        }
    return agents


ROBOT_CODE_MAP = {
    "Gripper": 29,
    "Mobile_Heavy": 9,
    "Mobile_Light": 8,
}


def build_lamma_p_input(task_n: str, data: dict, n_robots: int = 4) -> dict:
    """LaMMA-P / SMART-LLM 입력 생성."""
    task = data["tasks"][task_n]
    main_fp = next(fp for fp, info in task["rooms"].items() if info["main_room"])
    robot_list = task["configs"][str(n_robots)]

    robot_codes = []
    for robot_ref in robot_list:
        robot_type = data["robots"][robot_ref["robot_n"]]
        robot_name = robot_type["robot_name"]
        code = ROBOT_CODE_MAP.get(robot_name)
        if code is None:
            raise ValueError(f"ROBOT_CODE_MAP에 없는 로봇 타입: {robot_name}")
        robot_codes.append(code)

    return {
        "task": task["task"],
        "robot list": robot_codes,
        "object_states": [],
        "trans": 0,
        "max_trans": 0,
        "_main_room_fp": main_fp,
    }


def log_usage_from_metrics(method: str, task_n: str, metrics: dict):
    usage_path = os.path.join(BASE, "usage_log.json")
    log = []
    if os.path.exists(usage_path):
        with open(usage_path, encoding="utf-8") as f:
            try:
                log = json.load(f)
            except json.JSONDecodeError:
                log = []

    prompt_tokens = metrics.get("prompt_tokens", 0)
    completion_tokens = metrics.get("completion_tokens", 0)
    total_tokens = prompt_tokens + completion_tokens
    calls_n = metrics.get("llm_calls", 0)

    entry = {
        "method": method,
        "task_n": task_n,
        "calls": calls_n,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }
    log.append(entry)

    with open(usage_path, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)

    USD_PER_1M_INPUT = 2.5
    USD_PER_1M_OUTPUT = 10.0
    KRW_PER_USD = 1400

    def tokens_to_krw(p_tok, c_tok):
        usd = (p_tok / 1_000_000) * USD_PER_1M_INPUT + (c_tok / 1_000_000) * USD_PER_1M_OUTPUT
        return usd * KRW_PER_USD

    this_cost = tokens_to_krw(prompt_tokens, completion_tokens)
    total_prompt = sum(e.get("prompt_tokens", 0) for e in log)
    total_completion = sum(e.get("completion_tokens", 0) for e in log)
    total_cost = tokens_to_krw(total_prompt, total_completion)

    print(f"  [usage] 이번 실행: {calls_n}회 호출, {total_tokens} tokens (약 {this_cost:.1f}원)")
    print(f"  [usage] 누적 총합: {total_prompt + total_completion} tokens (약 {total_cost:.1f}원)")


def log_usage(method: str, task_n: str, response):
    usage_path = os.path.join(BASE, "usage_log.json")
    log = []
    if os.path.exists(usage_path):
        with open(usage_path, encoding="utf-8") as f:
            try:
                log = json.load(f)
            except json.JSONDecodeError:
                log = []

    usage = getattr(response, "usage", None)
    if usage is None:
        return

    entry = {
        "method": method,
        "task_n": task_n,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
    }
    log.append(entry)

    with open(usage_path, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)

    total = sum(e["total_tokens"] for e in log)
    print(f"  [usage] 이번 호출: {entry['total_tokens']} tokens  |  누적 총합: {total} tokens")
