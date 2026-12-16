# AAMAS — CDA: Collaborate, Don't Assign

멀티로봇 가정용 협업 계획(task planning) 연구 프로젝트. 우리 방법(CDA)과 4개 baseline
(Central, Independent, LaMMA-P, SMART-LLM)을 같은 task·로봇·사진으로 LLM judge로 비교 평가한다.

## 1. 저장소 구조

```
journal_co/
├── Collaborate-Dont-Assign/   실험 코드 전체 (CDA + baseline + 입력 + 결과 + judge). 실행은 여기서
│   ├── CDA-re/                CDA 파이프라인 (Stage 1~4), prompts/, tests/
│   ├── experiment/            runner, task/scene/robot 데이터, 이미지, judge, 결과
│   ├── LaMMA-P/               run_lamma_p.py가 쓰는 부분 (scripts, PDDL, Fast Downward 소스, api_key 위치)
│   ├── SMART-LLM/             run_smart_llm.py가 쓰는 부분 (scripts, few-shot prompts)
│   ├── requirements.txt
│   └── README.md              설치/실행 방법 (이 문서보다 자세함)
├── ai2thor_sim/               AI2-THOR 씬 직접 조작/캡처 도구
│   ├── a.py                   task 기반 캡처 → Collaborate-Dont-Assign/experiment/image/upscale/ 에 저장
│   ├── b.py                   FloorPlan 번호만으로 조작/캡처 → ai2thor_sim/screenshot/
│   └── scripts/               run_capture.py (a.py 래퍼), capture_images.py
├── docs/                      문서 폴더 (현재 비어 있음)
├── EXPERIMENT_GUIDE.md        새 task 추가 / 실행 중 부딪히는 문제들
└── 방법론 정리 ... .html
```

설치와 실행 명령은 [`Collaborate-Dont-Assign/README.md`](Collaborate-Dont-Assign/README.md)를 따른다.
`experiment/` 안의 파일 설명은 `Collaborate-Dont-Assign/experiment/` 쪽 문서와 코드 주석을 본다.

## 2. 방법론 — CDA (`CDA-re/`)

CDA는 **고수준(high-level) 플래너**다 — 로봇의 이동 경로, 손의 움직임, 이동 소요 시간을 직접
추적하지 않는다. 한 스텝은 짧은 자연어 문장 + 몇 개의 필드(타입, 방, 아이템, 상대 로봇, enables)로
표현된다.

### 파이프라인 (4단계)

```
Stage 1  Offer            각 로봇이 "내가 뭘 할 수 있는지"를 동시에 선언 (can_do / can_help /
                          need_from_others / has_items)
Stage 2  Local Plan       각 로봇이 자기 역할의 계획을 동시에 작성 (LOCAL/PASS/RECEIVE/ASK_HELP)
Stage 3  Edge Proposal    각 로봇이 다른 로봇의 요청(ASK_HELP/RECEIVE)에 YES/NO로 답함
Stage 4  Graph Alignment  코드가 그래프를 분석하고, LLM 1회 호출로 정렬(링크/순서/중복 제거)을
                          결정하면 규칙이 그 결정을 검증한다 → Joint Plan 렌더링
```

Stage 1~3은 로봇마다 병렬(asyncio.gather)로 실행되고, 각 단계 사이에 배리어가 있다. Stage 4는
중앙에서 한 번만 실행된다. 단계별 코드는 `CDA-re/stage1_offer.py` ~ `stage4_alignment.py`,
프롬프트는 `CDA-re/prompts/`에 있다.

### 핵심 설계 원칙

- **"LLM이 결정하고, 규칙은 검증만 한다."** 규칙은 LLM의 결정을 다시 쓰지 않는다 — 받아들이거나,
  거부하고 그 이유를 기록할 뿐이다.
- 무엇이든 조용히 사라지지 않는다 — 모든 제거(drop/remove)는 이유와 함께 리포트에 남는다.
- 스텝 id(`r2_s3`)는 코드만 만들고 절대 바뀌지 않는다. 실행 순서는 `Plan.order`에 별도로 관리되어,
  Stage 3에서 새 스텝이 끼어들어도 기존 id가 밀리지 않는다.

### Step 종류

| 타입 | 의미 |
|---|---|
| `LOCAL` | 자기 방에서 혼자 하는 일 |
| `PASS` | 로봇 j에게 물건 o를 줌 (집고 운반하는 것까지 포함; 둘 중 이동 가능한 쪽이 움직임) |
| `RECEIVE` | 로봇 i가 가진 물건 o를 원함 |
| `ASK_HELP` | 도움이 필요함. 특정 로봇을 지명하지 않고 조건만 말함 ("소파를 들 수 있는 사람") |
| `HELP` | 로봇 j의 방으로 가서 j의 일을 대신 해줌 |

