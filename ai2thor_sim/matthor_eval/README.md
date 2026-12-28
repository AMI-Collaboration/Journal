# MAT-THOR 평가 (SMART-LLM / LaMMA-P 방식 재현)

이 프로젝트의 Joint Plan을 AI2-THOR에서 실제로 실행하고, SMART-LLM(IROS 2024)과 LaMMA-P(ICRA 2025)가
쓴 지표로 채점한다. 새 지표는 만들지 않는다. LLM은 어디에도 쓰지 않는다(Ground Truth, 계획 변환, 채점 모두).
기존 계획 생성 코드, 프롬프트, 결과 파일은 건드리지 않는다.

| 근거 | 위치 | 이 폴더가 본 버전 |
|---|---|---|
| SMART-LLM 논문 | arXiv 2309.10062v2, V-A(데이터셋), V-D(Evaluation Metrics) | |
| LaMMA-P 논문 | arXiv 2409.20560v2, V-A(MAT-THOR), V-B(Evaluation Metrics and Baselines) | |
| SMART-LLM 코드 | https://github.com/SMARTlab-IU/SMART-LLM | `be42930050f7d4d8f2fad027aff14a699c3300aa` |
| LaMMA-P 코드 | https://github.com/tasl-lab/LaMMA-P | `014ec981e0a7013e7bb7149c1c2dd12864800075` |

두 저장소 모두 라이선스 파일이 없다. 그래서 평가 **코드 파일은 복사하지 않고** 줄 번호를 밝힌 포팅만 두었고,
테스트는 로컬 clone에서 원본 파일을 읽어 그대로 실행한다. 데이터(`data/final_test/`, `resources/robots.py`)는
재현에 필요해서 바이트 그대로 `official_data/`에 두었다(커밋과 sha256은 `official_data/SOURCE.json`).

## 1. 구성

```
matthor_eval/
  gt.py          공식 데이터 가져오기, 안전한 파싱, 프로젝트 태스크와의 매핑
  adapter.py     Joint Plan 문장 -> 공식 스킬 호출 + 공식 code_plan 형식 (번역만, 수정 없음)
  executor.py    AI2-THOR 실행 (공식 aithor_connect.py의 동기식 포팅)
  metrics.py     GCR, Exe, TCR, RU, SR 두 가지, Eff_reconstructed
  evaluate.py    실행 진입점: 실행, 채점, JSON/CSV 저장, 집계
  official_data/ 공식 저장소 파일 사본 (수정 금지) + SOURCE.json
  ground_truth/  matthor_gt.json (공식 레코드 109개), task_mapping.json (프로젝트 30개 태스크 매핑)
  tests/         test_offline.py, test_sim.py, official.py, official_e2e.py
```

## 2. 실행

AI2-THOR는 공식 저장소가 지금 설치하는 버전(requirements에 버전 고정이 없음 → 5.0.0)을 쓴다.
공식 코드가 쓰는 `ObjectNavExpertAction`, `GetMapViewCameraProperties`가 프로젝트의 2.7.2에는 없다.

```bash
python -m venv ~/matthor_ref/venv && ~/matthor_ref/venv/bin/pip install -r requirements.txt
PY=~/matthor_ref/venv/bin/python
cd ai2thor_sim/matthor_eval

$PY evaluate.py                                   # run1, 4로봇, MatThor 전 태스크, 전 method, 두 모드
$PY evaluate.py --tasks mat_compound_7 --methods ours_cda
$PY evaluate.py --reuse-trace                     # 저장된 실행 기록으로 지표만 다시 계산 (시뮬레이터 없이)
$PY evaluate.py --strict-mapping                  # 명령문이 공식 문장과 글자까지 같지 않은 태스크 제외
$PY evaluate.py --nav teleport                    # 이동을 순간이동으로 대체 (빠름, 지표에는 영향 없음: 4.2절)

# Ground Truth 다시 만들기 (공식 저장소를 clone해 둔 폴더를 가리킨다)
git clone https://github.com/tasl-lab/LaMMA-P ~/matthor_ref/LaMMA-P
git clone https://github.com/SMARTlab-IU/SMART-LLM ~/matthor_ref/SMART-LLM
$PY gt.py --official-root ~/matthor_ref

# 테스트
$PY -W ignore -m unittest discover -s tests -v
$PY tests/official_e2e.py <.../eval_matthor/<method>.trace.json>     # 공식 스크립트 전체 실행과 비교
```

