# 14. LeRobot 데스크 정리 MVP 계획

이 문서는 SO-101 양팔 로봇으로 음성 명령 기반 데스크 정리 데모를 만들기 위한 실행 계획입니다. 볼펜 `pen_v1`은 LeRobot 파이프라인 검증 자산이고, MVP 대상은 `buds`, `digital_car_key`, `phone`, `card_wallet` 4개입니다.

## 1. 목표

최종 목표는 책상 위 물체를 음성 명령으로 지정 위치에 정리하는 로봇 시스템입니다.

MVP는 아래 4개 object를 박스 또는 지정 영역에 넣는 데모입니다.

- `buds`
- `digital_car_key`
- `phone`
- `card_wallet`

단기 전략은 task별 imitation policy를 먼저 안정화하고, 이후 router와 vision verifier를 붙이는 것입니다. 강화학습이나 sim은 imitation baseline이 동작한 뒤 검토합니다.

## 2. 확정 원칙

- `policy`는 weights만이 아니라 전처리, 모델 구조, weights, 정규화 통계, observation/action key 매핑, 후처리를 포함한 추론 함수입니다.
- 물체별 dataset은 물리적으로 분리하되, schema는 통일해서 나중에 multitask 학습에 합칠 수 있게 합니다.
- 처음부터 하나의 multitask policy에 모든 것을 넣지 않습니다. task-per-policy와 router로 시작합니다.
- `pen_v1`은 MVP 대상이 아니라 record/train/inference/HF push 파이프라인 검증용으로 보존합니다.
- 외부 dataset은 우리 action head와 직접 호환되지 않습니다. VLA의 pretrained vision backbone 가치만 기대합니다.

## 3. MVP Object 분류

`small_case` grasp family:

- `buds`: 작은 매끄러운 박스
- `digital_car_key`: buds case와 유사한 작은 디지털키

`flat_rectangle` grasp family:

- `phone`: 큰 평면 직육면체
- `card_wallet`: 접힐 수 있는 얇은 평면 물체

첫 파일럿 object는 `buds`로 고정합니다. `wallet`은 변형성과 미끄러짐 때문에 첫 schema 검증 task로 부적합합니다.

## 4. 데이터 수집 전 Blocker

아래 결정이 끝나기 전에는 본 수집을 시작하지 않습니다.

1. Reach overlap 실측
2. Destination 위치 확정
3. Arms 구성 확정
4. Success/failure 기준 확정
5. Schema와 collection protocol 문서화

Reach overlap 실측 방법:

```text
1. 오른팔을 최대한 왼쪽으로 뻗을 수 있는 자세에서 그리퍼 끝 위치를 책상에 마킹
2. 왼팔을 최대한 오른쪽으로 뻗을 수 있는 자세에서 그리퍼 끝 위치를 마킹
3. 두 마킹 사이를 확인
   - overlap 있음: transfer zone 존재
   - gap 있음: dead zone 존재
```

현시점 MVP는 destination 박스를 왼팔 reachable 영역에 두고, 왼팔 single-arm으로 시작합니다. 데드존 handoff, 오른팔 push, ㄱ자 도구는 MVP 이후 옵션으로 둡니다.

## 5. 권장 Arms 구성

왼팔 single-arm MVP 기준:

```text
arms_active:   ["left"]
arms_recorded: ["left"]
cameras:       ["front", "wrist_left"]
optional:      ["wrist_right"]  # 반대편 고정 보조 시점
right_arm:     rest_fixed 또는 disconnected
```

`wrist_right`를 observation에 포함한다면 오른팔 자세는 record와 inference에서 고정되어야 합니다. 움직이는 오른팔에 달린 카메라는 시점이 바뀌므로 dataset 분포를 흔듭니다.

## 6. Success / Failure 기준

Success:

- `success_pick`: 물체가 테이블에서 완전히 들림
- `success_place`: 물체가 지정 박스 또는 영역 안에 놓임
- `success_final`: gripper가 물체를 놓은 뒤 다시 건드리지 않고 rest로 복귀

Failure:

- 물체를 밀기만 하고 잡지 못함
- 물체를 떨어뜨림
- 박스 또는 지정 영역 밖에 놓음
- 충돌, 자기 자신 침범, 위험 동작

## 7. Multitask 호환 Schema

Dataset 사이에서 아래 항목을 통일합니다.

- camera keys: `front`, `wrist_left`, 필요 시 `wrist_right`
- resolution: `640x480`
- fps: 가능하면 `30`, front만 낮추면 모든 dataset에서 동일하게 유지
- color mode: RGB로 통일
- arms_recorded: single-arm이면 `["left"]`
- state/action dim: 그리퍼 포함 여부 고정
- action 표현: absolute joint target
- calibration snapshot: dataset repo에 함께 보존하거나 절차를 고정
- ready_pose/end_pose: 모든 episode에서 동일
- task label: naming rule에 맞춤
- success 기준: 이 문서 기준과 동일

