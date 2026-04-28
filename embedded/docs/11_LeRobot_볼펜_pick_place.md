# 11. LeRobot 볼펜 Pick-and-Place

이 문서는 SO-101 기준으로 `pick_and_place_pen` 데이터를 수집하고,
기록된 episode를 inspect/replay/train smoke 확인하는 최소 절차를 정리합니다.

현재 운영 naming은 `left/right` 기준입니다. 단일 암만 쓸 때도 `teleop.env` 에서
한쪽 side만 활성화해서 사용합니다.

권장 순서는 아래입니다.

1. `10_run_teleop.sh` 로 record OFF 동선 연습
2. `20_record_pen.sh` 로 짧은 1 episode record
3. `22_inspect_dataset.sh` 로 feature key/shape 확인
4. `31_replay_pen.sh` 로 방금 기록한 episode 재생 확인
5. 본격 record
6. `30_train_pen.sh` 로 smoke train 후 실제 train

## 1. 전제

- 리더암/팔로워암 캘리브레이션 완료
- `front`, `wrist_left`, `wrist_right` ZMQ 카메라 확인 완료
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

이번 테스트 환경은 ZMQ relay 뒤에 카메라 3대를 붙입니다.

- `front`
  - 책상 위 볼펜과 팔 전체가 보이는 RealSense 정면/탑뷰
- `wrist_left`
  - 왼쪽 그리퍼 시점
- `wrist_right`
  - 오른쪽 그리퍼 시점

양팔 물리 배치와 손목 카메라 이름의 의미는 task 공통 전제입니다. 먼저 [13_LeRobot_양팔_카메라_학습_구조.md](/home/gunho/project/em/embedded/docs/13_LeRobot_양팔_카메라_학습_구조.md)를 확인하세요.

같은 카메라를 **record와 미리보기에서 동시에** 써야 하므로 ZMQ relay를 사용합니다. `lerobot-record` 는 ZMQ consumer만 열고, 실제 카메라 장치는 relay 프로세스가 유일하게 엽니다.

처음에는 아래 조건으로 고정합니다.

- 해상도: `640x480`
- FPS: `front=15`, `wrist_left/right=30`
- 손목 UVC 2대는 같은 serial 로 잡힐 수 있으므로 사람이 화면을 보고 좌우를 확인

좌우 확인은 아래로 진행합니다.

```bash
./scripts/lerobot/diagnostics/identify_wrist_cameras.sh --write-env
```

주의:

- `wrist_left/right`가 바뀐 채 record하면 해당 데이터는 폐기 대상입니다.
- 카메라 USB 위치를 바꾸거나 재연결 순서가 바뀌면 record 전에 다시 확인하세요.
- `teleop.env` 는 bash가 읽기 때문에 `ROBOT_CAMERAS` 값 전체를 작은따옴표로 감싸야 합니다.
- 가장 쉬운 전체 확인 방법은 카메라를 모두 연결한 뒤 `./scripts/lerobot/00_check_hw.sh` 를 실행하는 것입니다.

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
DATASET_REPO_ID=
DATASET_PREFIX=team_em/pen_pick_place_right_smoke
SINGLE_TASK=pick_and_place_pen
NUM_EPISODES=50
FPS=30
EPISODE_TIME_S=30
RESET_TIME_S=8
AUTO_REST_MOVES=true
REST_MAX_START_DELTA_DEG=0
REST_MAX_FOLLOWING_ERROR_DEG=20
DATASET_ROOT=
PUSH_TO_HUB=false
CAMERA_MODE=front_wrist_left_wrist_right
```

의미:

- `DATASET_REPO_ID`
  - 특정 dataset 을 명시할 때만 사용. 비워두면 `DATASET_PREFIX` 로 자동 생성
- `DATASET_PREFIX`
  - 새 record 시 `${DATASET_PREFIX}_YYYYMMDD_HHMMSS` 이름을 자동 생성
- `NUM_EPISODES`
  - 목표 episode 수
- `PUSH_TO_HUB=false`
  - 이번 단계에서는 Hub 업로드 안 함
- `AUTO_REST_MOVES=true`
  - episode 시작/사이/종료 rest 이동을 자동화. 위험한 이동은 `goto_rest.py` 안전장치가 중단
- `REST_MAX_START_DELTA_DEG`, `REST_MAX_FOLLOWING_ERROR_DEG`
  - record 중 rest 이동 전/이동 중 안전 임계치. `REST_MAX_START_DELTA_DEG=0` 은 시작거리 제한 비활성화

`20_record_pen.sh` 에서는 `record.env` 를 읽기 전에 명령줄로 준 주요 값이 우선합니다. 예를 들어 `DATASET_REPO_ID`, `DATASET_PREFIX`, `SINGLE_TASK`, `NUM_EPISODES`, `EPISODE_TIME_S`, `RESET_TIME_S`, `AUTO_REST_MOVES`, `REST_MAX_*` 는 명령 앞에 붙이면 `record.env` 값을 덮어씁니다.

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
ZMQ_FRONT_SERIAL=auto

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

- 내부적으로 `relay/run_zmq_relay.sh <camera_key>` 와 `diagnostics/preview_camera.sh <camera_key>` 를 필요한 카메라 수만큼 실행한 뒤 `20_record_pen.sh` 를 실행합니다.
- 종료하면 preview 와 relay 도 같이 정리합니다.
- preview 없이 기록만 하고 싶으면:

```bash
START_PREVIEW=false ./scripts/lerobot/21_record_with_preview.sh
```

teleop 자체만 빠르게 확인할 때는 카메라를 붙이지 않습니다.

```bash
ARM_SIDE=right ./scripts/lerobot/10_run_teleop.sh
```

teleop 동작과 카메라 preview를 같이 확인할 때만 아래를 씁니다.

```bash
ARM_SIDE=right ./scripts/lerobot/15_run_teleop_with_cameras.sh
```

### 4-4. 그리퍼 보호 설정

3D 프린팅 그리퍼는 너무 강하게 쥐면 부품이 깨질 수 있으므로, teleop/record 모두 공통으로 gripper torque limit을 적용합니다.

```dotenv
SO101_GRIPPER_GUARD_ENABLE=true
SO101_GRIPPER_TORQUE_LIMIT_ENABLE=true
SO101_GRIPPER_TORQUE_LIMIT=300
SO101_GRIPPER_TORQUE_LIMIT_REQUIRED=true
SO101_GRIPPER_CLOSE_DIRECTION=increase
SO101_GRIPPER_LOAD_GUARD_ENABLE=false
SO101_GRIPPER_GUARD_LOAD_PCT=30
SO101_GRIPPER_GUARD_DEADBAND=0.5
# SO101_GRIPPER_MAX_CLOSE_POSITION=70
```

- `SO101_GRIPPER_TORQUE_LIMIT`: gripper 모터의 SRAM `Torque_Limit` 값. `300`은 1000 기준 약 30% 상한입니다.
- `SO101_GRIPPER_TORQUE_LIMIT_REQUIRED`: torque limit 적용/read-back 실패 시 실행을 중단합니다.
- `SO101_GRIPPER_LOAD_GUARD_ENABLE`: true면 load가 임계값 이상일 때 더 닫는 방향 명령을 차단하는 보조 안전장치를 켭니다.
- `SO101_GRIPPER_GUARD_LOAD_PCT`: load guard를 켰을 때 사용하는 임계값입니다.
- `SO101_GRIPPER_CLOSE_DIRECTION`: gripper 값이 커질수록 닫히면 `increase`, 작아질수록 닫히면 `decrease`
- `SO101_GRIPPER_MAX_CLOSE_POSITION`: 필요할 때만 쓰는 절대 닫힘 위치 제한

기본 설정은 gripper 위치 명령을 막지 않고, 모터 출력 토크 상한만 낮춥니다. `SO101_GRIPPER_LOAD_GUARD_ENABLE=true`를 켠 경우에도 여는 방향 명령은 막지 않습니다.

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
- `front`, `wrist_left`, `wrist_right` 카메라 영상이 observation으로 저장
- timestep마다 state/action이 같이 저장

처음에는 env 파일을 직접 고치지 말고 smoke 옵션으로 1개만 시험 기록하는 걸 권장합니다.

```bash
RECORD_SMOKE=true ARM_SIDE=right ./scripts/lerobot/20_record_pen.sh
```

기본 smoke 값은 `1 episode / 30s / reset 5s / push off` 입니다.

### 6-1. 기록 중 키보드 조작

`lerobot-record` 는 실행 중 전역 키 입력을 받습니다. 터미널/Rerun 어느 창에 포커스가 있어도 동작합니다.

- **`→` 오른쪽 화살표**: 현재 episode 를 즉시 저장하고 리셋 단계로 넘어감. 리셋 시간(`RESET_TIME_S`) 후 다음 episode 시작.
- **`←` 왼쪽 화살표**: 현재 episode 를 **버리고** 같은 episode 를 다시 녹화. 이 동작은 `lerobot-record` 내부 재시작이라, wrapper 레벨의 rest prep 은 다시 돌지 않습니다.
- **`ESC`**: 전체 세션 중단. 이미 저장된 episode 는 보존됨.

`→` 이후에는 현재 `lerobot-record` 호출이 끝난 뒤, `AUTO_REST_MOVES=true` 일 때 `20_record_pen.sh` 가 **rest prep** 을 한 번 더 실행하고 다음 episode 로 넘어갑니다.

### 6-2. Ctrl+C 의 함정

Ctrl+C 는 **빠른 강제 종료**입니다.

- **현재 녹화 중이던 episode 는 디스크에 안 쓰이고 날아갑니다.**
- 이미 `→` 로 저장을 찍은 이전 episode 는 남습니다.
- 한 번도 `→` 를 안 눌렀다면 `data/`, `videos/` 는 비어 있는 상태입니다.
- Ctrl+C 시 **즉시 중단**을 우선해서 `final park` 를 건너뜁니다.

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

### 6-3. Dataset 이름 충돌 방지

`20_record_pen.sh` 는 `DATASET_REPO_ID` 경로가 이미 있는데 `RESUME=true` 또는
`RECORD_CLEAN=true` 가 아니면 record 를 시작하지 않습니다. 예전 episode 를 새로
기록한 데이터로 착각해서 replay 하는 사고를 막기 위한 preflight 입니다.

새 smoke test 는 기본적으로 매번 새 이름으로 시작합니다. `DATASET_REPO_ID` 가 비어 있으면
`20_record_pen.sh` 가 `${DATASET_PREFIX}_YYYYMMDD_HHMMSS` 를 자동 생성하고,
성공한 dataset 이름을 `outputs/.last_dataset` 에 저장합니다.

```bash
RECORD_SMOKE=true ARM_SIDE=right ./scripts/lerobot/20_record_pen.sh
```

특정 dataset 을 명시해야 할 때는 `DATASET_REPO_ID` 를 명령 앞에 붙입니다. 이 값은
`record.env` 의 기본값보다 우선합니다.

task 자체가 바뀌면 dataset 이름과 `SINGLE_TASK` 를 함께 바꿉니다. 예:

```bash
DATASET_REPO_ID=team_em/cup_v1 SINGLE_TASK=move_cup ARM_SIDE=right ./scripts/lerobot/20_record_pen.sh
```

같은 task 를 더 모을 때는 같은 이름으로 `RESUME=true` 를 붙입니다.

### 6-4. 같은 이름으로 다시 시작하고 싶을 때 (테스트용)

LeRobot 은 같은 `DATASET_REPO_ID` 에 대해 폴더가 이미 있으면 `FileExistsError` 를 냅니다. 매번 이름을 바꾸지 않고 같은 이름을 재사용하려면:

```bash
DATASET_REPO_ID=team_em/<dataset_name> RECORD_CLEAN=true ./scripts/lerobot/20_record_pen.sh
```

`RECORD_CLEAN=true` 는 실행 전에 기존 데이터셋 경로를 **그대로 삭제**합니다.

- `DATASET_ROOT` 가 비어 있으면 `~/.cache/huggingface/lerobot/<DATASET_REPO_ID>`
- `DATASET_ROOT` 를 지정했으면 그 경로 자체

**경고**: 실제 수집 중인 데이터셋에는 절대 쓰지 마세요. 누적된 episode 전부 날아갑니다. **테스트 전용** 옵션입니다.

### 6-5. 에피소드별 rest 자세 자동 리셋

`20_record_pen.sh` 는 내부적으로 각 에피소드를 **별도 lerobot-record 호출** 로 돌립니다. 기본값 `AUTO_REST_MOVES=true` 에서는 호출 전/사이/종료 시 `calibration/internal/goto_rest.py` 를 실행해서 leader + follower 양쪽을 저장된 rest 자세로 복귀시킵니다.

흐름:

```
[Episode i]
  1. wrist_roll 을 좌우로 ±N° wiggle (~2s)  ← 사람이 leader 를 쥐고 있었으면 손 떼라는 신호
  2. settle 대기 (~1s)
  3. leader + follower 를 rest 자세로 선형 보간 이동 (~3s)
  4. lerobot-record --num_episodes=1 ... 실행 (30s 녹화)
  5. 다음 episode 또는 종료 시 다시 안전 체크 후 rest 이동
