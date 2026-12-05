# CDA-1129 코드 흐름 정리

> 원칙: **LLM이 결정하고, 규칙이 검증한다.** 코드는 형식, 몸(고정형/이동형, capability), 물건 출처, 순환만 검사한다. 계획을 새로 쓰거나 task별 단어 목록으로 판단하지 않는다.
> 모든 drop과 제거는 status(`active` / `dropped` / `removed`)와 이유(`status_reason`)로 남는다. 단계를 지우지 않으므로 리포트에서 모든 결정을 추적할 수 있다.

## 0. 전체 구조

| 단계 | 실행 | LLM 호출 | 출력 |
|---|---|---|---|
| Stage 1 Offer | 로봇별 병렬 (이미지 포함) | N | 각 로봇의 가능성 목록 |
| Stage 2 Local Plan | 로봇별 병렬 | N | 각 로봇의 계획 (LOCAL / RECEIVE / ASK_HELP) |
| Stage 3 Edge Proposal | 로봇별 병렬 | 최대 N (보여 줄 요청이 없으면 호출 안 함) | 답 단계 (PASS / HELP) + 후보 엣지 |
| Stage 4 Graph Alignment | 중앙 1회 | 1 | 링크 확정, drop, ORDER, 스케줄, 리포트 |

- 총 LLM 호출: 최대 **3N + 1**
- 실행: `experiment/run_cda1129.py` → `pipeline.run_pipeline`
- 데이터: `experiment/loader.py` → `TaskConfig` (core.py)
- 이미지: 기본으로 `image/downscale/` 사용

### 공통 데이터

- **Node (단계)**
  - id: `r{로봇번호}_s{순번}`
  - type: `LOCAL` / `RECEIVE` / `ASK_HELP` (Stage 2), `PASS` / `HELP` (Stage 3)
  - 주요 필드: `text`, `room`, `item`, `target`, `condition`, `enables`, `serves`, `after`, `source`, `note`
  - 출처: `origin` = plan / stage3 / center
  - 상태: `status` = active / dropped / removed, `status_reason`
  - 스케줄 결과: `t_start` / `t_end`
- **Edge (엣지)**
  - `SEQ`: 한 로봇 안의 순서·의존. 코드가 만든다.
  - `TRANSFER`: PASS → RECEIVE
  - `HELP`: ASK_HELP ↔ HELP
  - `ORDER`: 다른 로봇의 단계를 기다림. Graph LLM 또는 규칙이 만든다.
- **MAIN_ROOM_MEANING** (모든 stage 공통 문장)
  - task 결과는 main room으로 간다. task의 'me / my / the room'은 main room을 가리킨다.
  - 모든 물건은 **장소**에 놓인다. 사람에게 건네지 않는다.
  - user / person이라는 단어는 쓰지 않는다.
- **CAPABILITY_VERBS** (capability → 쓸 수 있는 동사)
  - PickupLight/Heavy → pick_up, put_down, tidy
  - Pour → pour, fill
  - Slice → slice
  - OpenClose → open, close
  - Toggle → turn_on, turn_off
  - Clean → clean
  - Cook → cook
  - PushFurniture → push
  - PassReceive → pass
  - 이동형 → bring
- **몸 규칙** (core.py)
  - `mover(giver, receiver)`: 물건을 옮길 로봇을 정한다. 주는 쪽이 이동형이면 주는 쪽, 아니면 받는 쪽이 이동형일 때 받는 쪽. **둘 다 고정형이면 None** (같은 방이어도 전달 불가).
  - `can_help(helper)`: HELP는 다른 방에 가는 일이라 이동형만 가능하다.
- **시간 모델**
  - 모든 단계 1분, ASK_HELP 0분, 이동 시간은 세지 않는다.

---

## Stage 1 — Offer (`stage1_offer.py`, `make_offer`)

**목적:** 각 로봇이 자기 방 이미지를 보고 이 task에 대해 할 수 있는 것, 남에게 필요한 것, 보이는 물건을 알린다. 계획이 아니라 가능성의 목록이다.

