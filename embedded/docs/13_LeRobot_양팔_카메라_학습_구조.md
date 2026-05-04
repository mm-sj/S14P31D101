# 13. LeRobot 양팔 카메라 학습 구조

이 문서는 SO-101 양팔 배치, 손목 카메라 이름, single-arm policy 학습 시 observation/action 구성을 정리합니다. 볼펜뿐 아니라 모든 LeRobot imitation learning task 의 공통 전제입니다.

현재 프로젝트 기준:

```text
pen_v1:     오른팔 작업 기준. 필기구/펜류를 오른쪽에서 잡는 검증 자산.
desk_clear: 왼팔 작업 기준. 버즈/키/잡다한 물건은 왼쪽 작업영역에 두고 왼팔로 정리.
```

따라서 `pen_v1` 문서나 env를 그대로 복사해 `desk_clear`에 쓰면 `ARM_SIDE`, dataset 이름, policy 이름이 오른팔 기준으로 섞일 수 있습니다. `desk_clear_*_left_*` 작업은 항상 왼팔 policy로 새 env를 만듭니다.

## 1. 물리 배치

현재 SO-101 양팔은 책상을 가운데 두고 좌우 끝에 설치되어 있으며, 두 팔이 서로 마주보는 구조입니다. 책상 폭은 약 `1100mm` 입니다.

```text
[left arm]  ---- 책상 / 작업공간 ----  [right arm]
   wrist_left 카메라  ---> 작업공간 / 오른팔 쪽 관찰
                         <--- wrist_right 카메라
```

손목 카메라 이름은 "그 카메라가 달린 팔" 기준입니다.

- `wrist_left`: 왼팔에 달린 카메라
- `wrist_right`: 오른팔에 달린 카메라
- `front`: 책상 위 작업공간을 보는 고정 RealSense 카메라

## 2. Single-Arm Policy 원칙

처음에는 양팔을 동시에 학습하지 않고, 한쪽 팔 action/state 만 쓰는 single-arm policy 를 먼저 성공시킵니다.

오른팔 policy 권장 구성:

- action/state: 오른쪽 follower 한 팔만 사용
- camera: `front`, `wrist_right`, `wrist_left`
- 왼팔: 움직이지 않고 항상 같은 rest pose 에 고정
- 현재 용도: `pen_v1`, 필기구/펜류

왼팔 policy 권장 구성:

- action/state: 왼쪽 follower 한 팔만 사용
- camera: `front`, `wrist_left`, `wrist_right`
- 오른팔: 움직이지 않고 항상 같은 rest pose 에 고정
- 현재 용도: `desk_clear_keys_left_*`, `desk_clear_buds_left_*`, 이후 desk clear 물체들

## 3. 반대편 손목 카메라를 쓰는 이유

두 팔이 서로 마주보고 있으므로, 반대편 손목 카메라는 작업하는 팔과 물체를 다른 각도에서 볼 수 있습니다.

예를 들어 오른팔로 물체를 집는 task 에서 `wrist_left` 는 왼팔 작업용 카메라가 아니라, 오른팔 작업공간을 보는 반대편 보조 관찰 카메라로 쓸 수 있습니다.

이 구성은 오른팔 손목 카메라가 물체에 가까워지며 흔들리거나 가려질 때 보완 시점을 제공합니다.

## 4. 반드시 지킬 것

- record 와 inference 에서 카메라 key 를 바꾸지 않습니다.
- `wrist_left/right` 는 dataset feature key 로 저장되므로, 이름을 바꾸면 policy 가 기대하는 observation key 와 달라집니다.
- 반대편 팔의 손목 카메라를 observation 에 넣는 경우, 그 팔 자세는 record 와 inference 에서 같아야 합니다.
- 반대편 팔이 매번 다른 자세에 있으면 카메라 시점이 바뀌어서 모델이 물체 위치보다 카메라 위치 변화에 흔들릴 수 있습니다.
- 양팔을 동시에 움직이는 policy 는 별도 task 입니다. 먼저 single-arm policy 를 성공시킨 뒤 확장합니다.

## 5. 데이터 수집 판단 기준

오른팔만 작업하는 task:

- 오른팔 데이터만 먼저 충분히 모읍니다.
- `front + wrist_right + wrist_left` 를 observation 으로 사용합니다.
- 왼팔은 관찰 카메라 거치대처럼 고정합니다.
- 예: `ssafy-d101/pen_v1`, `ssafy-d101/pen_v1_act_v1`

왼팔만 작업하는 task:

- 왼팔 데이터만 먼저 충분히 모읍니다.
- `front + wrist_left + wrist_right` 를 observation 으로 사용합니다.
- 오른팔은 관찰 카메라 거치대처럼 고정합니다.
- 예: `ssafy-d101/desk_clear_keys_left_v2`, `ssafy-d101/desk_clear_keys_left_v2_act_v1`

반대쪽 팔도 같은 task 를 수행해야 하는 경우:

- 반대쪽 팔 데이터도 별도로 수집합니다.
- 오른팔 policy 데이터와 왼팔 policy 데이터는 action/state 기준이 다르므로 섞지 않습니다.

상위 시스템이 상황에 따라 왼팔/오른팔을 선택해야 하는 경우:

- 왼팔 policy 와 오른팔 policy 를 따로 만들고, 상위 planner/vision 로직이 어느 policy 를 실행할지 결정합니다.
- 양팔 action 을 동시에 출력하는 policy 는 그 다음 단계에서 별도 dataset 으로 설계합니다.