## 3. 기존 프로젝트와의 연동, 결과 저장 구조

입력은 기존 결과 파일 그대로다: `experiment/results/final/<run>/<n>robot/matthor/<task>/<method>.json`의
`raw_result.joint_plan_text`. 그 폴더에 있는 method 파일을 전부 같은 코드로 평가한다(`*_io_log`, `judge*` 제외).
지금 MatThor 폴더에 있는 method는 `ours_cda`, `baseline_lamma_p` 둘뿐이다. Central, Independent, SMART-LLM
결과가 같은 형식으로 생기면 추가 작업 없이 같이 평가된다.

```
.../matthor/<task>/eval_matthor/<method>.original_code.json     모드별 결과 1개씩
.../matthor/<task>/eval_matthor/<method>.paper_definition.json
.../matthor/<task>/eval_matthor/<method>.trace.json             변환된 계획, 행동별 실행 기록, 최종 객체 상태
experiment/results/final/<run>/eval_matthor/per_task.csv        태스크 x method x 모드
experiment/results/final/<run>/eval_matthor/summary.csv|json    method x 모드 x 로봇 수 x 태스크 유형(+ALL)
```

결과 JSON은 `task_id, task_type, method, floor_plan, evaluation_mode, metrics, details`에 더해
`null_reasons`(계산 못 한 값의 이유), `ground_truth`(공식 파일·줄·커밋), `environment`(AI2-THOR 버전, seed,
초기 상태 해시)를 담는다. 계산할 수 없는 값은 0이 아니라 `null`이고 이유가 적힌다.
집계의 모든 평균에는 분모(`*_n`)가 같이 나온다. RU와 Eff는 성공 태스크만 본 값과 그 분모도 따로 낸다.

모든 method에 같은 것: 평가 코드, FloorPlan, 초기 객체 상태(해시로 확인), 로봇 수(프로젝트 `task.json`의 구성),
로봇 시작 위치(seed), Ground Truth.

## 4. 지표별 출처

두 저장소의 `data/aithor_connect/end_thread.py`와 `aithor_connect.py`는 **바이트까지 같다.** 즉 공개된
"LaMMA-P 평가 코드"는 SMART-LLM의 것이다.

| 지표 | `original_code` 모드 | `paper_definition` 모드 |
|---|---|---|
| GCR | `end_thread.py:17-77` 포팅 (`metrics.gcr_original`) | 논문 문장대로 조건 단위 (`metrics.gcr_paper`) |
| Exe | `aithor_connect.py:88-167`의 집계, `end_thread.py:12` (`executor`, `metrics.exe_original`) | 계획의 모든 행동을 분모로 (`metrics.exe_paper`) |
| TCR | `end_thread.py:79-80`: `gcr == 1.0` | 같음 (SMART-LLM V-D) |
| RU | `end_thread.py:82-90` 포팅 (`metrics.ru_original`) | 같은 식. 논문에는 중간값 식이 없다 |
| 전환 횟수 | `execute_plan.py:6-15 append_trans_ctr` 포팅 | 같음 |
| SR_SMART_LLM | `end_thread.py:92-93`: `tc == 1 and ru == 1` | SMART-LLM V-D: GCR과 RU가 모두 1 |
| SR_LAMMA_P | (공개 코드에 없음. 정의대로 `GCR == 1`) | LaMMA-P V-B: 모든 목표 달성 |
| Eff | 없음 → `null` | `Eff_reconstructed` (4.4절) |