### 입력 (프롬프트에 코드가 채우는 것)

- task, deadline, main room 문장
- 몸 정보
  - 방, 이동 여부, capability 문장
  - 내 동사 목록 (`robot_verbs`)
  - 팀 전체 동사 목록 (`team_verbs`)
- 이미지 (downscale)
- 숨은 물건 안내 (`instruction`, 예: "Egg (in Fridge)")
- 몸에 따라 다른 문장
  - 숨은 물건 접근: 고정형은 닿지 않음, 이동형은 열어서 꺼낼 수 있음
  - 물건 목록 규칙 (아래 표)

### LLM에게 주는 규칙

- 물건 지식의 출처는 두 가지뿐이다: 이미지에 보이는 것, 숨은 물건 안내. 추측한 물건은 쓰지 않는다.
- 한 항목 = 동사 하나 + 물건 하나 (예: `pick_up apple`).
  - can_do / can_help: **내 동사만** 쓴다.
  - need_from_others: **팀 동사만** 쓰고, 로봇 이름은 쓰지 않는다.
- 물건 목록은 손이 닿는지로 나눈다.
  - 이동형: `has_items`는 비우고, 보이는 물건은 모두 `see_items`에 넣는다.
  - 고정형: 팔이 닿는 물건은 `has_items`, 닿지 않는 물건은 `see_items`에 넣는다.
  - 가구, 표면, 용기도 넣는다. 뒤 단계가 물건을 놓을 장소 이름으로 쓴다.
- room_state: task와 관련된 방 상황 (예: "the room is dark").

### 출력 필드와 길이 제한 (코드가 자름)

| 필드 | 최대 |
|---|---|
| can_do | 10 |
| can_help | 2 |
| need_from_others | 5 |
| has_items / see_items | 각 15 |
| room_state | 3 |

### 코드 후처리 (순서대로)

1. 각 목록을 위 길이로 자른다. 물건 이름의 괄호 부분은 뗀다 ("Egg (in Fridge)" → "Egg").
2. **이동형이면** has_items의 물건을 see_items로 옮기고(중복 제외) has_items를 비운다. 몸의 규칙이라 코드가 강제한다.
3. **숨은 물건**(instruction에서 파싱)은 has_items에서 빼고 see_items에 넣는다. 몸과 상관없이 적용된다.
4. 이벤트 로그에 broadcast를 기록한다 (항목 수).

---

## Stage 2 — Local Plan (`stage2_local_plan.py`, `make_local_plan`)

**목적:** 각 로봇이 자기 offer와 **다른 로봇들의 offer**를 보고 자기 몫의 계획을 쓴다. 병렬로 쓰므로 서로의 계획은 모른다. 겹치는 일은 여기서 지우지 않고 Stage 4에서 정리한다.

### 입력

- task, deadline, main room 문장
- 내 offer (public 필드)
- 다른 로봇들의 offer: `share_offers=False`(ablation)이면 방과 이동 여부만 준다.
- 내 Stage 1 need 목록 (`own_needs`)
- 참고 힌트 `_make_guidance`: **기본 꺼짐** (`DEFAULT_GUIDANCE = False`). 켜면 같은 동작을 여러 로봇이 can_do에 적었는지, need에 맞는 파트너 후보가 누구인지를 단어 기준으로 보여 준다.

### LLM에게 주는 규칙

**A. 꼭 지킬 것 (hard constraints)**

- 고정형은 자기 자리에서만 일한다. 이동형은 task의 어느 방에서든 일할 수 있다 (`room` 필드).
- CANNOT에 있는 능력은 쓰지 않는다.
- 물건은 손에 넣은 뒤에만 쓴다. 손에 넣는 방법은 다음 중 하나다.
  - 고정형: 자기 has_items
  - 이동형: see_items (다른 방이면 그 방 로봇의 목록)
  - 앞 단계가 만든 것
  - 앞의 RECEIVE / ASK_HELP로 받은 것
