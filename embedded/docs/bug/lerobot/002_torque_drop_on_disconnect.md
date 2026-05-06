# 002 — record/teleop 종료 시 팔이 추락하거나 벌떡 움직임

← [AGENTS.md](./AGENTS.md)

## 증상

1. **팔 추락**: record 에피소드 전환(→/← 키) 또는 teleop 종료 시 팔의 토크가 꺼지면서 쿵 떨어짐
2. **벌떡 움직임**: teleop/record 시작 시 `connect()` → `configure()`에서 토크가 잠깐 꺼졌다 켜지면서 팔이 이전 위치로 벌떡 스냅

## 재현 조건

- record(20_record_pen.sh) 에피소드 저장/폐기 시 (→/← 키)
- `00_check_hw.sh` teleop 확인에서 side 전환 시
- teleop 종료 시
- teleop/record 프로세스 시작 시 (벌떡)

## 근본 원인

### 원인 1 — disconnect 시 토크 해제

LeRobot의 `SOFollowerConfig.disable_torque_on_disconnect = True` (기본값)에 의해,
`disconnect()` 호출 시 모든 모터의 토크가 꺼짐 → 팔 추락.

### 원인 2 — enable_torque 시 Goal ≠ Present (벌떡)

STS3215 모터에는 **Goal_Position**(목표 위치)과 **Present_Position**(현재 위치) 두 값이 있다.
토크가 켜지면 모터는 Goal_Position으로 이동하려 한다.

`configure()`는 `torque_disabled()` 컨텍스트에서 토크를 잠깐 끄고 다시 켜는데:
1. 토크 OFF → 중력으로 팔이 살짝 처짐 (Present 변경)
2. 토크 ON → Goal은 옛날 값 그대로 → 그 위치로 벌떡 스냅

### 원인 3 — CRC 노이즈에 즉사

`enable_torque()`의 Lock 레지스터 write가 `num_retry=0`이라서
Feetech 버스의 일시적 CRC 에러 1회에 프로세스가 즉사.

### 원인 4 — teleop.env 하드코딩

`teleop.env`에 `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT=true`가 하드코딩되어 있어서
shell script의 기본값 변경이 source 시 덮어씌워짐.

## 영향 범위

- `scripts/lerobot/runtime/record_with_safety.py`
- `scripts/lerobot/runtime/teleoperate_with_zmq.py`
- `scripts/lerobot/10_run_teleop.sh`
- `scripts/lerobot/checks/06_check_teleop.sh`
- `scripts/lerobot/00_check_hw.sh`
- `config/lerobot/teleop.env`

## 시도 로그

### 시도 A — disconnect 시 토크 유지 + shell 기본값 반전 (⚠️ 부분 실패)
- **날짜**: 2026-04-30
- **변경**:
  1. `record_with_safety.py`, `teleoperate_with_zmq.py`에 `SOFollower.connect()` monkey-patch
     → `config.disable_torque_on_disconnect = False` 설정 (단, connect 이후에 설정)
  2. `10_run_teleop.sh` 자동 토크 해제 기본값 false로 변경
  3. `06_check_teleop.sh` 토크 해제 기본값 false로 변경
  4. `00_check_hw.sh` 마지막 토크 해제 프롬프트 기본 `[y/N]`으로 변경
- **결과**: 3가지 문제 발견
  1. `teleop.env`에 `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT=true` 하드코딩 → source 후 덮어씌움
  2. `patched_connect`에서 config 설정을 `original_connect()` 이후에 함 → connect 크래시 시 미적용
  3. `enable_torque()` Lock write에 retry=0 → CRC 1회 실패에 즉사

### 시도 B — env 파일 + patch 순서 + torque retry (⚠️ 부분 성공)
- **날짜**: 2026-04-30
- **변경**:
  1. `teleop.env`의 `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT` → `false`
  2. `patched_connect()`에서 config 설정을 `original_connect()` **이전**으로 이동
  3. `teleoperate_with_zmq.py`에 `_patch_feetech_torque_retry()` 추가 (기본 retry=3)
- **결과**: 토크 해제와 CRC 크래시는 해결. **벌떡 현상은 여전히 발생** — enable_torque 시 Goal≠Present 문제 미해결

### 시도 C — Goal_Position = Present_Position 동기화 (✅ 성공)
- **날짜**: 2026-04-30
- **변경**:
  1. `teleoperate_with_zmq.py`의 `patched_enable_torque()` 안에 Goal sync 추가
  2. `record_with_safety.py`에 `apply_goal_sync_on_enable_torque_patch()` 추가
  3. 양쪽 모두 `enable_torque()` 호출 직전에 `Present_Position`을 읽어서 `Goal_Position`에 써줌
- **결과**: 토크 재활성화 시 모터가 현재 위치를 유지. 팔 추락 및 벌떡 현상 모두 해결 확인.

## 검증 체크리스트

- [x] record 세션에서 → 키로 에피소드 저장 후 팔이 떨어지지 않음
- [x] record 세션에서 ← 키로 에피소드 폐기 후 팔이 떨어지지 않음
- [x] teleop 종료 후 팔이 떨어지지 않음
- [x] `00_check_hw.sh` 전 과정에서 팔이 벌떡 움직이지 않음 (2026-04-30 확인)
- [x] `SO101_KEEP_TORQUE_ON_DISCONNECT=false`로 기존 동작 복원 가능

## 제어 환경변수

| 환경변수 | 기본값 | 설명 |
|----------|--------|------|
| `SO101_KEEP_TORQUE_ON_DISCONNECT` | `true` | `false`면 기존 동작(disconnect 시 토크 해제) 복원 |
| `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT` | `false` | `true`면 teleop 종료 시 자동 토크 해제 |
| `SO_FEETECH_DEFAULT_SYNC_RETRY` | `3` | enable/disable_torque 등의 CRC 에러 재시도 횟수 |

명시적 토크 해제: `./scripts/lerobot/90_release_all_torque.sh`

## 관련 파일

- `scripts/lerobot/runtime/record_with_safety.py` — `apply_keep_torque_on_disconnect_patch()`, `apply_goal_sync_on_enable_torque_patch()`
- `scripts/lerobot/runtime/teleoperate_with_zmq.py` — `_apply_keep_torque_on_disconnect_patch()`, `_patch_feetech_torque_retry()`
- `scripts/lerobot/10_run_teleop.sh` — `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT` 기본값
- `scripts/lerobot/checks/06_check_teleop.sh` — `TELEOP_CHECK_RELEASE_TORQUE_ON_EXIT` 기본값
- `scripts/lerobot/00_check_hw.sh` — `run_release_torque()` 프롬프트
- `config/lerobot/teleop.env` — `TELEOP_AUTO_RELEASE_TORQUE_ON_EXIT=false`
- 외부: `.venv/.../lerobot/robots/so_follower/so_follower.py` — `configure()`, `disconnect()`
- 외부: `.venv/.../lerobot/motors/feetech/feetech.py` — `enable_torque()`, `disable_torque()`
ㅂ