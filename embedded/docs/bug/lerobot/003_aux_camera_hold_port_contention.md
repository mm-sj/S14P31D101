# 003 — 보조 카메라 팔 hold 프로세스가 오른쪽 follower 포트를 계속 점유

← [AGENTS.md](./AGENTS.md)

작성시간: 2026-04-30T20:55:27+09:00
상태: 해결

## 증상

- `desk_clear_keys_left_v5` record 세션 실패 직후 다음 에러가 출력됨.

```text
ConnectionError: Failed to write 'Torque_Enable' on id_=2 with '1' after 1 tries.
[TxRxResult] Incorrect status packet!
```

- 사용자가 오른쪽 follower 팔이 보조 카메라 자세로 벌떡 서 있는 것을 확인함.
- `02_check_port_owner`에서 `/dev/ttyACM3`를 `python3` 프로세스가 점유 중인 것이 확인됨.

```text
COMMAND    PID  USER   FD   TYPE DEVICE SIZE/OFF NODE NAME
python3 150929 gunho    3u   CHR  166,3      0t0 3373 /dev/ttyACM3
```

- `/dev/so101_right`는 `/dev/ttyACM3`로 연결되어 있었음.

```text
/dev/so101_right -> ttyACM3
```

- 점유 프로세스의 command line은 오른쪽 follower 보조 카메라 hold였음.

```text
/home/gunho/project/em/embedded/.venv/bin/python3 \
  scripts/lerobot/calibration/internal/goto_follower_pose.py \
  --pose /home/gunho/project/em/embedded/config/lerobot/follower_right_camera_aux_pose.json \
  --hold
```

## 재현 조건

1. `config/lerobot/record.env`에서 왼팔 record를 실행한다.

```text
ARM_SIDE=left
AUX_CAMERA_ARM_ENABLE=auto
AUX_CAMERA_ARM_SIDE=opposite
AUX_CAMERA_ARM_HOLD=true
```

2. `scripts/lerobot/20_record_pen.sh`가 `setup_aux_camera_arm`에서 오른쪽 follower를 camera_aux 자세로 이동한다.
3. `AUX_CAMERA_ARM_HOLD=true`라서 `goto_follower_pose.py --hold`가 background로 계속 실행된다.
4. 오른쪽 follower 포트(`/dev/so101_right` → `/dev/ttyACM3`)가 record 세션 동안 계속 점유된다.
5. 오른쪽 follower의 `shoulder_lift(id=2)` torque enable 또는 hold/park 과정에서 통신 실패가 나면 세션 실패로 이어진다.

## 근본 원인

`AUX_CAMERA_ARM_HOLD=true`는 두 가지 의미를 동시에 갖고 있었다.

1. 보조 카메라 팔을 camera_aux 자세로 유지한다.
2. `goto_follower_pose.py --hold` 프로세스를 record 내내 살려 두어 오른쪽 follower serial port를 계속 점유한다.

이 구조에서는 왼팔 record 자체는 `/dev/so101_left`, `/dev/so101_leader_left`를 사용하므로 오른쪽 포트 점유가 직접 충돌하지는 않는다. 하지만 오른쪽 보조 카메라 팔 프로세스가 계속 살아 있으면서 `Goal_Position`을 반복 write하고, 종료/park/재시작 흐름에서 같은 오른쪽 follower 포트를 다시 열어야 한다. 이때 Feetech bus가 일시적으로 깨지거나 `shoulder_lift(id=2)` 응답이 불안정하면 `Torque_Enable` write 실패가 record 세션 실패로 드러난다.

추가로, `goto_follower_pose.py`는 단독 실행 시 `HF_LEROBOT_CALIBRATION`을 설정하기 전에 LeRobot의 `SOFollower` 클래스를 import하고 있었다. record script는 `HF_LEROBOT_CALIBRATION`을 먼저 export하므로 보통 가려지지만, 단독 테스트에서는 calibration이 등록되지 않아 `Present_Position` normalized read가 실패했다.

## 영향 범위

- 직접 영향:
  - `scripts/lerobot/20_record_pen.sh`
  - `scripts/lerobot/calibration/internal/goto_follower_pose.py`
  - `config/lerobot/record.env`
- 조건부 영향:
  - 왼팔 record 중 오른쪽 follower를 보조 카메라 팔로 사용하는 세션
  - `AUX_CAMERA_ARM_ENABLE=auto`, `ARM_SIDE=left`, `AUX_CAMERA_ARM_SIDE=opposite`
- 모터 관점:
  - `id_=2`는 `shoulder_lift` 모터
  - 이번 확인에서는 `/dev/so101_right -> ttyACM3`였으므로 오른쪽 follower `shoulder_lift(id=2)`가 문제 모터로 식별됨

## 임시 회피

- 보조 카메라 팔을 쓰지 않고 왼팔 record를 진행한다.

```bash
AUX_CAMERA_ARM_ENABLE=false ARM_SIDE=left ./scripts/lerobot/20_record_pen.sh
```

- 이미 stale hold 프로세스가 남아 있으면 일반 종료 신호로 먼저 정리한다.

```bash
kill <PID>
lsof /dev/so101_right /dev/ttyACM3
```

- 오른쪽 follower를 rest로 돌린다.

