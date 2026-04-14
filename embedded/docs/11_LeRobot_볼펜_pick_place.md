# 11. LeRobot 볼펜 Pick-and-Place

이 문서는 단일 암 SO-101 기준으로 `pick_and_place_pen` 데이터를 수집하고,
기록된 episode를 재생 확인하는 최소 절차를 정리합니다.

이번 단계 목표는 학습 전체가 아니라 아래 두 가지입니다.

1. `lerobot-record` 로 1개 이상 episode 기록
2. `lerobot-replay` 로 방금 기록한 episode 재생 확인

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
- 가장 쉬운 확인 방법은 카메라 2대를 모두 연결한 뒤 `./scripts/lerobot/check_hw.sh` 를 실행하고,
  카메라 하나를 잠깐 분리한 뒤 다시 `./scripts/lerobot/check_hw.sh` 를 실행해서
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

- `ROBOT_PORT`
- `TELEOP_PORT`
- `ROBOT_ID=my_follower`
- `TELEOP_ID=my_leader`
- `ROBOT_CAMERAS`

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

## 5. 성공 기준

이번 태스크에서 성공 episode는 아래 3개를 모두 만족해야 합니다.

1. 펜이 목표 펜꽂이에 삽입되고 손을 놓아도 유지된다.
2. 에피소드가 제한 시간(`30s`) 안에 끝난다.
3. 종료 후 팔이 리셋 포즈로 복귀한다.

하나라도 만족하지 않으면 실패 episode로 보고 replay 확인 후 버립니다.

## 6. 기록

실행:

```bash
./scripts/lerobot/record_pen.sh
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
- **`←` 왼쪽 화살표**: 현재 episode 를 **버리고** 같은 episode 를 다시 녹화.
- **`ESC`**: 전체 세션 중단. 이미 저장된 episode 는 보존됨.

### 6-2. Ctrl+C 의 함정

Ctrl+C 는 프로세스 강제 종료입니다.

- **현재 녹화 중이던 episode 는 디스크에 안 쓰이고 날아갑니다.**
- 이미 `→` 로 저장을 찍은 이전 episode 는 남습니다.
- 한 번도 `→` 를 안 눌렀다면 `data/`, `videos/` 는 비어 있는 상태입니다.

종료는 가능하면 `→` (1개 저장) 또는 `ESC` (세션 종료) 로 하세요.

저장 여부 확인:

```bash
ls ~/.cache/huggingface/lerobot/${DATASET_REPO_ID}/data/chunk-000/ 2>/dev/null
ls ~/.cache/huggingface/lerobot/${DATASET_REPO_ID}/videos/chunk-000/observation.images.front/ 2>/dev/null
```

비어 있으면 실제로 저장된 episode 가 없는 것.

### 6-3. 같은 이름으로 다시 시작하고 싶을 때 (테스트용)

LeRobot 은 같은 `DATASET_REPO_ID` 에 대해 폴더가 이미 있으면 `FileExistsError` 를 냅니다. 매번 이름을 바꾸지 않고 같은 이름을 재사용하려면:

```bash
RECORD_CLEAN=true ./scripts/lerobot/record_pen.sh
```

`RECORD_CLEAN=true` 는 실행 전에 기존 `~/.cache/huggingface/lerobot/<DATASET_REPO_ID>` 폴더를 **그대로 삭제**합니다.

**경고**: 실제 수집 중인 데이터셋에는 절대 쓰지 마세요. 누적된 episode 전부 날아갑니다. **테스트 전용** 옵션입니다.

### 6-4. 이어붙이기 (누적 수집)

한 번에 50개 다 못 채우거나 날짜를 나눠서 수집하고 싶을 때는 `RESUME` 을 씁니다.

```bash
# 1차 세션: 새 데이터셋 생성
./scripts/lerobot/record_pen.sh

# 2차 세션: 같은 DATASET_REPO_ID 에 이어붙이기
RESUME=true ./scripts/lerobot/record_pen.sh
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
./scripts/lerobot/replay_pen.sh 0
```

다른 episode 재생:

```bash
./scripts/lerobot/replay_pen.sh 3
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
