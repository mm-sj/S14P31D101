# 11. LeRobot 볼펜 Pick-and-Place

이 문서는 단일 암 SO-101 기준으로 `pick_and_place_pen` 데이터를 수집하고,
기록된 episode를 재생 확인하는 최소 절차를 정리합니다.

현재 운영 naming은 `left/right` 기준입니다. 단일 암만 쓸 때도 `teleop.env` 에서
한쪽 side만 활성화해서 사용합니다.

이번 단계 목표는 학습 전체가 아니라 아래 두 가지입니다.

1. `lerobot-record` 로 1개 이상 episode 기록
2. `lerobot-replay` 로 방금 기록한 episode 재생 확인

추가로 학습을 바로 이어서 하고 싶다면 아래 스크립트를 씁니다.

```bash
./scripts/lerobot/30_train_pen.sh
```

## 1. 전제

- 리더암 1대, 팔로워암 1대
- USB 카메라 2대
- 기존 teleoperation 성공 상태
- `./scripts/bootstrap.sh` 완료
- `./scripts/install_ros2_humble.sh` 완료
- `dialout`, `video` 그룹 반영 완료

teleop 자체가 아직 안 됐다면 먼저 [10_LeRobot_브링업.md](/home/gunho/project/em/embedded/docs/10_LeRobot_브링업.md)를 따릅니다.

## 2. 데이터는 어디에 저장되나

기본값으로는 repo 안이 아니라 로컬 사용자 캐시에 저장됩니다.

```bash
~/.cache/huggingface/lerobot/team_em/pen_pick_place_v1/
```

여기에 아래가 같이 저장됩니다.

- `data/.../*.parquet`
  - timestep별 관절 상태(state), teleop action, timestamp
- `videos/.../*.mp4`
  - 카메라별 observation 비디오
- `meta/...`
  - fps, task 이름, 카메라 이름, 통계 정보

즉 동영상도 기본적으로 네 로컬 머신에 저장됩니다.

## 3. 카메라 구성

이번 테스트 환경은 손목캠이 아니라 USB 카메라 2대를 씬 카메라처럼 씁니다.

- `front`
  - 책상 위 볼펜과 팔 전체가 보이는 각도
- `side`
  - 그리퍼 근처 접근이 보이는 측면 각도

같은 카메라를 **record와 미리보기에서 동시에** 써야 하면, RealSense는 relay가 필요합니다. 기본 RealSense SDK 장치는 exclusive lock 이라 `lerobot-record` 와 별도 viewer 가 같은 장치를 동시에 직접 열 수 없습니다.

처음에는 아래 조건으로 고정합니다.

- 해상도: `640x480`
- FPS: `30`
- 카메라 2대 모두 OpenCV 카메라

`teleop.env` 에는 예를 들어 이렇게 넣습니다.

```dotenv
ROBOT_CAMERAS='{ front: {type: opencv, index_or_path: 0, width: 640, height: 480, fps: 30}, side: {type: opencv, index_or_path: 2, width: 640, height: 480, fps: 30}}'
```

주의:

- `0`, `2`는 예시입니다.
- 실제 카메라 번호는 장비마다 다를 수 있습니다.
- `teleop.env` 는 bash가 읽기 때문에 `ROBOT_CAMERAS` 값 전체를 작은따옴표로 감싸야 합니다.
- 가장 쉬운 확인 방법은 카메라 2대를 모두 연결한 뒤 `./scripts/lerobot/00_check_hw.sh` 를 실행하고,
  카메라 하나를 잠깐 분리한 뒤 다시 `./scripts/lerobot/00_check_hw.sh` 를 실행해서
  사라진 `/dev/video*` 가 어떤 카메라인지 확인하는 것입니다.
- 필요하면 `uv run lerobot-find-cameras opencv` 로 한 번 더 확인합니다.

## 4. 설정 파일 준비

작업 경로:

```bash
cd "$(git rev-parse --show-toplevel)/embedded"
```

teleop 설정:

