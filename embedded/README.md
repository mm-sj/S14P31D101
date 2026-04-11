# 임베디드 워크스페이스

이 디렉터리는 임베디드 파트가 직접 관리하는 실행 레이어입니다.

- 프로젝트 코드, 스크립트, 설정, 공용 calibration은 여기 둡니다.
- LeRobot 자체는 이 저장소에 복사하지 않고 외부 의존성으로 둡니다.
- raw data, rosbag, checkpoint, 개인용 calibration 값은 git에 올리지 않습니다.
- 팀원이 따라야 하는 최소 설치/실행 흐름은 이 README와 `scripts/` 아래 스크립트에 유지합니다.

## 폴더 구조

```text
embedded/
  src/embedded/
    lerobot_bridge/
    ros2_bridge/
    teleop/
  scripts/
  config/
    robots/
    cameras/
    teleop/
  calibration/
    shared/
    local/
  ros2_ws/
    src/
```

## 팀 기본 흐름

1. Python 의존성 동기화

   ```bash
   ./scripts/bootstrap.sh
   ```

2. ROS2 Jazzy 설치

   ```bash
   ./scripts/install_ros2_jazzy.sh
   ```

3. ROS2와 장치 상태 점검

   ```bash
   ./scripts/check_ros2.sh
   ./scripts/check_hw.sh
   ```

4. teleop 설정 파일 복사 후 실행

   ```bash
   cp config/teleop/teleop.env.example config/teleop/teleop.env
   ./scripts/run_teleop.sh
   ```

5. `ros2_ws/src` 아래에 ROS2 패키지가 생기면 오버레이 워크스페이스 빌드

   ```bash
   ./scripts/build_ros2_ws.sh
   source ./scripts/source_ros2.sh
   ```

## 지원 환경

- 팀 표준 환경: Ubuntu 24.04 (`noble`) 네이티브
- 코드 작업용으로 추가 지원: WSL2 Ubuntu 24.04
- 팀 표준으로 지원하지 않는 경로: Windows native ROS2 설치

Windows 환경이라면 먼저 WSL 버전을 확인합니다.

```bash
wsl -l -v
```

WSL2 Ubuntu 24.04라면 이 저장소의 설치 흐름을 네이티브 Ubuntu와 거의 동일하게 따라갈 수 있습니다.

다만 실제 로봇팔/카메라 연결은 차이가 있습니다.

- 가장 권장되는 방식은 네이티브 Ubuntu입니다.
- WSL2도 가능은 하지만 `usbipd-win` 같은 방식으로 USB 장치를 WSL 안에 붙여야 합니다.
- 시리얼 장치와 카메라 연결은 네이티브 Ubuntu보다 추가 설정이 들어갈 수 있습니다.

## 참고

- `calibration/shared/` 는 팀 공용으로 확정된 값을 둡니다.
- `calibration/local/` 는 개인/임시 장비 값을 두는 곳이며 git 추적에서 제외됩니다.
- `ros2_ws/` 는 팀이 커밋하는 오버레이 워크스페이스 루트이고, 기본적으로 `src/`만 추적합니다.
- `install_ros2_jazzy.sh` 는 Ubuntu 24.04 (`noble`) + ROS2 Jazzy 기준으로 작성되어 있습니다.
