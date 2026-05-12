# LeRobot dataset naming convention

이 문서는 같은 task를 base/fix/detecting/merged 형태로 반복 수집할 때 repo_id 충돌과 task label 혼선을 줄이기 위한 규칙이다.

근거 확인 범위:

- `embedded/training/lerobot_gpu/scripts/30_train.sh`: `DATASET_REPO_ID`가 `lerobot-train --dataset.repo_id=...`로 전달된다.
- `embedded/scripts/lerobot/20_record_pen.sh`: record 시 `--dataset.repo_id`, `--dataset.single_task`를 전달하고, `CAMERA_MODE=front_wrist_left`이면 `wrist_right`를 dataset camera에서 제외한다.
- `embedded/scripts/lerobot/23_record_task_session.sh`: record session에서 repo_id와 task label을 별도 입력한다.
- `embedded/scripts/lerobot/relabel_tasks.py`: 기존 dataset task label mismatch를 수동 보정하려는 스크립트가 있다.
- LeRobot source: `lerobot/datasets/lerobot_dataset.py`는 `meta/tasks.parquet`를 task prompt로 저장하고 sample read 시 `item["task"]`를 추가한다. `lerobot/utils/control_utils.py`와 `lerobot/policies/utils.py`는 inference observation에도 `task` 문자열을 넣는다.
- 현재 ACT policy source(`lerobot/policies/act`)에서는 `task`/`LANGUAGE` 사용 흔적을 찾지 못했다. 따라서 현재 ACT 학습에서는 task label이 metadata로 보존되지만, task-conditioned policy로 바꾸면 의미가 생길 수 있다.

## 1. 명명 규칙 정의

Canonical repo_id 형식:

```text
ssafy-d101/{task}__{variant}__{cam}__{version}
```

예:

```text
ssafy-d101/pick_buds_left__base__3cam__o1
ssafy-d101/pick_buds_left__fix__2cam__o2
ssafy-d101/pick_card_left__rotation__2cam__o1
ssafy-d101/pick_buds_left__merged-base-fix__2cam__o1
```

규칙:

- 영문 소문자, 숫자, `_`, `-`만 사용한다.
- 단어 내부는 `snake_case`를 사용한다.
- dimension 구분자는 반드시 double underscore `__`를 사용한다.
- 어순은 항상 `task -> variant -> cam -> version`이다.
- `task`에는 dataset의 목표 행동을 넣고, 실패 원인이나 수집 조건은 넣지 않는다.
- `variant` 내부에 여러 source variant를 표시할 때만 hyphen `-`를 쓴다. 예: `merged-base-fix`.
- `version`은 기존 관례를 따라 `o1`, `o2`, `o3`를 쓴다. `o10` 이후는 lexicographic sort가 깨질 수 있으므로 자연 정렬 기준으로 본다.

## 2. Dimension 정리

| Dimension | 값 | 의미 |
|---|---|---|
| `task` | `pick_buds_left`, `pick_card_left`, `pick_key_left` | action verb + object + side. 같은 목표 행동이면 base/fix/detecting 여부와 무관하게 같은 task를 쓴다. |
| `task` for merged | `pick_buds_card_key_left` | 여러 object가 섞인 merged dataset. object는 알파벳/운영 관례상 buds, card, key 순으로 적는다. |
| `variant` | `base` | center/default pose에서 정상 pick을 학습시키는 기본 dataset. |
| `variant` | `fix` | base policy failure case를 보강하는 dataset. 낮은 object, max reach, left/right edge, vertical/inverted 등 rotation 외 실패 보강. |
| `variant` | `rotation` | object yaw/orientation 변화가 핵심인 dataset. 예: 45/90/135 deg. 기존 `lotation` 오타는 `rotation`으로 정정한다. |
| `variant` | `detecting` | 시작 end-effector 위치가 object의 above/below/left/right로 치우친 상태에서 re-approach를 학습하는 dataset. sideways drift 후 recover 목적. |
| `variant` | `sustained` | 잡은 뒤 hold/transport/placement 전 안정 유지처럼 pick 이후 상태 지속성이 핵심인 dataset. 현재 cache에는 해당 예가 없다. |
| `variant` | `merged-{sources}` | 둘 이상의 variant/source를 합친 dataset. 예: `merged-base-fix`, `merged-base-fix-detecting`. |
| `cam` | `3cam` | `front + wrist_left + wrist_right`. |
| `cam` | `2cam` | `front + wrist_left`. `CAMERA_MODE=front_wrist_left` 또는 `POLICY_INPUT_FEATURES`로 `wrist_right`를 제외한 구성. |
| `version` | `o1`, `o2`, `o3`, ... | 같은 `task+variant+cam` 조합의 ordinal iteration. merge dataset도 독립 version을 가진다. |