```bash
cp config/lerobot/teleop.env.example config/lerobot/teleop.env
```

record 설정:

```bash
cp config/lerobot/record.env.example config/lerobot/record.env
```

### 4-1. `teleop.env` 에서 확인할 값

- `ARM_SIDES`
- 활성 side의 `ARM_<SIDE>_ROBOT_PORT`
- 활성 side의 `ARM_<SIDE>_TELEOP_PORT`
- 활성 side의 `ARM_<SIDE>_ROBOT_ID`
- 활성 side의 `ARM_<SIDE>_TELEOP_ID`
- `ROBOT_CAMERAS`

예를 들어 왼팔 한 세트만 쓸 때는 아래처럼 둡니다.

```dotenv
ARM_SIDES="left"
ARM_LEFT_ROBOT_PORT=/dev/so101_left
ARM_LEFT_TELEOP_PORT=/dev/so101_leader_left
ARM_LEFT_ROBOT_ID=left
ARM_LEFT_TELEOP_ID=leader_left
```

오른팔만 쓸 때는 `ARM_SIDES="right"` 로 바꾸고 `ARM_RIGHT_*` 값만 채우면 됩니다.

### 4-2. `record.env` 기본값

```dotenv
DATASET_REPO_ID=team_em/pen_pick_place_v1
SINGLE_TASK=pick_and_place_pen
NUM_EPISODES=50
FPS=30
EPISODE_TIME_S=30
RESET_TIME_S=8
DATASET_ROOT=
PUSH_TO_HUB=false
CAMERA_MODE=front_side
```

의미:

- `DATASET_REPO_ID`
  - 로컬 저장 경로와 데이터셋 식별자
- `NUM_EPISODES`
  - 목표 episode 수
- `PUSH_TO_HUB=false`
  - 이번 단계에서는 Hub 업로드 안 함

### 4-3. 같은 PC에서 ZMQ 카메라를 보면서 수집하기

학습 데이터에도 넣고, 동시에 네가 같은 영상을 보면서 teleop 하려면 카메라를 ZMQ relay 뒤로 붙이는 게 맞습니다.

1. 카메라별 relay 실행

```bash
./scripts/lerobot/relay/run_zmq_relay.sh front
./scripts/lerobot/relay/run_zmq_relay.sh wrist_left
./scripts/lerobot/relay/run_zmq_relay.sh wrist_right
```

2. 별도 미리보기 창 실행

```bash
./scripts/lerobot/diagnostics/preview_camera.sh front
./scripts/lerobot/diagnostics/preview_camera.sh wrist_left
./scripts/lerobot/diagnostics/preview_camera.sh wrist_right
```

3. `teleop.env` 에 `ZMQ_CAMERA_KEYS` 와 카메라별 `ZMQ_<KEY>_*` 값을 설정하고,
   `ROBOT_CAMERAS` 또는 `ARM_<SIDE>_ROBOT_CAMERAS` 를 ZMQ consumer 기준으로 설정

```dotenv
ZMQ_CAMERA_KEYS="front wrist_left wrist_right"

ZMQ_FRONT_KIND=realsense
ZMQ_FRONT_CAMERA_NAME=front
ZMQ_FRONT_PORT=5555
ZMQ_FRONT_SERIAL=248622302354

ZMQ_WRIST_LEFT_KIND=opencv
ZMQ_WRIST_LEFT_CAMERA_NAME=wrist_left
ZMQ_WRIST_LEFT_PORT=5556
ZMQ_WRIST_LEFT_DEVICE=/dev/v4l/by-path/...-video-index0

ZMQ_WRIST_RIGHT_KIND=opencv
ZMQ_WRIST_RIGHT_CAMERA_NAME=wrist_right
ZMQ_WRIST_RIGHT_PORT=5557
ZMQ_WRIST_RIGHT_DEVICE=/dev/v4l/by-path/...-video-index0

ROBOT_CAMERAS='{ front: {type: zmq, server_address: "127.0.0.1", port: 5555, camera_name: "front", width: 640, height: 480, fps: 15}, wrist_left: {type: zmq, server_address: "127.0.0.1", port: 5556, camera_name: "wrist_left", width: 640, height: 480, fps: 30}, wrist_right: {type: zmq, server_address: "127.0.0.1", port: 5557, camera_name: "wrist_right", width: 640, height: 480, fps: 30}}'
```