### 4.1 GCR
- `original_code`: 공개 코드 그대로다. 이름은 부분 문자열로 맞추고(`obj_name in obj["name"]`), 조건을 만족하는
  **객체마다 1씩** 더하고, 분모는 `object_states` 항목 수다. 그래서 GCR이 1을 넘을 수 있고, 그러면
  `gcr == 1.0`이 거짓이라 TCR이 0이 된다(예: 냉장고에 상추와 토마토가 모두 들어가면 항목 1개에 2점 → GCR 2.0).
  처리하는 상태는 SLICED, OFF, ON, HOT, COOKED, OPENED, CLOSED, PICKED 8개뿐이다. 데이터셋에 있는 BROKEN,
  EMPTY, `"Sliced"`는 어떤 분기에도 걸리지 않아 항상 미충족이다.
- `paper_definition`: 조건 하나(객체의 상태 하나, 또는 "용기 안에 물건 하나")를 한 번만 센다. 값은 0~1.
  이름은 AI2-THOR 객체 유형과 대소문자 무시로 비교한다. BROKEN(`isBroken`)과 EMPTY(담긴 것 없음)는
  공개 코드에 없는 **확장**이고 결과에 `extension: true`로 표시된다.
- 두 모드 모두 실행 후의 `metadata["objects"]`만 본다. 계획에 행동이 있었다는 이유로 달성 처리하지 않는다.

### 4.2 Exe
공식 실행기가 세는 것: PickupObject, PutObject, ToggleObjectOn/Off, OpenObject, CloseObject, SliceObject,
ThrowObject, BreakObject. 전부 `forceAction=True`로 보내고, `metadata['errorMessage'] == ""`이면 성공이다.
**세지 않는 것**: 이동과 회전(ObjectNavExpertAction, MoveAhead, Rotate*), Done, 그리고 CleanObject(스킬은 큐에
넣지만 실행기에 분기가 없어 아무 일도 일어나지 않는다). 이 구현도 똑같이 센다.
`forceAction=True`라서 거리와 시야는 성공 여부에 관여하지 않는다. 닫힌 냉장고에 넣기, 빈손으로 놓기 같은
것은 그대로 실패한다.
- `paper_definition`: "계획의 행동 중 실행 가능한 비율"이라는 문장에 맞춰, 공식 스킬로 표현할 수 없는 단계
  (로봇 간 건네주기, boil 등)와 CleanObject도 분모에 넣고 실패로 센다. 로봇 간 메시지("Ask R2 to ...")는
  행동이 아니라서 뺀다. 이 해석은 논문에 식이 없어서 우리가 정한 것이다.

### 4.3 RU와 전환 횟수
`append_trans_ctr`는 `code_plan.py`(LLM이 쓴 파이썬 코드)를 빈 줄로 나눈 조각 중 `def`, `threading.Thread`,
`join`이 없고 `)`로 끝나는 조각을 센다. 이 프로젝트의 계획은 코드가 아니므로 Adapter가 공식 예제
(`data/pythonic_plans/*_solution.py`)와 같은 모양의 `code_plan`을 만들고, 그 텍스트에 원본 함수를 그대로 적용한다.
- block: 한 로봇이 연속된 time step 동안 하는 일(한 step 이상 쉬면 새 block) → 함수 하나
- stage: 시간이 겹치는 block들(병렬) → thread로 같이 시작. 앞 stage의 block이 모두 끝난 뒤 시작하는 block은
  새 stage → 전환 1회. SMART-LLM V-A의 "한 로봇 그룹이 끝내고 다른 그룹이 넘겨받는다"에 해당한다.
- time step은 계획에 적힌 그대로다. 순서를 바꾸거나 병렬화하지 않는다.

RU 식은 `max_trans`가 있어야 한다. LaMMA-P의 `*pddl*.json` 파일에는 `max_trans`가 없고 `min_trans`만 있다.
같은 명령·같은 FloorPlan·같은 목표·같은 `trans`의 레코드가 다른 공식 파일에 있으면 그 `max_trans`를 출처와
함께 붙였고(`max_trans_source`), 없으면 RU는 `null`이다. 30개 중 18개가 여기에 해당한다.