```bash
./scripts/lerobot/14_rest_test.sh --side right park
```

## 영구 해결안

### Step 1 — 적용 완료

`goto_follower_pose.py`에 `--keep-torque-on-exit` 옵션을 추가했다.

- 이동 완료 후 `Goal_Position = Present_Position`으로 동기화한다.
- torque는 끄지 않는다.
- `SOFollower.config.disable_torque_on_disconnect = False`로 설정해서 `disconnect()`가 torque를 끄지 않게 한다.
- 프로세스는 종료되어 serial port를 해제한다.

### Step 2 — 적용 완료

`20_record_pen.sh`에서 `AUX_CAMERA_ARM_HOLD=false`일 때 다음 방식으로 동작하게 했다.

- 오른쪽 follower를 camera_aux 자세로 foreground 이동한다.
- `--keep-torque-on-exit`로 torque는 유지한다.
- background hold 프로세스를 남기지 않는다.
- 따라서 `/dev/so101_right` 포트가 record 내내 점유되지 않는다.

### Step 3 — 적용 완료

`config/lerobot/record.env`의 기본값을 아래처럼 바꿨다.

```text
AUX_CAMERA_ARM_HOLD=false
```

주석도 추가했다.

```text
true면 aux follower port를 record 내내 점유한다.
false면 camera_aux 자세로 이동 후 torque는 유지하고 port를 해제한다.
```

### Step 4 — 적용 완료

`goto_follower_pose.py`의 `HF_LEROBOT_CALIBRATION` 기본값 설정을 LeRobot import보다 먼저 수행하도록 import 순서를 조정했다. 이로써 단독 실행 테스트에서도 shared calibration이 등록된다.

## 시도 로그

### 시도 A — 기존 stale hold 프로세스 확인 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**: 없음. 사용자가 `ls -l`, `ps`, `/proc/<pid>/cmdline`으로 확인.
- **결과**: 성공 — `/dev/so101_right -> ttyACM3`, PID `150929`가 `goto_follower_pose.py --pose follower_right_camera_aux_pose.json --hold`로 오른쪽 follower 포트를 점유 중임을 확인.
- **교훈**: `id_=2`만으로는 팔을 특정할 수 없고, 포트 symlink와 PID command line을 같이 확인해야 한다.

### 시도 B — `--keep-torque-on-exit` 1차 테스트 (❌ 실패)
- **날짜**: 2026-04-30
- **변경 내용**: `goto_follower_pose.py`에 `--keep-torque-on-exit` 옵션을 추가하고 직접 실행.
- **결과**: 실패 — 단독 실행에서 `HF_LEROBOT_CALIBRATION` 설정이 LeRobot import보다 늦어 calibration이 등록되지 않았다.

```text
RuntimeError: FeetechMotorsBus(... Port: '/dev/so101_right' ...), has no calibration registered.
```

- **교훈**: record script 안에서만 환경이 맞는다고 내부 도구가 안전한 것은 아니다. calibration 경로 기본값은 LeRobot import 전에 설정해야 한다.

### 시도 C — calibration import 순서 수정 후 실제 오른쪽 follower 테스트 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**:
  - `goto_follower_pose.py`에서 `HF_LEROBOT_CALIBRATION` 기본값을 LeRobot import 전에 설정
  - 기존 stale hold 프로세스 `150929`를 `kill`로 정상 종료
  - 오른쪽 follower를 `--keep-torque-on-exit`로 camera_aux 이동
- **결과**: 성공 — 오른쪽 follower가 camera_aux 자세로 이동했고, torque 유지 메시지와 함께 프로세스가 종료됨.

```text
[goto_follower_pose] connecting follower(right) @ /dev/so101_right
[goto_follower_pose] 이동 시작 (3.0s)
[goto_follower_pose] 이동 완료
[goto_follower_pose] torque 유지, port 해제
```

- **검증**: 실행 후 `lsof /dev/so101_right /dev/ttyACM3` 결과가 비어 있어 오른쪽 follower 포트가 해제된 것을 확인.

### 시도 D — 정적 검증 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**: Python compile, shell syntax, help 출력 확인.
- **결과**: 성공.

```bash
.venv/bin/python -m py_compile scripts/lerobot/calibration/internal/goto_follower_pose.py
bash -n scripts/lerobot/20_record_pen.sh
.venv/bin/python scripts/lerobot/calibration/internal/goto_follower_pose.py --help
```

## 관련 파일/링크

- `scripts/lerobot/20_record_pen.sh`
  - `setup_aux_camera_arm`
  - `park_aux_camera_arm`
- `scripts/lerobot/calibration/internal/goto_follower_pose.py`
  - `--hold`
  - `--keep-torque-on-exit`
- `config/lerobot/record.env`
  - `AUX_CAMERA_ARM_ENABLE`
  - `AUX_CAMERA_ARM_SIDE`
  - `AUX_CAMERA_ARM_HOLD`
- `config/lerobot/follower_right_camera_aux_pose.json`
- `config/lerobot/follower_right_rest_pose.json`
- 관련 이전 문서:
  - [001_aux_camera_arm_snap_back.md](./001_aux_camera_arm_snap_back.md)
  - [002_torque_drop_on_disconnect.md](./002_torque_drop_on_disconnect.md)
