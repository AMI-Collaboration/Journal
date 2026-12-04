# baseline 코드 모음 (검토용, 2026-12-04 복사)

검토용 **복사본**이에요. 실제 실행은 원래 위치(`CDA-12/experiment/`, `SMART-LLM/scripts/`, `LaMMA-P/scripts/`)에서 해요.
이 폴더에서는 import 경로가 맞지 않아서 돌아가지 않아요. 여기서 고쳐도 실험에는 반영되지 않아요.

- `1_수정본/` : 12/1에 고친 baseline 코드 (지금 실험에 쓰는 것)
- `2_수정전/` : 고치기 전 코드. 같은 이름끼리 나란히 놓고 비교하면 돼요
  (`experiment/*_old.py` 백업과, SMART-LLM·LaMMA-P의 원본 실행 파일)

## 읽는 순서 추천

1. `1_수정본/experiment/joint_plan_format.py` — 모든 방법이 같이 쓰는 출력 형식, 사진 처리
2. `1_수정본/experiment/run_central.py` — Central (LLM 1번, 모든 정보를 한 번에)
3. `1_수정본/experiment/run_independent.py` — Independent (로봇마다 혼자 계획, 코드로 합치기)
4. `1_수정본/experiment/external_inputs.py` — SMART-LLM·LaMMA-P에 넣는 입력 (로봇, skill 변환, 관측)
5. `1_수정본/SMART-LLM/scripts/run_llm_cda.py` ↔ `2_수정전/SMART-LLM/scripts/run_llm.py`
6. `1_수정본/experiment/run_smart_llm.py` — SMART-LLM 실행 + 공통 형식 변환
7. `1_수정본/LaMMA-P/scripts/pddlrun_cda.py` — 원본 `pddlrun_llmseparate.py`를 그대로 불러 쓰고 입력만 교체
8. `1_수정본/experiment/run_lamma_p.py` — LaMMA-P 실행 + 공통 형식 변환
9. `1_수정본/experiment/convert_to_joint_plan.py` — SMART-LLM·LaMMA-P 결과를 공통 형식으로 (temperature 0)
10. `1_수정본/experiment/check_inputs.py` — 실험 전 입력 점검 (API 없음)

## 파일별 요약

| 파일 | 하는 일 | 수정 전과 다른 점 |
|---|---|---|
| `joint_plan_format.py` (새 파일) | 공통 Joint Plan 형식(`[t=…]` + 태그), 프롬프트용 형식 설명, 사진 인코딩(`detail: low`), 사진 없음 경고 | — |
| `run_central.py` | LLM 1번이 모든 로봇의 방·능력·사진·숨은 물건을 보고 Joint Plan 전체 작성 | 예전: 지시(사진 못 봄) → 로봇별 계획(2~5단계 제한) → 합치기 3단계. 숨은 물건이 글자마다 쪼개지던 버그, 비용을 마지막 호출만 세던 문제, temperature 0 |
| `run_independent.py` | 로봇마다 혼자 계획(JSON step 목록, `[LOCAL]`만) → 코드로 합치기(k번째 step → t=k-1) | 예전: LLM이 합침, "협조 불가"인데 PASS/RECEIVE 태그를 줌, 같은 버그들 |
| `external_inputs.py` (새 파일) | SMART-LLM·LaMMA-P 입력: 로봇(방, 이동 여부, 같은 능력 문장, skill 이름) + 관측(사진, 숨은 물건) | — |
| `SMART-LLM/scripts/run_llm_cda.py` (새 파일) | 원본 3단계(분해 → 할당 → 코드) 그대로, 입력만 교체 | 물체 목록 → 사진 + 숨은 물건, robot8/9/29 → 우리 로봇, temperature 0 → 0.5, AI2-THOR 미사용 |
| `run_smart_llm.py` | 입력 파일 생성 → SMART-LLM 실행 → 공통 형식 변환 | 예전: main room 하나의 물체 목록만, 사진·숨은 물건 없음 |
| `LaMMA-P/scripts/pddlrun_cda.py` (새 파일) | 원본 모듈을 import해서 그대로 실행. 물체 목록이 들어가던 모든 호출에 사진을 붙이고, 로봇 domain을 능력에 맞게 만듦 | 원본은 순번으로 robot1~4.pddl을 골라서 모든 로봇이 모든 행동 가능이었음 |
| `run_lamma_p.py` | 입력 파일 생성 → LaMMA-P 실행 → 공통 형식 변환 | SMART-LLM과 같음 |
| `convert_to_joint_plan.py` | 결과 → 공통 형식. "형식만 바꾸고 행동은 더하거나 빼지 말 것", 변환 비용은 `convert_*`로 따로 | 예전: 분해·할당만 보고 변환, 옛 형식 |
| `check_inputs.py` (새 파일) | 모든 태스크 × 로봇 수에서 5개 방법 입력이 같은지, 사진 파일이 맞는지 점검 | — |

## 확인한 것 (12/1, 12/4)

- 폴더의 SMART-LLM·LaMMA-P는 공식 GitHub(`SMARTlab-Purdue/SMART-LLM`, `tasl-lab/LaMMA-P`)와 같은 코드
  (차이는 OpenAI 라이브러리 호환, gpt-5 처리, 토큰 출력, `robot29` 추가뿐)
- 수정본이 실제로 보내는 프롬프트와 단계 흐름을 원본과 비교: 차이는 물체 목록 → 관측, 로봇 목록, temperature뿐
- 5개 방법의 입력이 172대 로봇 모두에서 같음 (`check_inputs.py`)
- 아직 진짜 API로는 안 돌려봄