## 3. Variant 정의 표

| Variant | 정의 | 포함 예 | 제외 예 |
|---|---|---|---|
| `base` | 성공 기준 pose에서 task를 일반적으로 수행하는 기본 수집본 | center default pose, fixed orientation | 실패 case만 골라 모은 보강본 |
| `fix` | base model이 실패한 조건을 수집한 보강본 | slightly lower object, max reach, left/right edge, vertical/inverted | yaw angle 자체가 핵심이면 `rotation` |
| `rotation` | object 회전 각도 대응을 목표로 한 수집본 | 45/90/135 deg, orientation sweep | 단순 edge/max reach 실패 보강 |
| `detecting` | object 주변에서 빗나간 시작 위치를 recover하는 수집본 | above/below/left/right start, re-approach | center default pick |
| `merged` | 여러 source dataset을 합친 결과물 | base+fix, base+fix+detecting | 새로 직접 record한 단일 조건 dataset |
| `sustained` | pick 이후 일정 시간 안정 유지 또는 후속 동작 안정화를 위한 수집본 | hold, carry stabilization, delayed release | 접근/검출 회복 자체는 `detecting` |

## 4. 현재 나열된 데이터셋 변환표

요청에는 "현재 11개"라고 되어 있으나, 나열된 repo_id를 `buds_left_fix_o1/o2/o3`까지 개별로 세면 13개다. 누락 방지를 위해 나열된 이름 전체를 변환한다.

| 현재 이름 | 새 이름 | 근거 |
|---|---|---|
| `ssafy-d101/desk_clear_buds_left_o1` | `ssafy-d101/pick_buds_left__base__3cam__o1` | cache metadata: 91 episodes, task=`desk_clear_buds_left`, cameras=`front,wrist_left,wrist_right`. 기본 buds pick dataset이므로 `base__3cam__o1`. |
| `ssafy-d101/buds_left_o1` | `ssafy-d101/pick_buds_left__base__2cam__o1` | cache metadata: 91 episodes, task=`desk_clear_buds_left`, cameras=`front,wrist_left`. 3cam 원본과 같은 task지만 camera config가 다르므로 `2cam`으로 분리. |
| `ssafy-d101/buds_left_fix_o1` | `ssafy-d101/pick_buds_left__fix__2cam__o1` | cache metadata: 20 episodes, task=`fix_key_left`, cameras=`front,wrist_left`. task label은 mismatch지만 folder 의도는 buds fix. |
| `ssafy-d101/buds_left_fix_o2` | `ssafy-d101/pick_buds_left__fix__2cam__o2` | cache metadata: 12 episodes, task=`buds_left_fix`, cameras=`front,wrist_left`. 같은 fix stream의 두 번째 ordinal. |
| `ssafy-d101/buds_left_fix_o3` | `ssafy-d101/pick_buds_left__fix__2cam__o3` | cache metadata: 20 episodes, task=`buds_left_fix`, cameras=`front,wrist_left`. 같은 fix stream의 세 번째 ordinal. |
| `ssafy-d101/buds_left_detecting_o1` | `ssafy-d101/pick_buds_left__detecting__2cam__o1` | cache metadata: 20 episodes, task=`buds_left_detecting_o1`, cameras=`front,wrist_left`. recover/re-approach 목적. |
| `ssafy-d101/buds_left_o1_plus_fix` | `ssafy-d101/pick_buds_left__merged-base-fix__2cam__o1` | cache metadata: 111 episodes, total_tasks=2, tasks=`desk_clear_buds_left`, `fix_key_left`, cameras=`front,wrist_left`. base+fix merged. |
| `ssafy-d101/card_left_o1` | `ssafy-d101/pick_card_left__base__2cam__o1` | cache metadata: 100 episodes, task=`clear_key_left`, cameras=`front,wrist_left`. folder는 card base이고 task label mismatch. |
| `ssafy-d101/card_left_fix_o1` | `ssafy-d101/pick_card_left__fix__2cam__o1` | cache metadata: 20 episodes, task=`card_left_fix`, cameras=`front,wrist_left`. card fix variant. |
| `ssafy-d101/card_left_detecting_o1` | `ssafy-d101/pick_card_left__detecting__2cam__o1` | cache metadata: 20 episodes, task=`card_left_detecting_o1`, cameras=`front,wrist_left`. card detecting variant. |
| `ssafy-d101/card_left_lotation_o1` | `ssafy-d101/pick_card_left__rotation__2cam__o1` | local cache에 `meta/info.json`이 없어 metadata 확인 불가. 요청 문맥상 `lotation`은 rotation 오타로 판단. camera는 주변 card dataset 관례상 `2cam`으로 assumed. |
| `ssafy-d101/key_left_o1` | `ssafy-d101/pick_key_left__base__2cam__o1` | cache metadata: 50 episodes, task=`pick_key_left`, cameras=`front,wrist_left`. key base dataset. |
| `ssafy-d101/desk_clear_left_a1` | `ssafy-d101/pick_buds_card_key_left__merged-base-fix__2cam__o1` | cache metadata: 261 episodes, total_tasks=4, tasks=`clear_key_left`, `pick_key_left`, `desk_clear_buds_left`, `fix_key_left`, cameras=`front,wrist_left`. multi-object merged dataset. |

