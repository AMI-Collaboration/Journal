"""
모든 방법(CDA, Central, Independent, LaMMA-P, SMART-LLM)이 같이 쓰는 Joint Plan 출력 형식.

### Joint Plan

[t=0]
- R1: Slice the bread on the counter.
- R3: Clear the floor in the living room.

[t=1]
- R1: Give the sandwich to R2.

태그([LOCAL], [PASS], [RECEIVE], [ASK_HELP], [HELP])는 CDA의 단계 구조에서 나오는 CDA 고유의 표시라서
CDA 출력에만 붙는다 (예: "- R1 [PASS] Give the sandwich to R2."). Baseline(Central, Independent,
LaMMA-P, SMART-LLM)은 태그 없이 "- R<n>: 문장"으로 쓰고, 협업은 문장 자체로 드러난다.

시간 규칙: step 하나 = t 한 칸(ASK_HELP 포함), 한 로봇은 같은 t에 한 가지만,
다른 step이 끝나야 하는 일은 더 뒤의 t, 상관없는 일은 같은 t에 병렬.
step 번호와 (after ...) 표기는 쓰지 않는다.

이 파일에는 baseline이 같이 쓰는 입력 도우미(사진 인코딩, 로봇 관측 텍스트)도 들어 있다.
사진은 CDA_stage/llm.py와 같은 방식(원본 그대로 + detail "low")으로 보낸다.
"""
import base64
import mimetypes
import os
import re

TAGS = ("LOCAL", "PASS", "RECEIVE", "ASK_HELP", "HELP")

# 프롬프트에 그대로 넣는 출력 형식 설명 (Central). 태그 없음: 협업은 문장으로 쓴다.
FORMAT_SPEC = """## Output Format
Write the joint plan in exactly this format:

### Joint Plan

[t=0]
- R<n>: <one short English sentence>
- R<n>: <one short English sentence>

[t=1]
- R<n>: <one short English sentence>

When robots work together (for example one robot gives an object to another, or helps another
robot), say so in the sentence and name the other robot.

Time rules:
- t is a time step of about one minute. Every step is one action and takes exactly one time step.
- A robot does only one step at each t.
- A step that needs another step to be finished first must have a larger t than that step.
- Steps that do not depend on each other can happen at the same t.

Rules:
- Within each [t=...] block, list robots in order (R1, R2, ...).
- Do not write step numbers, durations, or "(after ...)" notes.
- Output ONLY the plan, starting with "### Joint Plan"."""


# ---------------------------------------------------------------- 입력 도우미
def image_part(path: str, detail: str = "low"):
    """CDA_stage/llm.py의 _image_part와 같은 방식. 없는 사진은 None."""
    if not os.path.exists(path):
        return None
    mime = mimetypes.guess_type(os.path.basename(path))[0] or "image/png"
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail}}


def missing_images(agents: dict) -> dict:
    """{로봇 라벨: [없는 사진 경로, ...]} (없는 사진이 있는 로봇만)."""
    out = {}
    for label, info in agents.items():
        miss = [p for p in info["images"] if not os.path.exists(p)]
        if miss:
            out[label] = miss
    return out


def warn_missing_images(agents: dict) -> dict:
    miss = missing_images(agents)
    for label, paths in miss.items():
        for p in paths:
            print(f"  ⚠️  [{label}] 사진 없음: {p}")
    return miss


def hidden_text(info: dict) -> str:
    """안 보이는 물건 목록. loader의 hidden_info는 한 줄에 하나인 문자열이다."""
    lines = [ln.strip() for ln in (info.get("hidden_info") or "").splitlines() if ln.strip()]
    return "\n".join(f"  - {ln}" for ln in lines) if lines else "  (none)"


def mobility_text(info: dict) -> str:
    """Same sentence as CDA Stage 1 (CDA-re/core.py Robot.mobility)."""
    if info.get("mobile"):
        return "mobility: you can move between rooms"
    return "mobility: you are FIXED IN PLACE and cannot leave your spot"


def robot_line(label: str, info: dict) -> str:
    """Same fields as the CDA Stage 1 robot header (CDA-re/stage1_offer.py robot_header):
    id | room | MOBILE or FIXED | capability."""
    tag = "MOBILE" if info.get("mobile") else "FIXED"
    return f"- {label} | {info['room_type']} | {tag} | {info['capability']}"


# ---------------------------------------------------------------- 형식 맞추기
_T_RE = re.compile(r"^\s*\[\s*t\s*=\s*(\d+)\s*\]\s*$", re.I)
_STEP_RE = re.compile(r"^\s*[-*•]?\s*(R\d+)\s*(?:\[\s*([A-Za-z_ ]+?)\s*\])?\s*:?\s*(.+?)\s*$")
_TRAIL_RE = re.compile(r"\s*\((?:r\d+_s\d+|after[^)]*)\)\s*$", re.I)


def parse_plan(text: str) -> list:
    """LLM 출력에서 (t, 로봇, 태그, 문장)을 읽는다. 태그가 없는 줄(baseline)은 tag=None.
    형식에 안 맞는 줄은 무시한다."""
    steps, t = [], None
    for line in (text or "").splitlines():
        m = _T_RE.match(line)
        if m:
            t = int(m.group(1))
            continue
        m = _STEP_RE.match(line)
        if m and t is not None:
            tag = m.group(2).strip().upper().replace(" ", "_") if m.group(2) else None
            sentence = _TRAIL_RE.sub("", m.group(3)).strip()
            if (tag is None or tag in TAGS) and sentence:
                steps.append({"t": t, "robot": m.group(1).upper(), "tag": tag, "text": sentence})
    return steps


def _robot_key(robot: str) -> int:
    return int(robot[1:]) if robot[1:].isdigit() else 10 ** 6


def render(steps: list) -> str:
    """(t, 로봇, 태그, 문장) 목록 -> 공통 Joint Plan 텍스트. 같은 t 안에서는 로봇 번호 순.
    태그가 있으면 "- R1 [PASS] ..." (CDA), 없으면 "- R1: ..." (baseline)."""
    lines = ["### Joint Plan"]
    by_t = {}
    for i, s in enumerate(steps):
        by_t.setdefault(s["t"], []).append((i, s))
    for t in sorted(by_t):
        lines += ["", f"[t={t}]"]
        for _, s in sorted(by_t[t], key=lambda x: (_robot_key(x[1]["robot"]), x[0])):
            lines.append(f"- {s['robot']} [{s['tag']}] {s['text']}" if s.get("tag") else f"- {s['robot']}: {s['text']}")
    return "\n".join(lines)


def normalize(text: str):
    """LLM이 쓴 Joint Plan을 공통 형식으로 다시 렌더링한다.
    반환: (정리된 텍스트, 읽은 step 목록). 한 줄도 못 읽으면 원문을 그대로 돌려준다."""
    steps = parse_plan(text)
    if not steps:
        return (text or "").strip(), []
    return render(steps), steps