- **Stage 1 need 중 task에 아직 필요한 것은 사라지면 안 된다.** 내 LOCAL 단계나 요청으로 계획에 반드시 남긴다.
- **단계 문장 형식:** `"<verb> the <object> [with / into the <tool or container>] [on / in the <place>]"`
  - 물건 이름은 offer에 있는 이름 그대로 쓴다.
  - 필요한 도구나 용기를 쓴다 (예: 따르려면 컵).
  - 장소는 그 방 offer에 있는 가구, 표면, 용기다. 방 이름만 쓰면 장소가 아니다.
  - 정리 단계는 어떤 물건을 어디에 놓는지 쓴다.
- 단계 유형별 형식
  - `LOCAL`: 내가 직접 하는 일.
  - `RECEIVE`: `item` + `target`(주는 로봇)이 필수다.
  - `ASK_HELP`: 로봇 이름 없이 `condition`(필요한 능력)을 쓴다.
  - `enables`: 이 요청을 기다리는 **내 뒤쪽 LOCAL**의 인덱스.
  - `serves`: 내 goals의 번호.

**B. 자유롭게 판단할 것**

- 일을 나누는 방법, 협업 방식 (여러 로봇을 거치는 전달, 미리 준비해 두기 등).
- **DIVIDE THE TASK**
  - task의 구절 하나하나가 한 부분이다.
  - 다른 로봇이 더 적합한 부분은 그 로봇에게 맡긴다 (물건을 가짐, 그 방에 있음, can_do에 있음).
  - 아직 아무도 맡지 않은 부분을 고른다.
- **WHERE TO WORK**
  - 자기 방의 task 일부터 한다.
  - 자기 방에 할 일이 없는 이동형은 협업이 주 업무다. 아직 아무 offer도 맡지 않은 부분을 우선한다.

### 코드 후처리 `tidy` (형식이 깨졌거나 몸으로 불가능한 것만 처리)

| 조건 | 처리 |
|---|---|
| steps가 list가 아님 / 단계가 dict가 아님 | 무시하고 메모 |
| type이 LOCAL / RECEIVE / ASK_HELP가 아님 (PASS, HELP 포함) | **제거** |
| RECEIVE에 item이 없거나, target이 다른 로봇 id가 아님 | **제거** |
| text가 비었음 (RECEIVE는 "receive {item} from {target}"으로 채움) | **제거** |
| LOCAL이 몸과 명백히 모순 (`_hard_conflict`) | **제거** |
| LOCAL의 room이 task에 없는 방 | room만 지우고 자기 방으로 처리 |
| **고정형** LOCAL의 room이 다른 방 | **제거** |
| serves가 없거나 범위 밖 | serves = None, 단계는 유지 ("unlinked goal") |
| ASK_HELP에 target이 있음 | target 지움 |
| enables가 "살아남은 뒤쪽 LOCAL"이 아님 | enables만 지우고 요청은 유지 |
| RECEIVE에 enables가 없음 | 유지, 메모 ("unlinked RECEIVE") |
| goal에 연결된 단계가 없음 | 메모만 남김 (goal은 지우지 않음) |

enables가 없는 요청은 Stage 4에서 그 로봇의 **다음 관련 LOCAL**(물건 단어가 겹치는 단계)이 기다린다.

**`_hard_conflict` 판정** (명백한 경우만, 모르는 동사는 충돌로 보지 않는다)

- 고정형이 `move` 동사를 씀 (다른 곳으로 옮기기).
- 동사에 필요한 capability가 CANNOT에 있음.
  - pick / put / tidy / move: PickupLight와 PickupHeavy가 **둘 다** CANNOT일 때 충돌.
  - turn on / off: ToggleObject.
  - 그 밖의 동사: `_REQUIRED` 표의 capability.
- 이동형이 물건 없이 "move to the kitchen"처럼 이동만 하면 충돌이 아니다.

**id 부여**

- 남은 단계에 `r{n}_s{k}`를 순서대로 붙인다.
- enables는 원래 인덱스에서 새 id로 바꾼다.

---

## Stage 3 — Edge Proposal (`stage3_edge_proposal.py`, `edge_proposal`)