```

수동으로 rest 이동을 관리하고 싶으면 record 실행 앞에 `AUTO_REST_MOVES=false` 를 붙입니다. 이 경우 episode 사이/종료 시 자동 prep/park 는 실행되지 않습니다.

`14_rest_test.sh` 를 단독으로 실행할 때도 같은 안전장치가 켜져 있습니다. `record.env` 를 거치지 않는 직접 테스트에서는 필요하면 명령 앞에 `REST_MAX_START_DELTA_DEG=0 REST_MAX_FOLLOWING_ERROR_DEG=20` 처럼 붙여 임계치를 명시하세요.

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
- 이동 중 실제 joint 가 명령을 따라오지 못하면 `goto_rest.py` 가 중단하고 torque off 를 시도합니다. torque off 는 걸림/충돌로 계속 밀어붙이는 상황을 줄이지만, 자세에 따라 팔이 처질 수 있으므로 주변을 비우고 즉시 잡을 준비를 하세요.
- `REST_MAX_START_DELTA_DEG` 를 0보다 크게 주면 시작 자세가 target rest 에서 너무 멀 때 이동 전에 중단합니다. 기본값 0은 이 시작거리 제한을 끄고, 이동 중 추종 오차만 감시합니다.
- 종료 직후에는 `AUTO_REST_MOVES=true` 일 때만 `goto_rest.py --mode=park` 가 자동 실행됩니다. Ctrl+C 강제 중단은 final park 를 건너뜁니다.

#### 튜닝

| 항목 | 기본 | 언제 올릴까 |
|---|---|---|
| `wiggle_amplitude_deg` | 5 | 신호가 약하다 싶으면 8~10 |
| `move_duration_s` | 3 | rest 와 현재 자세 거리가 멀어 빠르게 움직이면 ↑ |
| `settle_wait_s` | 1 | 사람 반응 시간 더 필요하면 ↑ |
| `REST_MAX_START_DELTA_DEG` | 0 | 시작거리 제한이 꼭 필요할 때만 45, 60 등으로 설정 |
| `REST_MAX_FOLLOWING_ERROR_DEG` | 20 | 충돌이 아닌데 이동 중 자주 중단되면 30, 35 순서로 ↑ |

현재 구현은 선형 보간 대신 **ease-in-out 보간**과 30Hz 업데이트를 사용해, 연결 직후 갑자기 "툭" 치듯 움직이는 느낌을 줄였습니다. 또한 torque ON 직후 현재 자세를 goal 로 한 번 더 써서 초기 스냅을 완화합니다.

### 6-6. 이어붙이기 (누적 수집)

한 번에 50개 다 못 채우거나 날짜를 나눠서 수집하고 싶을 때는 `RESUME` 을 씁니다.

```bash
# 1차 세션: 새 데이터셋 생성
./scripts/lerobot/20_record_pen.sh