## 8. Collection Protocol

- workspace는 왼팔 reachable 영역으로 시작합니다.
- object 시작 위치는 3x3 grid 중 일부 위치로 분산합니다.
- object 회전은 family별로 제한합니다.
  - `small_case`: `0`, `+30`, `-30`도
  - `flat_rectangle`: `0`, `+20`, `-20`도
- destination은 MVP 동안 고정합니다.
- 조명, 배경, 카메라 위치는 record와 inference에서 유지합니다.
- episode 시작은 항상 left ready/rest pose입니다.
- episode 종료는 place 후 gripper open, arm rest 복귀입니다.
- 50개를 한 번에 찍지 말고 5개 pilot, 이후 10개 단위로 검증하며 늘립니다.

## 9. Naming / Versioning

Dataset repo:

```text
ssafy-d101/desk_clear_buds_left_v1
ssafy-d101/desk_clear_digital_car_key_left_v1
ssafy-d101/desk_clear_phone_left_v1
ssafy-d101/desk_clear_card_wallet_left_v1
```

Task label:

```text
desk_clear_buds_left_pick_place
desk_clear_digital_car_key_left_pick_place
desk_clear_phone_left_pick_place
desk_clear_card_wallet_left_pick_place
```

Policy repo:

```text
ssafy-d101/<dataset_basename>_<policy_type>_<policy_version>
예: ssafy-d101/desk_clear_buds_left_v1_act_v1
```

Versioning:

- schema 변경 없이 episode만 추가하면 같은 dataset repo를 유지합니다.
- schema가 바뀌면 dataset `vN+1`을 만듭니다.
- policy 재학습은 policy repo suffix만 올립니다.

## 10. Pilot 검증

`buds` 5 episode pilot에서 확인할 항목:

1. LeRobotDataset load 성공
2. camera key와 frame shape 정상
3. action/state dim 정상
4. action stats min/max가 안전 범위
5. NaN 없음
6. replay가 record 영상과 유사하게 재현
7. 1 epoch smoke train 성공

5 episode는 품질 평가가 아니라 schema와 pipeline 검증입니다. 정책 품질 평가는 10-20 episode 이후부터 합니다.

## 11. Phase 계획

Phase 0: 결정과 문서화

- reach overlap 실측
- destination 위치 결정
- arms 구성 결정
- success/failure 기준 확정
- schema와 collection protocol 확정
- `pen_v1` schema audit

Phase 1: `buds`

- 5 episode pilot
- inspect/replay/smoke train
- 10 episode 단위로 총 30-50까지 확장
- ACT 학습 및 실제 inference 검증

수집 세션은 `record.env`를 매번 편집하지 말고 아래 래퍼로 시작합니다.

```bash
./scripts/lerobot/23_record_task_session.sh
```

이 래퍼는 dataset/task 같은 고정값을 확인한 뒤 `zone`, `session_name`, `episode 수`, `object_start_pattern`, `notes`를 입력받고, 성공/실패 상태를 `dataset_notes.md`에 append합니다. LeRobot episode 내부 라벨을 바꾸는 것이 아니라 세션 단위 metadata를 남기는 용도입니다.

Phase 2: `digital_car_key`

- 같은 schema로 pilot과 본 수집
- 단일 task ACT 학습
- 선택적으로 `buds + digital_car_key` multitask ACT 비교

Phase 3: `phone`, `card_wallet`

- 각각 5 episode pilot
- 각각 30-50 episode 본 수집
- 단일 task ACT policy 확보

Phase 4: Router / inference infra

- hot-swap `policy_server.py`
- keyword 기반 router
- vision feasibility check
- 텍스트 또는 음성 명령 데모

Phase 5: VLA / multitask

- 4개 dataset 합친 multitask ACT 비교
- SmolVLA 또는 pi0 finetune 검토

Phase 6: 데드존 확장

- left pick-place
- right push-to-left-zone
- zone classifier
- ㄱ자 도구는 manual teleop feasibility를 먼저 통과한 경우만 검토

## 12. 제외 항목

- STT 통합은 Phase 4 전까지 텍스트 입력으로 대체합니다.
- RL/sim은 현 단계에서 진행하지 않습니다.
- gripper-gripper direct handoff는 MVP가 아닙니다.
- 데드존 해결, ㄱ자 도구, ArUco zone classifier는 Phase 6 옵션입니다.