**목적:** 모든 계획을 공유한다. 각 로봇은 **다른 로봇의 요청**에 답한다.
- RECEIVE에는 PASS(물건을 건넴), ASK_HELP에는 HELP(그 방에 가서 일함)로 답한다.
- 답 하나 = 내 계획에 단계 하나 추가 + **후보 엣지** 하나.
- 여러 로봇이 같은 요청에 답할 수 있다. 누구를 고를지는 Stage 4가 정한다.

### 1) 누구에게 묻나 — `feasible_providers` (LLM 호출 전)

- **RECEIVE**
  - 후보: `mover(b, 요청자)`가 None이 아닌 로봇.
  - 그중 그 물건을 가진 로봇(`_object_available`)이 있으면 **그 로봇들만**, 없으면 후보 전부.
  - 물건을 가졌다는 판단 (`_object_available`)
    - 이동형 제공자: 그 로봇의 has_items + see_items
    - 고정형 제공자: has_items
    - 또는 그 로봇 LOCAL 단계의 text / item에 물건 단어가 있음
- **ASK_HELP**: `can_help`(이동형)이면서, 요청 문장의 첫 동사가 그 로봇의 동사 목록에 있는 로봇. 동사 사전에 없는 동사면 통과.
- 보여 줄 요청이 하나도 없는 로봇은 **LLM을 부르지 않는다**.

### 2) LLM에게 주는 것과 규칙

- 입력
  - task, main room 문장
  - 로봇 정보 (방, 이동 여부, offer)
  - 내 단계들, 다른 로봇들의 단계들
  - 나에게 보이는 요청 목록
- 출처 규칙
  - 이동형: 어느 방의 물건이든 가져올 수 있다.
  - 고정형: 자기 has_items나 자기 단계가 만든 것만 쓸 수 있다.
- 답하는 조건 (**네 가지 모두 참**일 때)
  1. 내 몸으로 할 수 있다 (고정형은 HELP 불가, 고정형끼리 전달 불가).
  2. 물건이 실제로 있고 내가 얻을 수 있다. `item`과 `source`(물건이 있는 로봇 id 또는 만드는 단계 id)를 쓴다.
  3. task에 정말 필요하다.
  4. 이미 다른 단계가 하고 있지 않다.
- **적극 참여 문장:** 이동형인데 자기 방에 할 일이 거의 없으면 1–4를 통과하는 요청에 모두 답한다. 다른 로봇도 답할 것 같아도 답한다.
- HELP / PASS 문장에는 물건과 정확한 장소를 쓴다.
- 출력 형식: `answers: [{request, step: {type, text, item}, source, after, reason}]`

### 3) 답 검사 (로봇 순서대로 병합, 결정적)

| 조건 | 처리 |
|---|---|
| request가 요청 id가 아님 | 거절 |
| 자기 요청에 답함 | 거절 |
| 같은 요청에 두 번 답함 | 거절 |
| `check_source` 에러 (아래 표) | 거절 |
| 유형이 바뀜 (ASK_HELP에 PASS, RECEIVE에 HELP) | **변환**, note "type X read as Y" |
| PASS / HELP가 아닌 다른 유형 | 거절 |

**`check_source`** (물건을 얻을 수 있는지)

| 경우 | 결과 |
|---|---|
| item 없음 | 통과 |
| source 없음 + 단어 검사로 찾음 (이동형은 팀 전체, 고정형은 자기만) | 통과 |
| source 없음 + 못 찾음 | **통과하되 note** "source unverified". Graph LLM이 판단 |
| source = 로봇 id, 고정형이 남의 물건을 가져옴 | 거절 |
| source = 로봇 id, 그 로봇 목록에 물건이 없음 | 거절 |
| source = 단계 id, 그 단계가 plan의 LOCAL / RECEIVE | 통과 (단 고정형은 자기 단계만) |
| 그 밖의 source | 거절 |

### 4) 답 단계 추가 — `add_provider_step`

- 새 Node를 만든다.
  - origin = stage3
  - target = 요청 로봇
  - room: HELP면 요청 로봇의 방, PASS면 내 방