순서 규칙: `PASS → RECEIVE` 엣지, `HELP → ASK_HELP` 엣지, 한 로봇 자신의 스텝은 작성한 순서대로
(SEQ 엣지), Stage 4가 로봇 간 `ORDER` 엣지를 추가로 걸 수 있다.

### Ablation 옵션

| 플래그 (`run_cda.py`) | 의미 |
|---|---|
| `--no-offer` | Stage 2가 다른 로봇의 offer를 못 봄 |
| `--no-proposal` | 로봇이 응답하지 않고, 코드가 가능한 모든 답을 만들어 Graph LLM이 중앙에서 결정 |
| `--no-graph-llm` | 규칙만 사용 — 요청마다 첫 번째로 유효한 답을 그대로 채택 |

## 3. 빠른 실행

```bash
git clone https://github.com/AMI-Collaboration/Journal.git journal_co
cd journal_co/Collaborate-Dont-Assign
bash setup.sh                       # .venv 생성 + 패키지 설치 + Fast Downward 빌드 (LaMMA-P용, 약 1분)
                                    # g++/cmake 필요: sudo apt install build-essential cmake

cd experiment
export OPENAI_API_KEY=...           # CDA / baseline
export GEMINI_API_KEY=...           # judge

DRY=1 bash gen_plan.sh 1 abstract 1 4     # API 없이 입력만 점검
bash gen_plan.sh 1 abstract 1 4           # run1, abstract task1, 4로봇: 5개 방법의 Joint Plan 생성
bash judge_task.sh 1 abstract 1 4         # LLM judge -> task1/judge.json + 점수표
```

인자는 `RUN KIND(abstract|simple) TASK(1|1,2,3|all) N(2|4|6)`. 방법 일부만: `bash gen_plan.sh 1 abstract 1 4 cda`.
일괄: `run_abstract_n4_cda.sh`, `run_abstract_n4_baselines.sh`, `run_abstract_n2_n6_*.sh`, `run_simple_one_task.sh`.
비교표: `../.venv/bin/python compare_run.py --run 1`.

API 없이 확인: `run_cda.py ... --mock` 또는 `--dry-run`, `run_central.py ... --dry-run`.
테스트(API 없음): `python CDA-re/tests/test_example.py`.

## 4. API 키

키 파일은 git에 올라가지 않는다 (`.gitignore`). 환경변수(`OPENAI_API_KEY`, `GEMINI_API_KEY`)를 우선
쓰고, 없으면 아래 파일을 읽는다.

```
Collaborate-Dont-Assign/LaMMA-P/api_key.txt          ← OpenAI
Collaborate-Dont-Assign/LaMMA-P/gemini_api_key.txt   ← Gemini (judge)
```

## 5. AI2-THOR (선택 사항)

정의된 task를 그대로 돌릴 때는 필요 없다 — 씬 사진이 `experiment/image/`에 이미 있다. 새 방이나 새
task의 사진을 직접 찍을 때만 필요하다.

```bash
pip install ai2thor opencv-python
```

AI2-THOR는 Linux/Mac 빌드만 있다. Windows에서는 WSL에서 실행한다 (`b.py`의 실시간 탑뷰 창은
WSLg가 필요하며, 안 되면 `--no-topdown`).

```bash
cd ai2thor_sim
python b.py --fp 21                                      # FloorPlan21 조작/캡처
python a.py --task task1_abstract --n 4 --room FP304     # task의 특정 방만 캡처
python scripts/run_capture.py --task task1_abstract --fp FP14 --n-robots 4
```

조작키: `w/a/s/d` 이동, `i/k` 고개 위/아래, `j/l` 좌/우 회전, `o` 열기/닫기, `t` 켜기/끄기,
`p` 집기/내려놓기, `b` 깨뜨리기, `v` 더럽히기/닦기, `c` 캡처, 숫자키 로봇 전환, `x` 종료.

`a.py`와 `run_capture.py`는 `Collaborate-Dont-Assign/experiment/image/upscale/` 아래에 저장한다.
실험이 읽는 `image/downscale/`은 여기서 따로 줄여서 만들어야 한다. 실험 폴더 위치는
`EXPERIMENT_DIR` 환경변수로 바꿀 수 있다.
