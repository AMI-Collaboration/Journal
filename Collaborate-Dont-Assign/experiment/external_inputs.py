"""
SMART-LLM / LaMMA-P에 넣는 입력을 다른 방법(CDA, Central, Independent)과 똑같이 만든다.

- 로봇: 방, 고정 여부, 다른 방법과 같은 능력 문장(capability) + 그 능력을 SMART-LLM/LaMMA-P의 skill
  이름으로 옮긴 목록(skills). skills는 같은 robot.json CAN 목록을 그쪽 어휘로 바꾼 것일 뿐이다.
  (원본 few-shot 프롬프트가 skill 이름으로 분해·할당하기 때문에 남긴다.)
- 관측: 로봇별 사진 2장 + 안 보이는 물건 목록 (Central과 같은 내용). 물체 목록은 주지 않는다.
"""
import os

from loader import build_agent_inputs

# robot.json CAN -> SMART-LLM / LaMMA-P skill 이름 (resources/actions.py 어휘)
SKILL_MAP = {
    "can_navigate": ["GoToObject"],
    "PickupLightObject": ["PickupObject", "PutObject", "DropHandObject"],
    "PickupHeavyObject": ["PickupObject", "PutObject", "DropHandObject"],
    "PushFurniture": ["PushObject", "PullObject"],
    "SliceObject": ["SliceObject"],
    "PourObject": ["PourObject"],
    "OpenCloseObject": ["OpenObject", "CloseObject"],
    "ToggleObject": ["SwitchOn", "SwitchOff"],
    "CleanObject": ["CleanObject"],
    "CookObject": ["CookObject"],
    "PassReceiveObject": [],
}


def robot_skills(can: list) -> list:
    # Every robot gets GoToObject. In SMART-LLM / LaMMA-P a "location" is an object, so GoToObject also
    # means reaching another object in the same room. A fixed robot (stands at one spot, can handle what
    # it sees) needs it too; without it LaMMA-P's PDDL cannot let the fixed robot touch anything but the
    # object it starts at (run1, 2026-12-07). Leaving the room is ruled out by the capability sentence.
    out = ["GoToObject"]
    for c in can:
        for s in SKILL_MAP.get(c, [c]):
            if s not in out:
                out.append(s)
    return out


def build_external_input(task_n: str, data: dict, n_robots: int, mode: str = "multi_room") -> dict:
    """run_llm_cda.py / LaMMA-P CDA 버전이 읽는 입력 json 내용."""
    task = data["tasks"][task_n]
    agents = build_agent_inputs(task_n, data, mode=mode, n_robots=n_robots)
    robots, observations = [], []
    for i, (label, info) in enumerate(agents.items(), start=1):
        ref = task["configs"][str(n_robots)][i - 1]
        rt = data["robots"][ref["robot_n"]]
        can = rt.get("robot_can", [])
        room = info["room_type"].replace("_", " ")
        robots.append({
            "name": f"robot{i}",
            "room": room,
            "mobile": "can_navigate" in can,
            "skills": robot_skills(can),
            "capability": info["capability"],
        })
        hidden = [ln.strip() for ln in (info.get("hidden_info") or "").splitlines() if ln.strip()]
        observations.append({"label": f"robot{i}", "room": room,
                             "images": [os.path.abspath(p) for p in info["images"]], "hidden": hidden})
    return {"task_id": task_n, "task": task["task"], "robots": robots, "observations": observations,
            "_agents": agents}