- PASS의 item이 없으면 요청의 item을 쓴다. text가 없으면 기본 문장을 쓴다.
- **after** (이 답 전에 끝나야 하는 내 단계)
  1. LLM이 준 after가 내 plan LOCAL / RECEIVE면 그것.
  2. 아니면 source가 내 단계일 때 그 단계.
  3. 둘 다 아니면 물건 단어가 겹치는 내 **마지막** LOCAL / RECEIVE.
  4. 그것도 없으면 None (이미 가지고 있음).
- **kappa**
  - `mutual`: RECEIVE의 target이 바로 이 로봇.
  - `provider-only`: 스스로 나섬. ASK_HELP는 항상 provider-only.
- 후보 엣지 종류: PASS면 TRANSFER, HELP면 HELP.

### 5) 아무도 답하지 않은 요청 — `draft_for_unanswered`

- 다음이면 초안을 **만들지 않는다**.
  - 그 요청에 대한 답이 source 문제로 거절된 적이 있음.
  - `_request_objects_known`이 거짓: 요청의 물건 단어를 어떤 로봇의 목록에서도, 물건을 **다루는**(운반 동사가 아닌) LOCAL 단계에서도 찾을 수 없음 (로그 `no_draft`).
    - 운반 동사 `_CARRY_VERBS`: bring, move, carry, deliver, give, take, pick_up, put_down, put, place, hand, pass, fetch, receive
- 그 밖에는 `feasible_providers`의 로봇마다 코드가 답 단계를 만든다.
  - origin = center
  - note "code draft: no robot answered this request"
  - 고정형인데 물건이 없으면 건너뛴다. 이동형인데 물건이 없으면 "source unverified" 메모를 붙인다.
- 초안도 후보일 뿐이고, Graph LLM이 고른다.

### Ablation: `use_edge_proposal=False` (`center_candidates`)

로봇은 답하지 않는다. 모든 (요청, feasible 로봇) 쌍에 코드가 초안을 만들고, Graph LLM이 중앙에서 고른다.

---

## Stage 4 — Graph Alignment (`stage4_alignment.py`, `graph_alignment`)

**목적:** 모든 단계와 후보 엣지로 그래프를 만들고 다음을 정한다.
- 어떤 후보를 링크로 확정할지
- 무엇이 중복인지
- 순서(ORDER)
- **새 LOCAL은 만들지 않는다.** 있는 단계 중에서 고르고, drop하고, 순서만 정한다.

실행 순서:
`analyse` → `graph_text` → Graph LLM 1회 → `apply_llm` → `apply_default` → `cleanup` → `schedule` → 리포트

### 4.1 그래프와 시간 모델

**SEQ (한 로봇 안, `seq_edges`)**
- LOCAL끼리는 쓴 순서대로 이어진다.
- ASK_HELP는 바로 앞 LOCAL 뒤에 온다 ("지금 도와 달라").
- 요청 → `need_of(요청)`
  - enables가 살아 있으면 그 단계.
  - 아니면 그 로봇의 다음 LOCAL 중 물건 단어가 겹치는 첫 단계. 관계없는 단계는 기다리지 않는다.
- 답(PASS / HELP)의 after → 답.

**링크 확장 (`expand`)**
- TRANSFER: PASS → RECEIVE.
- HELP 링크: ASK_HELP → HELP → need_of(ASK_HELP).

**`times` (list scheduling)**
- 1분 단위로 진행한다. 비어 있는 로봇은 준비된 단계 중 하나를 시작한다.
- 우선순위: **다른 로봇에게 줄 답 먼저**, 그다음 자기가 쓴 순서.
- 0분 단계(ASK_HELP)는 즉시 끝난다.
- 순환이 있으면 None을 돌려준다. 링크를 하나 추가해 볼 때마다 이걸로 순환을 검사한다.

**`body_ok` (링크의 몸 검사)**
- PASS인데 `mover`가 None (둘 다 고정형) → 불가.
- HELP인데 제공자가 고정형 → 불가.

### 4.2 분석과 Graph LLM 입력 (`analyse`, `graph_text`)