### 4.4 Eff
공개 코드에 Eff를 계산하는 곳이 없다. `scripts/count_actions.py`는 `combined_plan.py`의 괄호 쌍 수를 세서
출력만 한다(경로도 작성자 PC로 고정). 그래서 `Eff`는 두 모드 모두 `null`이고, `paper_definition` 모드에
`Eff_reconstructed`를 따로 둔다.
- 태스크별: `min_trans / 계획의 스킬 호출 수`. 집계: 성공(SR_LAMMA_P = 1) 태스크의 `Σ min_trans / Σ 호출 수`.
- 가정 세 가지: (1) "ground truth time steps"가 데이터의 `min_trans`다. (2) "action time steps"가 계획에 적힌
  스킬 호출 수다(`count_actions.py`의 방식). (3) 비의 방향은 GT/실제다(논문 표에서 높을수록 좋음).
- 주의: `min_trans`는 이동(GoToObject)까지 센 값으로 보인다. 이동을 문장으로 쓰지 않는 계획(CDA)은
  호출 수가 적게 나와 유리하다. method 간 Eff 비교에는 쓰지 말 것.

## 5. Adapter 규칙 (번역만 한다)

모든 method가 같은 입력(`joint_plan_text`)과 같은 규칙을 쓴다. 고정된 동사 표와 객체 사전이고 LLM은 없다.

| 문장 | 공식 스킬 |
|---|---|
| Go/Move to X | GoToObject(X) |
| Pick up / Take / Grab X | PickupObject(X) |
| Put (down) / Place / Store X in/on Y | PutObject(X, Y). 물건이 여럿이면 하나씩 |
| Bring / Move / Carry X to Y | 그 로봇이 계획상 X를 들고 있지 않으면 PickupObject(X) + PutObject(X, Y), 들고 있으면 PutObject만. 계획 문장만 보고 정한다 |
| Slice, Break, Open, Close, Switch/Turn on·off, Throw | 같은 이름의 스킬 |
| Wash / Clean X | CleanObject(X): 공식 스킬이지만 공식 실행기가 실행하지 않는다 |
| Give / Receive (로봇 간 건네주기), boil, clear, prepare 등 | 공식 스킬 없음 → `unsupported`로 남김 |
| Ask R2 to ... | 메시지 → 행동이 아님 |

하지 않는 것: 빠진 행동 추가(냉장고 열기 등), 실패한 행동 재시도, 대상 바꾸기, 순서 변경.
장면에 없는 이름은 그대로 두고, 실행기에서 "시도했고 실패"로 기록된다(`official_would_crash: true`.
공식 코드는 이 경우 `UnboundLocalError`로 죽고 지표를 출력하지 않는다).

## 6. 논문과 공개 코드의 차이, 그리고 이 구현의 선택

