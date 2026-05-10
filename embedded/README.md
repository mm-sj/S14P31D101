# 임베디드 워크스페이스

이 디렉터리는 임베디드 파트가 직접 관리하는 실행 레이어입니다.

- 프로젝트 코드, 스크립트, 설정, 공용 calibration은 여기 둡니다.
- LeRobot 자체는 이 저장소에 복사하지 않고 외부 의존성으로 둡니다.
- raw data, rosbag, checkpoint, 개인용 calibration 값은 git에 올리지 않습니다.
- 팀원이 따라야 하는 최소 설치/실행 흐름은 이 README와 `scripts/` 아래 스크립트에 유지합니다.

## 기준 환경

- 타깃 장비: Jetson Orin Nano
- 장비 기준 OS: Ubuntu 22.04 (`jammy`)
- ROS 기준: ROS 2 Humble
- 팀 표준 Python: 3.10

이 저장소의 임베디드 환경은 Jetson Orin Nano 실장비 기준으로 맞춥니다.

- 장비 쪽 OS가 Ubuntu 22.04 축이기 때문에 개발 환경도 22.04를 기준으로 맞춥니다.
- ROS는 Ubuntu 22.04와 가장 자연스럽게 맞는 Humble을 사용합니다.
- Python도 Ubuntu 22.04 기본축인 3.10을 기준으로 관리합니다.

즉 `24.04 + Jazzy`에서 `22.04 + Humble`로 바꾸는 이유는 단순한 ROS 변경이 아니라, 실장비 환경 정렬입니다.

## 폴더 구조

```text
embedded/
  src/embedded/
    lerobot_bridge/
    ros2_bridge/
    teleop/
  scripts/
    lerobot/
  config/
    lerobot/
    robots/
    cameras/
  calibration/
    lerobot/
      shared/
      local/
  ros2_ws/
    src/
```

LeRobot 실행 경로는 아래 한 벌만 사용합니다.

- 실행 스크립트: `./scripts/lerobot/10_run_teleop.sh`
- 하드웨어 점검: `./scripts/lerobot/00_check_hw.sh`
- 설정 파일: `config/lerobot/teleop.env`
- calibration: `calibration/lerobot/shared/`

`scripts/lerobot/` 는 아래 규칙으로 정리합니다.

- top-level 숫자 스크립트: 사람이 직접 실행하는 진입점
- `checks/`: `00_check_hw.sh` 가 내부 호출하는 세부 점검 단계
- `calibration/internal/`: rest pose / calibration 내부 구현
- `relay/`: 카메라 스트림 publisher
- `diagnostics/`: preview, raw motor 진단, stream wait
- `recovery/`: 토크 해제, ID 재등록, 그리퍼 복구 같은 수동 복구 도구
- `lib/`, `runtime/`: 공통 shell 함수와 파이썬 래퍼

주요 진입점 번호는 아래처럼 구분합니다.

- `00`: 하드웨어 점검
- `01`: 개별 진단
- `10`: teleop / rest
- `20`: record
- `30`: train / replay
- `40`: calibration
- `90`: recovery

## 팀 기본 흐름

1. Python 3.10 확인

   ```bash
   python3 --version
   ```

2. Python 의존성 동기화

   ```bash
   ./scripts/bootstrap.sh
   ```

   lockfile 기준 그대로 설치해야 할 때는 아래 명령과 동일합니다.

   ```bash
   uv sync --locked
   ```

   이 단계는 `lerobot[feetech]` 와 `feetech-servo-sdk` (`scservo_sdk`) 까지 함께 설치하는 기준입니다.

3. ROS2 Humble 설치

   ```bash
   ./scripts/install_ros2_humble.sh
   ```

4. ROS2와 장치 상태 점검

   ```bash
   ./scripts/check_ros2.sh
   ./scripts/lerobot/00_check_hw.sh
   ```