이 구조에서는:

- `relay/run_zmq_relay.sh <camera_key>` 가 각 카메라 장치를 **유일하게** 엽니다.
- `diagnostics/preview_camera.sh <camera_key>` 는 같은 ZMQ 스트림을 구독해서 보여줍니다.
- `20_record_pen.sh` / `10_run_teleop.sh` / `checks/05_check_zmq_streams.sh` 도 같은 ZMQ 스트림을 camera input 으로 사용합니다.

즉 사람과 LeRobot 이 같은 `front/wrist_left/wrist_right` 영상을 보게 됩니다.

매번 relay 와 preview 를 따로 올리기 불편하면 아래 래퍼를 써도 됩니다.

```bash
./scripts/lerobot/21_record_with_preview.sh
```

- 내부적으로 `relay/run_realsense_relay.sh` -> `diagnostics/preview_front.sh` -> `20_record_pen.sh` 순서로 자동 실행합니다.
- 종료하면 preview 와 relay 도 같이 정리합니다.
- preview 없이 기록만 하고 싶으면:

```bash
START_PREVIEW=false ./scripts/lerobot/21_record_with_preview.sh
```

## 5. 성공 기준

이번 태스크에서 성공 episode는 아래 3개를 모두 만족해야 합니다.

1. 펜이 목표 펜꽂이에 삽입되고 손을 놓아도 유지된다.
2. 에피소드가 제한 시간(`30s`) 안에 끝난다.
3. 종료 후 팔이 리셋 포즈로 복귀한다.

하나라도 만족하지 않으면 실패 episode로 보고 replay 확인 후 버립니다.

## 6. 기록

실행:

```bash
./scripts/lerobot/20_record_pen.sh
```

이 스크립트는 내부적으로 아래를 조합합니다.

- `config/lerobot/teleop.env`
- `config/lerobot/record.env`
- `lerobot-record`

기록 중에는:

- 리더암으로 팔로워암을 조작
- `front`, `side` 카메라 영상이 observation으로 저장
- timestep마다 state/action이 같이 저장

처음에는 `NUM_EPISODES=1` 로 바꿔서 1개만 시험 기록하는 걸 권장합니다.

### 6-1. 기록 중 키보드 조작

`lerobot-record` 는 실행 중 전역 키 입력을 받습니다. 터미널/Rerun 어느 창에 포커스가 있어도 동작합니다.

- **`→` 오른쪽 화살표**: 현재 episode 를 즉시 저장하고 리셋 단계로 넘어감. 리셋 시간(`RESET_TIME_S`) 후 다음 episode 시작.
- **`←` 왼쪽 화살표**: 현재 episode 를 **버리고** 같은 episode 를 다시 녹화. 이 동작은 `lerobot-record` 내부 재시작이라, wrapper 레벨의 rest prep 은 다시 돌지 않습니다.
- **`ESC`**: 전체 세션 중단. 이미 저장된 episode 는 보존됨.

`→` 이후에는 현재 `lerobot-record` 호출이 끝난 뒤, `20_record_pen.sh` 가 **rest prep** 을 한 번 더 실행하고 다음 episode 로 넘어갑니다.

### 6-2. Ctrl+C 의 함정

Ctrl+C 는 **빠른 강제 종료**입니다.

- **현재 녹화 중이던 episode 는 디스크에 안 쓰이고 날아갑니다.**
- 이미 `→` 로 저장을 찍은 이전 episode 는 남습니다.
- 한 번도 `→` 를 안 눌렀다면 `data/`, `videos/` 는 비어 있는 상태입니다.
- 현재는 Ctrl+C 시 **즉시 중단**을 우선해서 `final park` 를 건너뜁니다.