| # | 내용 | 이 구현 |
|---|---|---|
| 1 | LaMMA-P 논문의 SR은 "모든 목표 달성"인데, 공개 `end_thread.py`는 SMART-LLM의 `tc == 1 and ru == 1` | 둘 다 기록 (`SR_LAMMA_P`, `SR_SMART_LLM`) |
| 2 | LaMMA-P 논문의 RU는 "성공한 실행의 전환 횟수 합과 GT 합의 비"인데, 공개 코드는 SMART-LLM의 태스크별 식 | 태스크별 `RU`는 코드 식. 논문 문장대로 합의 비를 낸 값은 `RU_LAMMA_P_reconstructed`(방향은 GT/실제로 가정)로 집계에만 둠 |
| 3 | LaMMA-P 공개 `execute_plan.py`는 데이터를 읽지 않고 `floor_no = 1`, `no_trans_gt = 0`, `max_trans = 10`을 고정 | 쓰지 않음. 그 값으로 낸 RU는 `details.RU_lamma_p_public_execute_plan_defaults`에 참고용으로만 기록 |
| 4 | Eff 구현이 공개되어 있지 않음 | `Eff = null`, `Eff_reconstructed`로 분리 (4.4절) |
| 5 | 공식 로더(`run_llm.py:95-101`, `pddlrun_llmseparate.py:911-917`)는 `json.loads`로 읽어 `None`이 든 줄(43개)과 깨진 줄(6개)에서 죽고, 값을 **위치**로 읽어 `min_trans`를 `max_trans` 자리에 넣음 | `ast.literal_eval`로 안전하게 읽고 키 이름으로 접근. 깨진 6줄은 `]` 하나를 넣어 읽고 `parser`에 표시. 원문 줄은 `raw_line`에 보존 |
| 6 | 데이터의 `"min_tans"` 오타, `trans`가 없는 레코드, `"CellPhone "`·`"cabinet"`·`"Pensil"`·`"Labtop"` 같은 이름 | 값은 고치지 않음. 없는 값은 `null` |
| 7 | 공개 GCR은 객체마다 중복 집계하고 부분 문자열로 맞춤 | `original_code`에서 그대로 유지, `paper_definition`에서 조건 단위 |
| 8 | 공개 코드는 대부분의 스킬에서 `list(set(...))`로 객체를 훑어 "첫 번째 일치"가 실행마다 달라질 수 있음 | `metadata["objects"]` 순서로 고정 |
| 9 | 공개 `PutObject`는 중복 제거한 id 목록과 제거 전의 거리 목록을 같은 인덱스로 씀 | 행동하는 로봇에서 가장 가까운 용기(코드가 의도한 것) |
| 10 | 공개 코드는 로봇 시작 위치가 seed 없는 난수, 스레드와 sleep으로 실행 | seed 고정, 계획의 time step 순서대로 동기 실행(원본도 큐 하나에서 한 번에 하나씩 실행) |
| 11 | 공개 실행기는 로봇의 스킬·질량 제한을 검사하지 않음 | 똑같이 검사하지 않음. 공식 로봇 목록과 스킬은 `matthor_gt.json`에 보존만 함 |
| 12 | 행동이 하나도 없는 계획: 공개 코드는 `end_thread.py:12`에서 0으로 나누다 죽음 | `Exe = null`, `RU = null`, GCR은 초기 상태로 계산, SR은 0 |
| 13 | 공식 파일은 compound/complex를 구분하지 않음(파일 이름에 `vague`만 있음) | 태스크 유형은 프로젝트의 `mat_compound / mat_complex / mat_vague` 이름을 따름 |
| 14 | 논문은 MAT-THOR를 70개(compound 30, complex 20, vague 20)라고 하지만 공개 `final_test/`의 LaMMA-P 레코드는 그보다 많고 중복·변형이 섞여 있음 | 전부 보존. 평가에는 프로젝트 태스크가 가리키는 레코드만 사용 |

프로젝트 태스크와의 매핑(`ground_truth/task_mapping.json`): 프로젝트 `task.json`의 `source_file`이 가리키는
LaMMA-P 파일에서 같은 명령문을 찾는다. 30개 중 27개는 글자까지 같고(`exact`), 1개는 공백만 다르고
(`normalized`), 2개는 프로젝트 쪽에서 오타를 고친 문장이다(`near`: "a egg"→"an egg", "tomoate"→"tomato").
`near`는 `--strict-mapping`으로 뺄 수 있다. 대응 레코드가 없으면 평가 불가로 남긴다.

프로젝트 조건과 공식 조건이 다른 점: 공식 레코드의 로봇은 2~5대이고 스킬이 제한되어 있지만, 프로젝트 계획은
4대(Gripper/Mobile)로 만들어졌다. 평가는 프로젝트의 4대로 실행한다. `trans`, `max_trans`, `min_trans`는
공식 로봇 구성을 전제로 한 값이므로 RU와 Eff는 이 점을 감안해서 읽어야 한다.

## 7. 한계