5. teleop 설정 파일 복사 후 실행

   ```bash
   cp config/lerobot/teleop.env.example config/lerobot/teleop.env
   ./scripts/lerobot/10_run_teleop.sh
   ```

   `teleop.env.example` 의 `/dev/ttyACM0`, `/dev/ttyACM1` 는 예시값입니다.
   반드시 `./scripts/lerobot/00_check_hw.sh` 로 실제 리더/팔로워 포트를 확인한 뒤 수정하세요.

6. `ros2_ws/src` 아래에 ROS2 패키지가 생기면 오버레이 워크스페이스 빌드

   ```bash
   ./scripts/build_ros2_ws.sh
   source ./scripts/source_ros2.sh
   ```

## 빠른 점검 명령

처음 세팅할 때 아래 순서대로 확인하면 됩니다.

```bash
lsb_release -a
python3 --version
source /opt/ros/humble/setup.bash
ros2 doctor
./scripts/check_ros2.sh
./scripts/lerobot/00_check_hw.sh
```

## 지원 환경

- 팀 표준 환경: Ubuntu 22.04 (`jammy`) 네이티브
- 코드 작업용으로 추가 지원: WSL2 Ubuntu 22.04
- 팀 표준으로 지원하지 않는 경로: Windows native ROS2 설치

Windows 환경이라면 먼저 WSL 버전을 확인합니다.

```bash
wsl -l -v
```

WSL2 Ubuntu 22.04라면 이 저장소의 설치 흐름을 네이티브 Ubuntu와 거의 동일하게 따라갈 수 있습니다.

다만 실제 로봇팔/카메라 연결은 차이가 있습니다.

- 가장 권장되는 방식은 네이티브 Ubuntu입니다.
- WSL2도 가능은 하지만 `usbipd-win` 같은 방식으로 USB 장치를 WSL 안에 붙여야 합니다.
- 시리얼 장치와 카메라 연결은 네이티브 Ubuntu보다 추가 설정이 들어갈 수 있습니다.

## Python 및 의존성 주의사항

- 임베디드 기준 Python은 3.10입니다.
- `embedded/pyproject.toml` 도 3.10 기준을 허용하도록 맞춰져 있습니다.
- `embedded/uv.lock` 은 22.04 / Python 3.10 환경에서 다시 생성해야 최종적으로 일관성이 맞습니다.
- 팀 공용 환경과 CI/Jenkins 에서는 lockfile 재해석을 피하기 위해 `uv sync --locked` 를 사용합니다.

특히 Jetson `aarch64` 에서는 아래 패키지가 설치 단계에서 추가 검증이 필요할 수 있습니다.

- `mediapipe`
- `open3d`
- `opencv-python`
- `pyrealsense2`

즉 ROS 2 Humble 설치만 끝내도 모든 Python 의존성이 바로 보장되는 것은 아닙니다. 실제 Jetson 장비에서 `uv sync` 까지 확인해야 합니다.

## 참고

- `scripts/lerobot/`, `config/lerobot/`, `calibration/lerobot/` 아래에 LeRobot 운영 자산을 모읍니다.
- `calibration/lerobot/shared/` 는 팀 공용으로 확정된 값을 둡니다. **LeRobot 공식 default 위치(`~/.cache/huggingface/lerobot/calibration/`)와 다르므로** 자세한 규약은 [`calibration/lerobot/README.md`](calibration/lerobot/README.md) 참조.
- `calibration/lerobot/local/` 는 개인/임시 장비 값을 두는 곳이며 git 추적에서 제외됩니다.
- `ros2_ws/` 는 팀이 커밋하는 오버레이 워크스페이스 루트이고, 기본적으로 `src/`만 추적합니다.
- `install_ros2_humble.sh` 는 Ubuntu 22.04 (`jammy`) + ROS2 Humble 기준으로 작성되어 있습니다.
- 예전 `install_ros2_jazzy.sh` 는 호환용 래퍼로만 남겨 두었고, 새 설치 기준은 `install_ros2_humble.sh` 입니다.
- LeRobot 연결/teleop 절차는 `docs/10_LeRobot_브링업.md` 를 먼저 보면 됩니다.