## 5. Task label vs repo_id 관계 권장

권장 원칙:

- `repo_id`는 dataset 식별자다. `task`, `variant`, `cam`, `version`을 모두 encode한다.
- `task label`은 policy에 들어갈 수 있는 instruction/conditioning 문자열이다. variant와 camera를 넣지 않는다.
- 같은 목표 행동이면 `base`, `fix`, `rotation`, `detecting`, `sustained` 모두 같은 task label을 쓴다.
- merged dataset은 episode별 실제 목표에 맞춰 `pick_buds_left`, `pick_card_left`, `pick_key_left` 중 하나를 task label로 둔다.

권장 task label:

| Dataset family | 권장 `SINGLE_TASK` |
|---|---|
| buds 관련 모든 단일 variant | `pick_buds_left` |
| card 관련 모든 단일 variant | `pick_card_left` |
| key 관련 모든 단일 variant | `pick_key_left` |
| multi-object merged | episode별 `pick_buds_left` / `pick_card_left` / `pick_key_left` |

근거:

- record script는 `--dataset.single_task=${SINGLE_TASK}`를 LeRobot에 전달하고, LeRobot record loop는 frame에 `"task": single_task`를 저장한다.
- LeRobot dataset read path는 `task_index`로 `meta/tasks.parquet`의 문자열을 찾아 sample의 `item["task"]`로 추가한다.
- LeRobot source comment는 tasks를 task-conditioned training에 사용할 수 있다고 설명한다.
- 현재 ACT policy source에서는 `task`를 직접 사용하는 코드를 확인하지 못했다. 하지만 inference preparation은 observation에 `task` 문자열을 넣고 있으므로, language/task-conditioned policy를 쓰면 label mismatch가 실제 동작 mismatch가 될 수 있다.

따라서 `fix_key_left`, `clear_key_left`, `buds_left_fix`, `buds_left_detecting_o1` 같은 label은 새 dataset에서는 쓰지 않는다. 실패 원인과 수집 목적은 repo_id의 `variant`와 session notes에 둔다.

## 6. `buds_left_o1` 충돌 해결안

권장 1안:

데이터는 둘 다 보존하고, canonical repo_id만 분리한다.

- 3cam 원본 `ssafy-d101/desk_clear_buds_left_o1` -> `ssafy-d101/pick_buds_left__base__3cam__o1`
- 2cam 사본/변형 `ssafy-d101/buds_left_o1` -> `ssafy-d101/pick_buds_left__base__2cam__o1`

config 갱신 방향:

- 기존 `embedded/training/lerobot_gpu/configs/buds_left_o1.env`는 현재 `DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_o1`, `EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"`라서 3cam 원본 학습 config로 취급한다.
- 이후 config를 수정할 때는 `DATASET_REPO_ID=ssafy-d101/pick_buds_left__base__3cam__o1`로 갱신하고, 2cam 학습 config는 별도 env에서 `DATASET_REPO_ID=ssafy-d101/pick_buds_left__base__2cam__o1`, `EXPECTED_CAMERA_KEYS="front wrist_left"`를 사용한다.
- local cache directory rename/move는 이 문서 작업 범위 밖이다. 실제 migration 전에는 Hub repo와 local cache를 함께 확인한다.

## 7. `_data` 접미사 미스터리 결과

확인 결과:

- `_data`는 repo local scripts에서 자동으로 붙는 suffix로 확인되지 않았다.
- `embedded/scripts/lerobot/lib/dataset_env.sh`의 자동 생성은 `${DATASET_PREFIX}_${YYYYMMDD_HHMMSS}` timestamp suffix만 붙인다.
- `embedded/scripts/lerobot/32_run_policy.sh`와 `policy_daemon.py`의 eval dataset 생성도 prefix + timestamp/task suffix 방식이며 `_data`를 붙이지 않는다.
- repo 검색에서 `_data` dataset으로 의미 있게 나온 것은 아래 explicit config 값뿐이다.

```text
embedded/training/lerobot_gpu/configs/buds_left_o1_no_wrist_right_data_train.env
embedded/training/lerobot_gpu/configs/buds_left_o2.env
DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_o1_no_wrist_right_data
```

- cache 확인 시 `ssafy-d101/desk_clear_buds_left_o1_no_wrist_right_data` directory는 없었다.
- cache에는 `ssafy-d101/desk_clear_buds_left_o1_no_wrist_right.bak.20260512`만 있었다.

결론: `_data`는 자동 suffix가 아니라 사람이 explicit하게 적은 repo_id로 보는 것이 맞다. 현재 cache 기준으로는 missing dataset reference다.

## 8. 새 데이터셋 추가 시 절차

1. 이름 결정

   - 목표 행동을 먼저 고른다: `pick_buds_left`, `pick_card_left`, `pick_key_left`.
   - 수집 목적을 variant로 고른다: `base`, `fix`, `rotation`, `detecting`, `sustained`.
   - camera를 확정한다: `3cam` 또는 `2cam`.
   - 같은 조합의 다음 ordinal을 고른다: `o1`, `o2`, `o3`.
   - 최종 repo_id를 만든다: `ssafy-d101/{task}__{variant}__{cam}__{version}`.

2. record env 설정

   - `DATASET_REPO_ID`는 canonical repo_id로 둔다.
   - `SINGLE_TASK`는 variant 없는 목표 task label로 둔다. 예: `pick_buds_left`.
   - `2cam`이면 `CAMERA_MODE=front_wrist_left`를 사용한다.
   - `3cam`이면 `front + wrist_left + wrist_right`가 들어가도록 camera 설정을 확인한다.

3. record 실행

   - 기존 dataset에 이어붙일 때만 `RESUME=true`를 쓴다.
   - 새 ordinal이면 새 repo_id로 record한다.
   - 실패 episode는 record 중 폐기하고 저장하지 않는다.

4. meta 확인 checklist

   - `meta/info.json`의 `total_episodes > 0`.
   - `meta/info.json`의 camera keys가 이름의 `cam`과 일치.
   - `meta/tasks.parquet`의 task label이 권장 label과 일치.
   - `task_index`가 의도치 않게 여러 개 생기지 않았는지 확인.
   - training config의 `DATASET_REPO_ID`와 `EXPECTED_CAMERA_KEYS`가 dataset metadata와 일치.

5. merged dataset 생성 시

   - source dataset repo_id와 version을 별도 notes 또는 merge log에 남긴다.
   - 새 repo_id는 `merged-{sources}` variant를 쓴다. 예: `pick_buds_left__merged-base-fix__2cam__o1`.
   - episode별 task label은 목표 object 기준으로 유지한다. 예: buds episode는 `pick_buds_left`, card episode는 `pick_card_left`.