- 로봇 간 건네주기는 공식 스킬에 없어서 실행되지 않는다. 건네받은 뒤의 행동은 빈손으로 시도되어 실패할 수 있다.
- 공식 실행기와 마찬가지로 로봇 종류별 능력(고정형 Gripper 등)은 검사하지 않는다.
- `forceAction=True` 때문에 Exe는 "도달 가능성"을 반영하지 않는다. 이것은 공식 방식 그대로다.
- 객체 사전에 없는 표현은 실패로 기록된다(`details.unresolved_object_names`에서 확인).
- 시뮬레이터가 멈추는 행동이 있다. FloorPlan303의 `CloseObject Blinds`는 ai2thor 5.0.0에서 응답하지 않고
  Unity 프로세스가 종료된다. 공식 스크립트는 이런 경우에도 계속 진행하므로(이후 행동은 모두 예외), 여기서도
  그 행동과 이후의 행동을 "시도했으나 실패"로 세고 마지막으로 보고된 상태로 채점한다. 결과의
  `details.simulator_stopped`에 멈춘 행동이 기록되고, 다음 실행은 시뮬레이터를 새로 띄운다.
  run1에서는 `mat_compound_4`의 두 방법이 해당한다. 이 두 건의 지표는 시뮬레이터 문제의 영향을 받은 값이다.
- 이동은 300스텝에서 끊는다(공식 코드는 로봇이 막히면 끝없이 반복한다). run1에서 16번 발생했다.
  스텝당 약 0.5초라 막힌 이동 한 번에 2~3분이 걸린다. 중단된 평가는 `--resume`으로 이어서 돌릴 수 있다.
- 공식 RU 식은 0~1 범위를 보장하지 않는다. 계획의 전환 횟수가 `max_trans + 1`보다 크면 음수가 된다
  (run1: `mat_vague`/`baseline_lamma_p` RU = -1.0). 공식 식 그대로 둔 값이다.

## 8. 테스트 및 검증 결과

실행 환경: WSL Ubuntu, Python 3.13, ai2thor 5.0.0. 두 논문은 AI2-THOR 버전을 밝히지 않았다.

### 8.1 테스트 (33개 모두 통과)

`python -W ignore -m unittest discover -s tests -p 'test_*.py'` → `Ran 33 tests ... OK` (약 78초, 시뮬레이터 포함).

| 요구 항목 | 테스트 | 방식 |
|---|---|---|
| 1 공식 GT 로드 | `test_offline.GroundTruth` | 109개 레코드, 해석 불가 0, 원본 파일 sha256 대조 |
| 2 초기 환경 재현 | `test_sim` | 같은 seed로 두 번 초기화해 상태 해시 비교 |
| 3 모든 goal 충족 / 4 일부 충족 | `test_sim`, `test_offline.Metrics` | 실제 실행 후 최종 상태로 채점 |
| 5 실행 불가 행동 / 7 없는 객체 / 8 빈 계획 | `test_sim` | 실패로 기록, 빈 계획의 Exe는 null |
| 6 병렬과 순차 | `test_sim`, `test_offline.Adapter` | 같은 최종 상태, 전환 횟수만 다름 |
| 9 같은 이름의 객체 여러 개 | `test_sim`, `test_offline.Metrics` | 원본 모드는 중복 집계, 논문 모드는 조건 단위 |
| 10 공식 평가 코드와 비교 | `test_offline.AgainstOfficialCode` | 수정하지 않은 두 저장소의 `end_thread.py`를 그대로 실행해 GCR·TC·RU·SR 비교(합성 500건 이상 + 저장된 실제 실행 20건), 전환 횟수는 공식 `append_trans_ctr`와 비교 |

즉 **같은 최종 상태가 주어졌을 때** 원본 코드 모드의 GCR, TCR, RU, SR은 공식 `end_thread.py`와 같은 값을 낸다.

### 8.2 공식 스크립트 전체 실행과의 비교 (부분적으로만 일치, 원인 일부 미확인)

`tests/official_e2e.py`는 공식 파일을 수정 없이 이어 붙여 `executable_plan.py`를 만들고(SMART-LLM
`execute_plan.py`와 같은 순서) AI2-THOR에서 실행한 뒤 출력된 지표를 이 평가기의 원본 코드 모드와 비교한다.
세 계획으로 실행한 결과:

| 계획 | 공식 스크립트 | 이 평가기 | |
|---|---|---|---|
| `mat_vague_7` / `ours_cda` | SR 1, TC 1, GCR 1.0, Exec 1.0, RU 1.0 | 같음 | 일치 |
| `mat_compound_11` / `ours_cda` | SR 0, TC 0, GCR 0.667, Exec 5/6, RU 1.0 | SR 1, TC 1, GCR 1.0, Exe 6/7, RU 1.0 | RU만 일치 |
| `mat_complex_3` / `baseline_lamma_p` | 지표 미출력 (`ZeroDivisionError`, `total_exec` = 0) | GCR 1.0, Exe 3/3 | 비교 불가 |