요청마다 후보별로 다음을 계산한다.
- body_ok, 순환 여부
- 그 후보를 고르면 제공 로봇이 끝나는 시간 / 전체 계획이 끝나는 시간
- kappa
- **same room 또는 travels from X** (시간 모델에 이동이 없어서 글로 표시)
- 옮기는 물건과 출처, note (변환 / source unverified / code draft)
- 이 답이 다른 요청의 후보이기도 한지 (`also_candidate_for`)

요청마다 추가로:
- `if_unserved`: 이 요청이 링크를 못 받으면 함께 사라질 단계들 (enables 체인).
- `affected`: 영향을 받는 뒤 단계들.
- `serves_goal`: 이 요청이 연결된 goal.

그래프 요약 (Graph summary):
- 모든 후보를 썼을 때 로봇별 종료 시간, 최장 체인, deadline 초과 여부
- 한 답을 여러 요청이 원하는 경우, 같은 물건의 PASS / RECEIVE가 여러 개인 경우
- **POSSIBLY THE SAME WORK**: 서로 다른 로봇들의 단계에 같은 동사+물건이 나오는 경우 (`shared_objects`)

### 4.3 Graph LLM 출력 (출력 순서 = 생각 순서)

| 필드 | 내용 |
|---|---|
| `think` | 2–4문장: 무엇이 두 번 나오는지, 무엇이 중요한지, 누가 놀고 있는지 |
| `states` | `[{part, state, by, also_by}]`. task 구절마다 완료 상태와 그 상태를 만드는 **체인 하나**(`by`). 같은 상태를 또 만드는 단계는 `also_by` |
| `same_work` | `[{steps, keep, what}]`. 같은 일 묶음과 남길 단계 |
| `choices` | `[{request, edge: "src->dst" 또는 null, reason}]` |
| `drops` | `[{step, reason: duplicate / unneeded / constraint, duplicate_of, why}]` |
| `orders` | `[{before, after, reason}]` |

프롬프트의 판단 기준:
- **states는 머릿속 시뮬레이션이다.** 코드로 실행하지 않는다. 시간 순서대로 따라가며 누가 무엇을 들고 있고 무엇이 어디에 놓이는지 추적한다.
- 같은 상태를 둘 다 만들 수 있으면 그 방에 있는 로봇을 남긴다. 한 로봇에 일이 몰리면 같은 방의 노는 로봇에게 나눈다.
- 한 답은 한 요청에만 쓴다. 한 물건은 한 번만 줄 수 있다.
- 시간에 이동이 빠져 있으므로 **same room** 후보를 우선한다.

### 4.4 규칙 검증 `apply_llm` (적용 순서가 중요)

**① states**
- `by`, `also_by`에서 존재하지 않는 id는 버린다.
- `by`의 활성 단계는 **보호(protected)**된다. 뒤의 also_by / same_work / drops가 이 단계를 drop하려 하면 거절한다 ("states win over drops").

**② also_by**
- 각 단계를 그 state 체인의 마지막 활성 단계(`keep`)의 중복으로 drop한다.
- 건너뛰는 경우
  - keep이 없음
  - 이미 비활성
  - by 안에 있음
  - 보호됨
  - keep과 요청-답 관계 (후보 쌍)
- drop 뒤에 `_auto_order` 실행.

**③ same_work**
- keep이 null / none이면 무시한다 (ignored, 오류 아님).
- keep이 묶음 안의 활성 단계가 아니면 거절한다.
- 나머지 단계 중 origin이 plan인 것을 keep의 중복으로 drop한다.
  - 답 단계는 choices가 정하므로 건너뛴다.
  - 보호된 단계, 요청-답 쌍도 건너뛴다.
- drop 뒤에 `_auto_order` 실행.

