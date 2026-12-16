# 실험 실행 가이드

구조와 기본 실행 명령은 [`README.md`](README.md)와
[`Collaborate-Dont-Assign/README.md`](Collaborate-Dont-Assign/README.md)를 먼저 본다. 이 문서는
**새 task를 추가하는 법**과 **실행하면서 부딪히는 문제들**을 다룬다.

경로는 따로 적지 않으면 `Collaborate-Dont-Assign/` 기준이다. 모든 task는
`experiment/task/task.json` 하나에 들어 있고, 채점은 `experiment/judge_v19.py`의 LLM judge
(TF / GF / SC / CQ)로 통일돼 있다. LaMMA-P도 `run_lamma_p.py --task ... --n-robots ...`가 입력을
자동으로 만든다.

---

## 1. 새 task 추가하는 법

### 1-1. `experiment/task/task.json`에 항목 추가

기존 항목과 같은 스키마로 추가한다.

```json
{
  "task_n": "task11_abstract",
  "task": "자연어로 쓴 task 설명 (deadline, 요구사항 포함)",
  "deadline": 20,
  "rooms": { "FP304": {"main_room": true}, "FP14": {} },
  "configs": {
    "4": [{"robot_n": 0, "room": "FP304"}, {"robot_n": 1, "room": "FP304"},
          {"robot_n": 2, "room": "FP14"}, {"robot_n": 1, "room": "FP14"}]
  }
}
```

- `robot_n`은 `experiment/robot/robot.json`에 정의된 타입 번호(0=Gripper, 1=Mobile_Light, 2=Mobile_Heavy)다.
- `configs`는 로봇 수(2/3/4/6/8)별로 따로 정의한다. 실제로 돌릴 로봇 수만 있으면 된다.
- `rooms`의 FloorPlan이 `experiment/scene/room.json`에 있는지 먼저 확인한다.

### 1-2. 씬 이미지 캡처 (필요한 FloorPlan 사진이 아직 없을 때만)

Linux/Mac(또는 WSL)에서:

```bash
cd ai2thor_sim
python a.py --task task11_abstract --n 4 --room FP304
```

로봇마다 `c`로 이미지를 몇 장 캡처하면 `experiment/image/upscale/abstract/task11/n_4/`에 저장된다.
(task에 묶지 않고 방만 둘러보려면 `b.py --fp 304`.)

실험은 `experiment/image/downscale/`을 읽는다 (`loader.py` 기본값, `IMAGE_SET` 환경변수로 변경).
캡처한 사진을 줄여서 `downscale/` 아래 같은 경로에 넣어야 한다.

### 1-3. 돌려서 확인

```bash
cd Collaborate-Dont-Assign/experiment
../.venv/bin/python check_inputs.py                                              # 입력 점검
../.venv/bin/python run_cda.py --task task11_abstract --n-robots 4 --dry-run     # loader만 검증
../.venv/bin/python run_cda.py --task task11_abstract --n-robots 4 --mock        # API 없이 전체 흐름
../.venv/bin/python run_cda.py --task task11_abstract --n-robots 4               # 실제 실행
```

---

## 2. 알려진 이슈 / 주의사항

### 2-1. task 문구가 모호하면 LLM이 씬에 없는 물체를 상상해낸다

같은 로봇 구성에 같은 추상적 문구("20분 뒤 홈트레이닝, 공간 비우고 세팅해줘")로 반복 실행해도
실행마다 다르게 해석된다 (의자를 치우는 걸로 해석하기도 하고, 씬에 없는 요가매트/덤벨을 상상해
목표로 삼기도 한다). "Push the CoffeeTable...", "Clear the living room, move pillows and items off
the coffee table and sofa"처럼 구체적으로 쓰면 실제 씬의 물체를 정확히 참조한다. **재현성이
필요하면 task 문구를 구체적으로 쓴다.** 모호한 지시에서 플래너가 씬 그라운딩에 실패하는 것 자체가
관찰 결과가 될 수도 있어서, 일부러 추상적 문구로 실험할 수도 있다.

CDA의 Stage 1(Offer)에도 똑같이 적용된다. Stage 1 프롬프트에 ground-truth 물체 목록(`object_catalog`)을
넣어 주는 이유가 이 환각을 줄이기 위해서다.

### 2-2. LaMMA-P의 PDDL 어휘는 실행마다 바뀐다

GPT-4o가 predicate 이름(`object-at`/`at-location`/`located-at`)과 타입 이름(`item`/`object`/`thing`)을
실행마다 바꿔 쓴다. `experiment/convert_to_joint_plan.py`가 LaMMA-P 결과를 자연어로 바꿀 때 이
변동을 흡수하지만, 결과가 이상하면 원본 PDDL을 열어 predicate 이름부터 확인한다.

### 2-3. JSON에 Python `None`을 쓰지 말 것

데이터 파일(`task.json`, `room.json` 등)에는 반드시 `null`로 쓴다.

### 2-4. AI2-THOR 해상도

AI2-THOR Controller를 너무 큰 해상도(`height=1000, width=1000` 등)로 띄우면 디스플레이 환경에 따라
실패할 수 있다. `ai2thor_sim/a.py`, `b.py`는 기본 `width=640, height=480`으로 띄운다. 그래도
안 되면 더 낮춘다.

### 2-5. 토큰/비용 로그

실행은 `experiment/usage_log.json`에 누적 기록된다. 배치를 돌리기 전에 최근 항목을 보면 호출 수와
비용을 가늠할 수 있다.

### 2-6. 실험 스크립트는 WSL/Mac에서 실행

runner는 Bash와 POSIX 경로를 쓴다. 네이티브 Windows PowerShell에서는 실행하지 않고, WSL 안의
Linux 파일시스템(`~/journal_co`)에서 실행한다. `.venv`는 OS마다 따로 만든다.

---

## 3. 전체 task를 한 번에 돌릴 때

abstract task1~10, 4로봇 배치 스크립트가 있다.

```bash
cd Collaborate-Dont-Assign/experiment
bash run_abstract_n4_baselines.sh        # baseline 4개
bash run_abstract_n4_cda.sh              # CDA
../.venv/bin/python compare_run.py --run 1
bash run_judge.sh 1                      # judge + 점수 포함 비교표 (GEMINI_API_KEY 필요)
```

다른 조합(simple, 다른 로봇 수)은 위 스크립트를 참고해 bash 루프를 짜서 돌린다.