종료는 가능하면 `→` (1개 저장) 또는 `ESC` (세션 종료) 로 하세요.

Ctrl+C 뒤에 rest 자세로 되돌리고 싶으면 수동으로 아래를 한 번 더 돌리면 됩니다.

```bash
uv run python scripts/lerobot/calibration/internal/goto_rest.py \
  --mode=park \
  --leader-rest-pose config/lerobot/leader_rest_pose.json \
  --follower-rest-pose config/lerobot/follower_rest_pose.json
```

저장 여부 확인:

```bash
ls ~/.cache/huggingface/lerobot/${DATASET_REPO_ID}/data/chunk-000/ 2>/dev/null
ls ~/.cache/huggingface/lerobot/${DATASET_REPO_ID}/videos/chunk-000/observation.images.front/ 2>/dev/null
```

비어 있으면 실제로 저장된 episode 가 없는 것.

### 6-3. 같은 이름으로 다시 시작하고 싶을 때 (테스트용)

LeRobot 은 같은 `DATASET_REPO_ID` 에 대해 폴더가 이미 있으면 `FileExistsError` 를 냅니다. 매번 이름을 바꾸지 않고 같은 이름을 재사용하려면:

```bash
RECORD_CLEAN=true ./scripts/lerobot/20_record_pen.sh
```

`RECORD_CLEAN=true` 는 실행 전에 기존 데이터셋 경로를 **그대로 삭제**합니다.

- `DATASET_ROOT` 가 비어 있으면 `~/.cache/huggingface/lerobot/<DATASET_REPO_ID>`
- `DATASET_ROOT` 를 지정했으면 그 경로 자체

**경고**: 실제 수집 중인 데이터셋에는 절대 쓰지 마세요. 누적된 episode 전부 날아갑니다. **테스트 전용** 옵션입니다.

### 6-4. 에피소드별 rest 자세 자동 리셋

`20_record_pen.sh` 는 내부적으로 각 에피소드를 **별도 lerobot-record 호출** 로 돌리고, 호출 사이에 `calibration/internal/goto_rest.py` 를 실행해서 leader + follower 양쪽을 저장된 rest 자세로 복귀시킵니다.

흐름:

```
[Episode i]
  1. wrist_roll 을 좌우로 ±N° wiggle (~2s)  ← 사람이 leader 를 쥐고 있었으면 손 떼라는 신호
  2. settle 대기 (~1s)
  3. leader + follower 를 rest 자세로 선형 보간 이동 (~3s)
  4. lerobot-record --num_episodes=1 ... 실행 (30s 녹화)
```

#### 1회 세팅: leader / follower rest 자세 캡처

처음 한 번은 leader 와 follower 의 rest 자세를 **각각 따로** 저장해야 합니다.

```bash
./scripts/lerobot/13_capture_rest_pose.sh leader
./scripts/lerobot/13_capture_rest_pose.sh follower
```

- `leader`:
  - leader 암을 원하는 rest 자세로 손으로 잡고 ENTER
  - `config/lerobot/leader_rest_pose.json` 생성
- `follower`:
  - teleop 등으로 follower 를 원하는 rest 자세에 맞춘 뒤 ENTER
  - `config/lerobot/follower_rest_pose.json` 생성

leader/follower calibration 이 다를 수 있으므로, 두 팔의 rest pose 는 같은 숫자를 공유하지 않고 각자 따로 저장합니다.

저장된 파일 예시:

```json
{
  "pose": {"shoulder_pan.pos": 0.5, "shoulder_lift.pos": -12.3, "...": "..."},
  "jitter_deg": 2.0,
  "wiggle_amplitude_deg": 5.0,
  "wiggle_duration_s": 2.0,
  "move_duration_s": 3.0,
  "settle_wait_s": 1.0
}
```

#### 고정 vs 살짝 변동

