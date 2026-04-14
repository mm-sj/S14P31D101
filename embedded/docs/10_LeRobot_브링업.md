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
4. 로그아웃 후 재로그인

## 1. 장치 확인

```bash
cd /home/gunho/project/em/embedded
./scripts/lerobot/check_hw.sh
ls -l /dev/ttyACM*
uv run lerobot-find-port
```

- 리더와 팔로워가 각각 어느 `ttyACM`인지 확인합니다.
- 카메라 없이 teleop만 먼저 검증해도 됩니다.

## 2. 설정 파일 준비

```bash
cp config/lerobot/teleop.env.example config/lerobot/teleop.env
```

`config/lerobot/teleop.env` 에서 아래 항목을 실제 장비에 맞게 수정합니다.

- `ROBOT_PORT`
- `TELEOP_PORT`
- `ROBOT_ID`
- `TELEOP_ID`

기본 공용 calibration 파일은 아래 두 개를 기준으로 둡니다.

- `calibration/lerobot/shared/robots/so_follower/my_follower.json`
- `calibration/lerobot/shared/teleoperators/so_leader/my_leader.json`

따라서 기본 ID도 아래처럼 맞추는 것이 안전합니다.

```bash
ROBOT_ID=my_follower
TELEOP_ID=my_leader
```

## 3. calibration 재사용

`./scripts/lerobot/run_teleop.sh` 는 기본적으로 `embedded/calibration/lerobot/shared` 를 `HF_LEROBOT_CALIBRATION` 경로로 사용합니다.

즉 아래 조건이 맞으면 재캘리브레이션 없이 기존 JSON을 그대로 재사용할 수 있습니다.

- 같은 리더/팔로워 장비를 사용
- 모터 ID 등록이 이미 끝나 있음
- `ROBOT_ID`, `TELEOP_ID` 가 calibration 파일명과 일치

다른 calibration 세트를 쓰고 싶으면 `config/lerobot/teleop.env` 에서 `HF_LEROBOT_CALIBRATION` 을 직접 지정하면 됩니다.

## 4. teleoperation 실행

```bash
./scripts/lerobot/run_teleop.sh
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
uv run lerobot-calibrate --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=my_follower
uv run lerobot-calibrate --teleop.type=so101_leader --teleop.port=/dev/ttyACM1 --teleop.id=my_leader
```

이건 아래 상황에서만 다시 합니다.

- 모터나 컨트롤러를 교체함
- 다른 팔을 연결함
- 기존 calibration 파일이 현재 장비와 다름