**④ drops**
- 이미 dropped인 단계: 조용히 무시 (ignored).
- 비활성 단계: 거절.
- 보호된 단계: 거절.
- 유형별 처리
  - `duplicate`: duplicate_of가 다른 활성 단계여야 한다. 요청과 그 답의 쌍이면 거절 ("choose the answer instead"). drop 뒤에 `_auto_order` 실행.
  - `unneeded`: **요청만** 가능하다. why가 필수다.
  - `constraint`
    - 요청이면 drop하지 않고 **choice null로 바꾼다** (corrections에 기록).
    - LOCAL 등이면 why가 필수다.
  - 그 밖의 reason: 거절.

**⑤ choices**
- **엣지가 요청 id보다 우선한다.**
  - `src->dst`가 후보면 그 후보를 쓴다.
  - 아니면 `(src, request)`가 후보인지 본다.
  - dst가 없으면 src의 후보가 하나뿐일 때 그것을 쓴다.
  - 요청 id가 다르면 엣지의 dst로 고치고 corrections에 기록한다.
- 그 요청이 이미 dropped: 무시 (ignored).
- 활성 요청이 아님 / 이미 결정됨: 거절.
- null: LLM의 결정으로 존중한다. unresolved에 기록하고, 이 요청은 fallback 대상에서 빠진다.
- `try_link` 검사 (실패하면 거절하고 `choice_rejected`에 기록 → 나중에 fallback 대상)
  - 그 요청에 이미 링크가 있음
  - 이 답이 이미 다른 요청에 쓰임
  - body_ok 실패
  - 순환

**⑥ `_mixed_chains`**
- 상황: state의 `by` 안에 자기 요청 A(링크됨)와, **다른 요청 B에 링크된 답**이 섞여 있다. 같은 상태를 두 번 배달하는 것이다.
- 처리
  - B를 A의 중복으로 drop하고 B의 링크를 지운다.
  - 체인을 A의 올바른 답으로 고쳐 읽고, 보호 대상을 옮긴다.
  - corrections에 기록한다.

**⑦ orders**
- 두 단계가 모두 활성이어야 한다.
- **다른 로봇**의 단계여야 한다. 같은 로봇이면 거절 ("its own step order already sets this").
- 순환이 생기면 거절.

**`_auto_order`** (요청이 중복으로 drop될 때)
- 중복 원본(dup)이 다른 로봇의 RECEIVE이고 drop된 것도 RECEIVE인 경우
  - 물건은 그 로봇에게 간다.
  - 따라서 이 로봇의 뒤 LOCAL 중 그 물건을 쓰는 단계를 **제거**한다 (보호된 단계는 제외).
- 그 밖의 경우
  - drop된 요청을 기다리던 단계(need_of)가 대신 dup을 기다리도록 ORDER를 추가한다.
  - 같은 로봇이고 이미 순서상 뒤에 있으면 추가하지 않는다.
  - 순환이 생기면 추가하지 않는다.

### 4.4' 결정 안 된 요청 `apply_default`

- **Graph LLM을 쓴 경우**
  - 대상: LLM이 빠뜨린 요청, 또는 LLM의 선택이 거절된 요청.
  - `_fallback`: 후보를 정렬해 `try_link`를 통과하는 첫 후보로 연결한다 (decided_by = `rule_fallback`).
    - 정렬 순서: mutual 먼저 → 4.2의 plan_ends가 이른 순 → 단계 id 순
  - 통과하는 후보가 없거나 후보가 아예 없으면 unresolved로 둔다.
- **Ablation `use_graph_llm=False`**: 단계 id 순으로 규칙을 통과하는 첫 답을 연결한다. drop / order는 없다.

### 4.5 정리 `cleanup` (바뀌는 것이 없을 때까지 반복)

1. 끝점이 비활성인 링크를 지운다. 요청이 살아 있으면 unresolved로 둔다 ("its provider step was removed").
2. 답 단계(PASS / HELP)를 검사한다.
   - `source`가 removed면 그 답도 **제거**한다.
   - `after`가 removed면 대기만 풀고(after = None) 단계는 유지한다.
   - 어떤 링크에도 쓰이지 않았으면 **제거**한다.
     - stage3 답: "answer added in Stage 3, not chosen"
     - center 초안: "central draft answer, not chosen"