- `jitter_deg: 0.0` → 모든 에피소드가 **완전히 같은** 시작 자세. 데이터 50개 미만일 때 권장.
- `jitter_deg: 2.0` → 에피소드마다 각 joint 에 ±2° 균등분포 랜덤 offset. 수백 에피소드 이상일 때 일반화에 유리. gripper 는 jitter 대상에서 제외. leader/follower 에 같은 joint offset 을 적용하되, 각자 별도 rest pose 기준으로 이동합니다.

먼저 `0.0` 으로 baseline 을 찍고, 필요할 때 올리는 걸 권장합니다.

#### 안전 주의

- wiggle 이 시작되는 순간 leader torque 가 잠깐 켜집니다. 사람이 leader 를 꽉 쥐고 있으면 모터가 저항에 걸립니다. wiggle 감지 즉시 손을 떼고 한 발 물러나세요.
- 보간 이동 3 초 동안 leader + follower 양쪽이 동시에 **각자의 rest 자세**로 움직입니다. workspace 에 장애물 (도구, 박스, 팔꿈치) 이 없는지 확인한 뒤 실행하세요.
- 종료 직후 `goto_rest.py --mode=park` 가 자동 실행되므로, 세션 끝난 직후에도 팔은 rest 자세로 복귀합니다.

#### 튜닝

| 항목 | 기본 | 언제 올릴까 |
|---|---|---|
| `wiggle_amplitude_deg` | 5 | 신호가 약하다 싶으면 8~10 |
| `move_duration_s` | 3 | rest 와 현재 자세 거리가 멀어 빠르게 움직이면 ↑ |
| `settle_wait_s` | 1 | 사람 반응 시간 더 필요하면 ↑ |

현재 구현은 선형 보간 대신 **ease-in-out 보간**과 30Hz 업데이트를 사용해, 연결 직후 갑자기 "툭" 치듯 움직이는 느낌을 줄였습니다. 또한 torque ON 직후 현재 자세를 goal 로 한 번 더 써서 초기 스냅을 완화합니다.

### 6-5. 이어붙이기 (누적 수집)

한 번에 50개 다 못 채우거나 날짜를 나눠서 수집하고 싶을 때는 `RESUME` 을 씁니다.

```bash
# 1차 세션: 새 데이터셋 생성
./scripts/lerobot/20_record_pen.sh

# 2차 세션: 같은 DATASET_REPO_ID 에 이어붙이기
RESUME=true ./scripts/lerobot/20_record_pen.sh
```

- 같은 `DATASET_REPO_ID` 에 episode 가 인덱스 이어서 쌓입니다 (`episode_000050.parquet`, ...).
- 이름을 바꾸면 별개 데이터셋이 되어 학습 시 둘 중 하나만 로드됩니다. 반드시 이름 유지.
- 다음 조건 중 하나라도 바뀌면 `--resume` 이 거부됩니다. 이 경우 새 이름(`v2`)으로 시작:
  - 카메라 구성 (개수/이름/해상도/fps)
  - robot 구성
  - `fps`

## 7. 재생 확인

episode 0 재생:

```bash
./scripts/lerobot/31_replay_pen.sh 0
```

다른 episode 재생:

```bash
./scripts/lerobot/31_replay_pen.sh 3
```

이 단계에서 확인할 것:

- 재생이 정상적으로 돌아가는지
- 펜이 실제로 목표 위치로 갔는지
- 실패 episode를 버릴지 판단 가능한지

## 8. 이번 브랜치의 DoD

이번 브랜치 완료 기준은 아래입니다.

1. `record_pen.sh` 추가
2. `replay_pen.sh` 추가
3. `record.env.example` 추가
4. `teleop.env.example` 카메라 예시 보강
5. 문서 추가
6. 가능한 경우 실제 1 episode 기록 및 재생 확인

실제 하드웨어 사정 때문에 6번이 당장 어렵다면,
이번 브랜치는 문서/스크립트/설정 확정까지로 두고
record→replay 런타임 검증은 후속 브랜치에서 진행합니다.