확인된 사실:

- 공식 스크립트는 행동을 큐에 넣고 별도 스레드가 실행하며, 계획이 끝나면 **고정된 시간(약 7.5초)** 뒤에 상태를
  읽는다(`end_thread.py:1-10`). `mat_complex_3`에서는 집계 대상 행동 3개가 큐에 들어갔지만 지표를 계산하는
  시점에 하나도 실행되지 않아 0으로 나누는 오류가 났다. `mat_compound_11`에서는 큐에 들어간 7개 중 6개만 집계됐다.
- 공식 스크립트의 로봇 시작 위치는 seed 없는 무작위다. 이 평가기는 seed를 고정한다.

확인하지 못한 것: `mat_compound_11`에서 Mug가 GarbageCan에 들어가지 않은 직접 원인(실행 시점 문제인지, 시작
위치 차이인지). 공식 스크립트를 반복 실행해 결과가 얼마나 흔들리는지도 재지 않았다. 따라서 이 평가기의
수치는 "공식 스크립트를 돌리면 나오는 값"이 아니라 "공식 평가 로직을 순서가 정해진 실행에 적용한 값"이다.

### 8.3 run1 결과 (MatThor 30개 task, 로봇 4대, seed 0)

평균의 분모는 값이 있는 task 수이고 `summary.csv`의 `*_n` 열에 있다. 전체 표는
`experiment/results/final/run1/eval_matthor/{per_task.csv, summary.csv, summary.json}`.

| 방법 | 모드 | SR_SMART_LLM | SR_LAMMA_P = TCR | GCR | RU | Exe |
|---|---|---|---|---|---|---|
| ours_cda | original_code | 0.074 (2/27) | 0.200 (6/30) | 0.367 | 0.846 (n=13) | 0.660 (n=30) |
| ours_cda | paper_definition | 0.111 (3/27) | 0.233 (7/30) | 0.372 | 0.846 (n=13) | 0.554 (n=30) |
| baseline_lamma_p | original_code | 0.036 (1/28) | 0.133 (4/30) | 0.233 | 0.625 (n=8) | 0.451 (n=17) |
| baseline_lamma_p | paper_definition | 0.037 (1/27) | 0.167 (5/30) | 0.239 | 0.625 (n=8) | 0.352 (n=18) |

읽을 때 주의할 점:

- RU는 공식 데이터에 `max_trans`가 있는 12개 task에서만 계산된다. SR_SMART_LLM은 GCR이 1인데 RU를 계산할 수
  없는 task에서 null이다(분모 27~28).
- `baseline_lamma_p` 계획 30개 중 13개는 비어 있다. 빈 계획은 GCR 0, Exe null이다.
- 원본 모드의 GCR은 공식 코드의 특성을 그대로 따른다. 예: 공식 레코드의 이름이 `"GarbageCan "`(끝에 공백)이라
  어떤 객체와도 맞지 않는다(`mat_compound`: 원본 0.5, 논문 1.0). 같은 종류의 객체가 여럿이면 1을 넘는다
  (`mat_compound_3`: 원본 1.5 → TCR 0, 논문 1.0).
- Eff는 공식 구현이 없어 원본 모드에서는 null이다. 논문 정의 모드의 `Eff_reconstructed`(성공한 task의
  Σ공식 스텝 / Σ실제 스텝)는 ours_cda 1.39(n=5), baseline_lamma_p 0.72(n=4)이며 재구성한 값이다.
- 30개 중 21개 실행은 공식 스크립트라면 예외로 중단됐을 행동(없는 객체 등)을 포함한다
  (`details.official_would_crash`).
- 계획은 방법마다 한 번씩만 생성된 것이고 실행도 seed 하나다. 방법 간 차이의 통계적 유의성은 확인하지 않았다.