3. 링크를 못 받은 요청은 **제거**하고 `_cascade`를 실행한다.
   - enables 단계를 제거한다.
   - RECEIVE면 같은 로봇의 뒤 LOCAL 중 그 물건을 쓰는 단계도 제거한다.
   - 요청보다 앞에 있는 일은 남긴다.
4. `_find_orphans` (**보고만**, 제거하지 않음)
   - 대상: 제거된 답의 after / source였는데 지금은 어떤 활성 답도 쓰지 않는 LOCAL.
   - state 체인 안의 단계는 제외한다.

### 4.6 스케줄 `schedule`

- 끝점이 비활성인 ORDER를 지운다.
- `times()`로 각 단계의 t_start / t_end를 정한다.
- 순환이 남아 있으면(원래 없어야 함) violations에 기록하고 링크와 order 없이 시간을 계산한다.
- makespan = 활성 단계 중 가장 늦은 t_end.

### 4.7 리포트 (render.py와 report 필드)

| 항목 | 내용 |
|---|---|
| task coverage (`state_coverage`) | Graph LLM의 state마다 최종 그래프에서 확인한다. covered(체인이 모두 살아 있음) / broken(일부 빠짐) / unplanned(체인이 없음). states가 없으면 예전 `task_parts` 방식으로 계산 |
| goal coverage | 각 로봇이 Stage 2에서 적은 goal을 활성 단계가 하는지 |
| need_from_others coverage | Stage 1 need마다: 계획된 적이 있는지, 최종에 남았는지 |
| unresolved requests | 링크를 못 받은 요청과 이유 |
| dropped / removed | 단계, 로봇, 이유 |
| rejected / ignored / corrected | 규칙이 거절, 무시, 수정한 Graph LLM 출력 |
| duplicate_without_order | 중복으로 drop된 요청을 기다리던 단계가 원본을 기다리지 않는 경우 |
| same_work_still_active | same_work 묶음 중 아직 둘 이상 살아 있는 경우 |
| orphaned_steps | 결과가 더 이상 쓰이지 않는 단계 (보고만) |
| collaboration_stats / metrics | 단계 수, 후보 수, 링크(graph_llm / rule_fallback), drop 수, 제거 수, coverage, makespan, deadline_ok, LLM 호출 수 |

**계획 문장 렌더 규칙** (`render`)

- 시각별로 묶어 한 줄씩 쓴다.
- HELP
  - 운반 동사면 항상 "Go to the <요청자 방> and …"를 붙인다.
  - 운반 동사가 아니면 문장에 방 이름이 없을 때만 "Go to"를 붙인다.
  - 끝에 "for Rk"를 붙인다.
- RECEIVE: "from R1"을 **실제로 준 로봇**으로 바꿔 쓴다.
- 다른 방의 LOCAL: 그 방에 처음 들어갈 때만 "Go to the … and"를 붙인다.

---

## Ablation 정리 (`pipeline.py`)

| 설정 | 바뀌는 것 |
|---|---|
| `share_offers=False` | Stage 2가 다른 로봇의 offer를 보지 않는다 (방과 이동 여부만 본다) |
| `use_edge_proposal=False` | Stage 3 LLM 없이 코드가 모든 가능한 답을 초안으로 만든다 (`center_candidates`) |
| `use_graph_llm=False` | Stage 4가 규칙만 쓴다: 첫 유효 답을 연결, drop / order 없음 |

## 현재 한계

- 아무도 계획하지 않은 task 부분은 채워지지 않는다. Stage 4는 일을 만들지 않으므로 리포트에만 나온다.
- 병렬 Stage 2 때문에 쉬운 일(음료 등)에 중복이 몰린다. 정리는 Stage 4의 states / also_by에 의존한다.
- 시간 모델에 이동 시간이 없다. 이동은 Graph LLM 입력에 글로만 표시된다.
- 완료 상태의 의미(같은 상태인지)는 LLM 판단이다. 코드는 id와 연결 관계만 확인한다.
- 단계 문장과 필드가 다를 수 있다 (문장은 "in the bedroom"인데 `room` 필드가 비어 있는 경우).
