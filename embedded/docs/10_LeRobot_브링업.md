# LeRobot Bring-up

이 문서는 팀원이 처음부터 SO-101 리더/팔로워를 연결해서 teleoperation까지 가는 최소 절차를 정리한 문서입니다.

## 기준 경로

- 실행 스크립트: `embedded/scripts/lerobot/`
- 설정 파일: `embedded/config/lerobot/`
- calibration: `embedded/calibration/lerobot/`

이 문서 기준으로 LeRobot 실행 경로는 위 세 군데만 사용합니다.
예전 `scripts/run_teleop.sh`, `config/teleop/` 경로는 더 이상 쓰지 않습니다.

## 사전 조건

1. `./scripts/bootstrap.sh`
2. `./scripts/install_ros2_humble.sh`
3. `sudo usermod -aG dialout,video $USER`
4. 로그아웃 후 재로그인 또는 재부팅

`./scripts/bootstrap.sh` 는 `uv sync --locked` 를 실행하며, SO-101 teleop에 필요한
`lerobot[feetech]` 와 `feetech-servo-sdk` (`scservo_sdk`) 까지 설치하는 것을 전제로 합니다.

## 1. 장치 확인

```bash
cd "$(git rev-parse --show-toplevel)/embedded"
./scripts/lerobot/00_check_hw.sh
```

- `00_check_hw.sh` 로 먼저 안정 심링크(`/dev/so101_*`)가 정상 생성되는지 확인합니다.
- 카메라 없이 teleop만 먼저 검증해도 됩니다.
- 기본 운영은 `/dev/so101_left`, `/dev/so101_right`, `/dev/so101_leader_left`, `/dev/so101_leader_right` 를 씁니다.
- 이 안정 심링크가 안 보일 때만 임시로 `ttyACM*` 또는 `/dev/serial/by-id/` 경로를 직접 쓰는 것을 고려합니다.
- 필요하면 아래 보조 명령으로 현재 생성 상태를 확인할 수 있습니다.

```bash
ls -l /dev/so101_*
ls -l /dev/serial/by-id/
uv run lerobot-find-port
```

## 2. 설정 파일 준비

```bash
cp config/lerobot/teleop.env.example config/lerobot/teleop.env
```

`config/lerobot/teleop.env` 에서 아래 항목을 실제 장비에 맞게 수정합니다.

- `ARM_SIDES`
- `ARM_LEFT_ROBOT_PORT`
- `ARM_LEFT_TELEOP_PORT`
- `ARM_LEFT_ROBOT_ID=left`
- `ARM_LEFT_TELEOP_ID=leader_left`
- `ARM_RIGHT_ROBOT_PORT`
- `ARM_RIGHT_TELEOP_PORT`
- `ARM_RIGHT_ROBOT_ID=right`
- `ARM_RIGHT_TELEOP_ID=leader_right`

공용 calibration 파일은 아래 네 개를 canonical로 사용합니다.

- `calibration/lerobot/shared/robots/so_follower/left.json`
- `calibration/lerobot/shared/robots/so_follower/right.json`
- `calibration/lerobot/shared/teleoperators/so_leader/leader_left.json`
- `calibration/lerobot/shared/teleoperators/so_leader/leader_right.json`

`teleop.env.example` 에 적힌 포트 값은 예시일 뿐입니다.
반드시 `00_check_hw.sh` 로 실제 포트를 확인한 뒤 수정하세요.

### wrist 카메라 by-path (호스트별, 2026-05-07~)

wrist 카메라 USB by-path 는 머신마다 다르므로 별도 git-ignored 파일에 모은다 (`config/lerobot/host.local.env`). 노트북·Jetson 등 환경 옮길 때마다 이 파일 한 곳만 갱신하면 record/eval/teleop 가 자동으로 새 by-path 를 따른다.

```bash
cp config/lerobot/host.local.env.example config/lerobot/host.local.env
# host.local.env 안의 HOST_WRIST_LEFT_DEVICE / HOST_WRIST_RIGHT_DEVICE 두 줄을
# 본인 머신 by-path 로 채운다 (00_check_hw.sh 의 wrist 영상 식별 결과 사용).
```

자세한 절차/배경은 [docs/21_LeRobot_host_local_env.md](./21_LeRobot_host_local_env.md) 참조.

## 3. calibration 재사용

`./scripts/lerobot/10_run_teleop.sh` 는 기본적으로 `embedded/calibration/lerobot/shared` 를 `HF_LEROBOT_CALIBRATION` 경로로 사용합니다.

즉 아래 조건이 맞으면 재캘리브레이션 없이 기존 JSON을 그대로 재사용할 수 있습니다.

- 같은 리더/팔로워 장비를 사용
- 모터 ID 등록이 이미 끝나 있음
- `ARM_LEFT/RIGHT_*_ID` 값이 calibration 파일명과 일치

현재 shared calibration(`left/right.json`, `leader_left/right.json`)은 팀 공용으로 맞춰 둔 left/right 팔 기준입니다.
즉 같은 공용 팔을 다시 연결하는 경우에는 재사용해도 되지만, 다른 물리 장비를 쓰는 경우에는 본인 장비 기준으로
ID를 다시 잡고 재캘리브레이션하는 것이 안전합니다.

다른 calibration 세트를 쓰고 싶으면 `config/lerobot/teleop.env` 에서 `HF_LEROBOT_CALIBRATION` 을 직접 지정하면 됩니다.

## 4. teleoperation 실행

```bash
./scripts/lerobot/10_run_teleop.sh
```

실행 중 calibration 관련 안내가 나오면:

- 기존 파일을 그대로 쓰려면 `Enter`
- 새로 calibration 하려면 `c`

## 5. 문제 생길 때

- `Permission denied` : `dialout` 그룹/재로그인 확인
- `Port not found` : `ttyACM` 번호 재확인
- 팔이 크게 튐 : calibration 불일치 가능성, 그때만 `lerobot-calibrate` 재실행
- `ModuleNotFoundError` : `./scripts/bootstrap.sh` 재실행

## 6. 재캘리브레이션이 필요한 경우만

```bash
./scripts/lerobot/40_calibrate_side.sh --side left --both
./scripts/lerobot/40_calibrate_side.sh --side right --both
```

이건 아래 상황에서만 다시 합니다.

- 모터나 컨트롤러를 교체함
- 다른 팔을 연결함
- 기존 calibration 파일이 현재 장비와 다름