# 2차 세션: 같은 DATASET_REPO_ID 에 이어붙이기
RESUME=true ./scripts/lerobot/20_record_pen.sh
```

- 같은 `DATASET_REPO_ID` 에 episode 가 인덱스 이어서 쌓입니다 (`episode_000050.parquet`, ...).
- `DATASET_REPO_ID` 를 따로 주지 않으면 `outputs/.last_dataset` 의 마지막 성공 record 에 이어붙입니다.
- 이름을 바꾸면 별개 데이터셋이 되어 학습 시 둘 중 하나만 로드됩니다. 반드시 이름 유지.
- 다음 조건 중 하나라도 바뀌면 `--resume` 이 거부됩니다. 이 경우 새 이름(`v2`)으로 시작:
  - 카메라 구성 (개수/이름/해상도/fps)
  - robot 구성
  - `fps`

## 7. Dataset feature 확인

짧은 record 1개가 끝나면 replay 전에 먼저 dataset feature를 확인합니다.
`DATASET_REPO_ID` 를 따로 주지 않으면 `outputs/.last_dataset` 의 마지막 성공 record 를 사용합니다.

```bash
./scripts/lerobot/22_inspect_dataset.sh
```

확인할 것:

- `camera features`에 `observation.images.front`, `observation.images.wrist_left`, `observation.images.wrist_right`가 있는지
- `action`과 `observation.state` shape/names가 비어 있지 않은지
- `total_episodes`가 1 이상인지

여기서 camera key가 빠지면 record를 더 진행하지 말고 ZMQ/`teleop.env`부터 다시 확인합니다.

## 8. 재생 확인

episode 0 재생:
`DATASET_REPO_ID` 를 따로 주지 않으면 `outputs/.last_dataset` 의 마지막 성공 record 를 사용합니다.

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

## 9. Smoke train

record/replay가 정상일 때만 학습 파이프라인을 짧게 확인합니다.
`DATASET_REPO_ID` 를 따로 주지 않으면 `outputs/.last_dataset` 의 마지막 성공 record 를 사용합니다.

```bash
TRAIN_SMOKE=true ./scripts/lerobot/30_train_pen.sh
```

기본 smoke 값은 `100 steps / batch 1 / workers 0 / hub, wandb off` 입니다.
여기서 dataset load, forward/backward, checkpoint 저장 흐름이 통과하면 실제 `TRAIN_STEPS`로 학습합니다.

## 10. 이번 브랜치의 DoD

이번 브랜치 완료 기준은 아래입니다.

1. `record_pen.sh` 추가
2. `replay_pen.sh` 추가
3. `record.env.example` 추가
4. `teleop.env.example` 카메라 예시 보강
5. 문서 추가
6. 가능한 경우 실제 1 episode 기록, dataset inspect, replay, smoke train 확인

실제 하드웨어 사정 때문에 6번이 당장 어렵다면,
이번 브랜치는 문서/스크립트/설정 확정까지로 두고
record→replay 런타임 검증은 후속 브랜치에서 진행합니다.
