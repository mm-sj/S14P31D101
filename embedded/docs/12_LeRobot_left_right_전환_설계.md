# LeRobot left/right 전환 및 scripts 정리 설계

> 참고: 이 문서는 전환/재배치의 설계와 이력을 남기는 문서입니다. 현재 운영용 실행 경로와 번호 체계는 `embedded/README.md`, `docs/10_LeRobot_브링업.md`, `docs/11_LeRobot_볼펜_pick_place.md`를 기준으로 봅니다.

## 현재 상태

2026-04-21 기준으로 left/right 전환의 핵심 마이그레이션은 적용됐습니다.

- env canonical: `ARM_SIDES`, `ARM_LEFT_*`, `ARM_RIGHT_*`
- calibration canonical:
  - `left.json`
  - `right.json`
  - `leader_left.json`
  - `leader_right.json`
- 과거 잔재 `left_follower/right_follower`, `left_leader/right_leader` 는 제거됨
- legacy canonical이었던 `follower_1/2`, `leader_1/2`, `my_follower`, `my_leader` 도 shared calibration 기준으로 제거됨
- `calibrate_pair.sh` wrapper 제거
- `common_env.sh` 의 `ARM_COUNT`, `ARM_1_*`, `ARM_2_*` fallback 제거
- `embedded/calibration/lerobot/backups/` 는 운영 백업이므로 유지

즉 이 문서의 초반부는 "왜 전환이 필요했는가"를 설명하는 설계 기록이고,
현재 실제 운영 기준은 이미 left/right canonical 상태입니다.

## 배경

현재 LeRobot 운영 스크립트는 사람의 개념과 코드의 개념이 섞여 있습니다.

- 운영자/하드웨어 관점: `left`, `right`
- 런타임/env 관점: `pair 1`, `pair 2`
- calibration 파일 관점: `leader_1`, `leader_2`, `follower_1`, `follower_2`
- 일부 과거 잔재: `left_leader`, `right_leader`, `left_follower`, `right_follower`

이 상태에서는 다음 문제가 반복됩니다.

- 팀원이 `left/right`로 기억하는데 스크립트는 `1/2`를 물어봄
- env, calibration, 로그의 이름 체계가 달라 헷갈림
- `left/right` 파일과 `1/2` 파일이 동시에 존재해 실제 canonical 파일이 무엇인지 불명확함
- `scripts/lerobot` 내부 스크립트 목적이 섞여 있어 점검/캘리브레이션/카메라/학습 흐름 파악이 어려움

이 문서는 `pair 1/2` 체계를 버리고 `left/right`를 canonical naming으로 전환하는 설계와, 그에 맞춘 scripts 정리 방향을 정의합니다.

---

## 목표

### 1. 이름 체계 통일

모든 운영 경로를 아래 기준으로 통일합니다.

- follower arm: `left`, `right`
- leader arm: `left`, `right`
- env key: `ARM_LEFT_*`, `ARM_RIGHT_*`
- calibration id:
  - `left`
  - `right`
  - `leader_left`
  - `leader_right`
- calibration file:
  - `robots/so_follower/left.json`
  - `robots/so_follower/right.json`
  - `teleoperators/so_leader/leader_left.json`
  - `teleoperators/so_leader/leader_right.json`

### 2. 운영자 중심 UX

모든 점검/캘리브레이션/teleop 안내문은 숫자 pair 대신 side를 기준으로 설명합니다.

- `pair 1 teleop` → `left arm teleop`
- `pair 2 follower` → `right follower`
- `--pair 1` → `--side left`

### 3. scripts 구조 정리

스크립트의 실제 역할을 기준으로 분류합니다.

- 하드웨어 점검
- 캘리브레이션
- 카메라 relay/preview
- teleop/record/replay 운영
- 모터/그리퍼 복구
- 학습

단, 사용자 진입점이 자주 바뀌면 더 혼란스러우므로, 1차 정리에서는 **사용자 진입용 shell 이름은 최대한 유지**하고 내부 구현만 정리합니다.

---

## Canonical naming 제안

### env

기존:

```bash
ARM_COUNT=2
ARM_1_ROBOT_PORT=/dev/ttyACM0
ARM_1_TELEOP_PORT=/dev/ttyACM2
ARM_1_ROBOT_ID=follower_1
ARM_1_TELEOP_ID=leader_1
ARM_2_ROBOT_PORT=/dev/ttyACM1
ARM_2_TELEOP_PORT=/dev/ttyACM3
ARM_2_ROBOT_ID=follower_2
ARM_2_TELEOP_ID=leader_2
```

목표:

```bash
ARM_SIDES="left right"

ARM_LEFT_ROBOT_PORT=/dev/ttyACM0
ARM_LEFT_TELEOP_PORT=/dev/ttyACM2
ARM_LEFT_ROBOT_ID=left
ARM_LEFT_TELEOP_ID=leader_left

ARM_RIGHT_ROBOT_PORT=/dev/ttyACM1
ARM_RIGHT_TELEOP_PORT=/dev/ttyACM3
ARM_RIGHT_ROBOT_ID=right
ARM_RIGHT_TELEOP_ID=leader_right
```

카메라도 같은 규칙으로 맞춥니다.

```bash
ARM_LEFT_ROBOT_CAMERAS='...'
ARM_RIGHT_ROBOT_CAMERAS='...'
```

### runtime selector

기존:

- `PAIR_INDEX=1`
- `PAIR_INDEX=2`

목표:

- `ARM_SIDE=left`
- `ARM_SIDE=right`

### calibration canonical

기존 canonical:

- `follower_1.json`
- `follower_2.json`
- `leader_1.json`
- `leader_2.json`

목표 canonical:

- `left.json`
- `right.json`
- `leader_left.json`
- `leader_right.json`

`1/2`는 migration 동안만 호환용 alias로 유지하고, 최종적으로는 제거합니다.

단, **중간 상태가 깨지지 않도록** 먼저 새 이름 파일을 만들어 old/new가 함께 존재하는 기간을 둬야 합니다.

---

## 전환 원칙

### 원칙 1. 부분 전환 금지

아래 셋은 같이 바꿔야 합니다.

- env key
- runtime selector
- calibration id / file

예를 들어 env만 `LEFT/RIGHT`로 바꾸고 calibration은 `leader_1`을 계속 쓰면 운영자가 다시 혼란을 겪습니다.

실제로는 더 엄격하게 아래 순서를 지켜야 합니다.

1. 현재 canonical(`leader_1/2`, `follower_1/2`)을 기준으로 새 canonical(`leader_left/right`, `left/right`) 파일을 **복사 생성**
2. env와 런타임 스크립트를 새 이름으로 전환
3. 하드웨어 smoke test
4. old canonical 제거

즉, **calibration 복사 + env/런타임 전환은 하나의 atomic PR**로 보는 것이 안전합니다.

### 원칙 2. canonical은 하나만 유지

같은 팔에 대해 `leader_1.json`과 `leader_left.json`가 동시에 canonical처럼 존재하면 안 됩니다.

- 최종 canonical: `leader_left/right`, `left/right`
- `leader_1/2`, `follower_1/2`는 migration 이후 제거 또는 deprecated 처리
- `left_leader/right_leader`, `left_follower/right_follower`는 과거 네이밍 잔재로 보고 제거 대상으로 정리합니다.

### 원칙 3. 사용자 진입점은 단순하게

사용자는 여전히 아래처럼 짧게 실행할 수 있어야 합니다.

- `./scripts/lerobot/00_check_hw.sh`
- `./scripts/lerobot/10_run_teleop.sh`
- `./scripts/lerobot/40_calibrate_side.sh --side left --both`

내부적으로 하위 모듈을 호출하더라도 진입점은 유지하는 편이 좋습니다.

### 원칙 4. EEPROM / calibration 안전성 우선

이번 전환은 **이름 변경과 런타임 wiring 변경**이지, 재캘리브레이션 작업이 아닙니다.

- 이 작업 중에는 calibration을 다시 뜨지 않습니다.
- 기존 `range_min/range_max`가 잘못 재기록되면 그리퍼 EEPROM position limit 잠김 문제를 다시 만들 수 있습니다.
- 따라서 PR1에서는 **파일 복사/이름 전환만 수행**하고, calibration 값 자체는 재생성하지 않습니다.

### 원칙 5. 입력 정책 분리

- 인터랙티브 입력: `l/r/left/right` 허용
- CLI 인자: `--side left|right`만 허용

즉, 사용자가 직접 입력하는 스크립트는 편하게 받되, 자동화/스크립팅 경로는 풀 스펠링만 허용합니다.

---

## 영향 파일 목록

아래는 `pair 1/2` 전제를 직접 갖고 있는 주요 파일들입니다.

### 설정 파일

- `embedded/config/lerobot/teleop.env`
- `embedded/config/lerobot/teleop.env.example`

### teleop / 운영

- `embedded/scripts/lerobot/10_run_teleop.sh`
- `embedded/scripts/lerobot/11_run_teleop_left.sh`
- `embedded/scripts/lerobot/12_run_teleop_right.sh`
- `embedded/scripts/lerobot/90_release_all_torque.sh`

### 점검

- `embedded/scripts/lerobot/00_check_hw.sh`
- `embedded/scripts/lerobot/02_check_port_owner.sh`
- `embedded/scripts/lerobot/04_check_motors.sh`
- `embedded/scripts/lerobot/05_check_zmq_streams.sh`
- `embedded/scripts/lerobot/06_check_teleop.sh`
- `embedded/scripts/lerobot/01_check_gripper.sh`

### 캘리브레이션 / 그리퍼 설정

- `embedded/scripts/lerobot/40_calibrate_side.sh`
- `embedded/scripts/lerobot/calibration/internal/calibrate_arm.sh`
- `embedded/scripts/lerobot/recovery/set_gripper_direction.sh`

### calibration 파일

- `embedded/calibration/lerobot/shared/robots/so_follower/follower_1.json`
- `embedded/calibration/lerobot/shared/robots/so_follower/follower_2.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/leader_1.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/leader_2.json`
- `embedded/calibration/lerobot/shared/robots/so_follower/left.json`
- `embedded/calibration/lerobot/shared/robots/so_follower/right.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/leader_left.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/leader_right.json`
- `embedded/calibration/lerobot/shared/robots/so_follower/left_follower.json`
- `embedded/calibration/lerobot/shared/robots/so_follower/right_follower.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/left_leader.json`
- `embedded/calibration/lerobot/shared/teleoperators/so_leader/right_leader.json`

### migration/alias 잔재

- `embedded/scripts/lerobot/prepare_bimanual_calibration_aliases.sh`
- `embedded/scripts/lerobot/prepare_side_named_calibrations.sh`

### 명시적 비대상

- `embedded/calibration/lerobot/backups/`
  운영 백업 폴더이므로 이번 작업에서 건드리지 않습니다.

### 문서 / 안내문

- `embedded/README.md`
- `embedded/docs/10_LeRobot_브링업.md`
- 그 외 `pair`, `leader_1`, `follower_1`이 직접 서술된 운영 문서

---

## 파일별 변경 방향

### 1. `teleop.env(.example)`

변경:

- `ARM_COUNT` 제거
- `ARM_1_*`, `ARM_2_*` 제거
- `ARM_SIDES="left right"` 도입
- `ARM_LEFT_*`, `ARM_RIGHT_*` 도입

고려:

- side가 하나만 필요할 때도 `ARM_SIDES="left"`처럼 동작해야 함
- `ARM_LEFT_ROBOT_CAMERAS`, `ARM_RIGHT_ROBOT_CAMERAS`로 카메라 설정도 같이 바꾸는 편이 좋음

### 2. `10_run_teleop.sh`

변경:

- `PAIR_INDEX` → `ARM_SIDE`
- `pair_var()` → `side_var()`
- `ARM_COUNT` loop → `ARM_SIDES` loop
- fallback id `follower_${pair_num}` → `follower_${side}`

고려:

- 다중 arm 동시 실행 구조는 유지 가능
- 내부 루프만 숫자 기반에서 side 기반으로 바꾸면 됨
- `11_run_teleop_left.sh`, `12_run_teleop_right.sh`는 side wrapper로 유지 가능

### 3. `04_check_motors.sh`

변경:

- 사용자에게 `몇 번 pair` 대신 `left/right 중 어느 쪽인지`를 질문
- env 자동 반영 블록도 `ARM_LEFT_*`, `ARM_RIGHT_*`로 쓰기

고려:

- 인터랙티브 입력에 한해 `l/r/left/right` 모두 허용
- side당 robot/follower가 모두 입력되었을 때만 완성으로 판정

### 4. `40_calibrate_side.sh`

변경:

- 이름 자체를 `40_calibrate_side.sh`로 바꾸는 것이 더 적절
- 인자 `--pair` → `--side`
- env 참조도 `ARM_LEFT_*`, `ARM_RIGHT_*`

고려:

- 번호 없는 `calibrate_pair.sh` 호환 wrapper는 남기지 않고 문서/호출부를 갱신

### 5. `00_check_hw.sh`, `checks/06_check_teleop.sh`, `01_check_gripper.sh`, `recovery/set_gripper_direction.sh`

변경:

- `pair` 용어를 전부 `side`로 변경
- `all`은 `left right` 전체를 의미하게 유지

고려:

- 결과 로그 문구까지 같이 바꾸는 편이 좋음
- 예: `OK left/follower`, `FAIL right/both`

### 6. calibration files

변경:

- canonical을 `left/right`, `leader_left/right`로 전환

권장 절차:

1. 현재 실제로 쓰는 `leader_1/2`, `follower_1/2`를 기준으로 side 매핑 확정
2. 대응 side 이름으로 **복사**해 old/new가 함께 존재하는 상태를 먼저 만듦
3. env id를 `leader_left/right`, `left/right`로 변경
4. 실제 스크립트가 새 파일을 읽는지 확인
5. 기존 `1/2` 파일 제거 또는 deprecated

주의:

- PR1에서는 `rename`보다 `copy`가 안전합니다.
- `left_leader/right_leader`, `left_follower/right_follower`는 canonical로 승격하지 않고 제거합니다.

---

## Migration 단계 제안

### PR1. Atomic left/right 전환

목표:

- old/new calibration이 동시에 존재하는 안전한 상태에서 left/right runtime으로 전환

작업:

- `leader_1/2`, `follower_1/2`를 기준으로 `leader_left/right`, `left/right`를 생성
- `prepare_bimanual_calibration_aliases.sh`, `prepare_side_named_calibrations.sh` 제거
- `left_leader/right_leader`, `left_follower/right_follower` 제거
- `teleop.env`, `teleop.env.example`를 `ARM_LEFT_*`, `ARM_RIGHT_*` 구조로 전환
- `10_run_teleop.sh`, `00_check_hw.sh`, `checks/04_check_motors.sh`, `checks/05_check_zmq_streams.sh`, `checks/06_check_teleop.sh`, `01_check_gripper.sh`, `recovery/set_gripper_direction.sh`, `90_release_all_torque.sh`를 side 기준으로 전환
- `calibrate_pair.sh`를 `40_calibrate_side.sh`로 전환하고, 번호 없는 wrapper는 제거
- `11_run_teleop_left.sh`, `12_run_teleop_right.sh` 내부를 `ARM_SIDE` 기준으로 변경
- 하드웨어 smoke test 수행

비고:

- `teleoperate_with_zmq.py`는 pair/side naming과 무관하므로 이번 전환의 직접 영향 파일에서 제외합니다.

### PR2. Cleanup

목표:

- old canonical 및 호환 layer 제거

작업:

- `leader_1/2`, `follower_1/2` 제거
- deprecated wrapper / compatibility fallback 제거
- `embedded/README.md`, `embedded/docs/10_LeRobot_브링업.md` 업데이트

### PR3. 선택 정리

목표:

- scripts 디렉터리 구조 정리

작업:

- `scripts/lerobot` 하위 디렉터리 분리
- top-level 사용자 진입점은 번호가 붙은 canonical entrypoint로 유지

---

## scripts/lerobot 정리안

현재 `scripts/lerobot`는 역할이 섞여 있습니다.

### 현재 문제

- 점검, 캘리브레이션, relay, preview, 복구, 학습이 한 디렉터리에 평평하게 섞여 있음
- 사용자가 “뭘 실행해야 하지?”를 한눈에 알기 어려움
- Python helper와 사용자 진입용 shell이 구분되지 않음

### 권장 구조

```text
embedded/scripts/lerobot/
  check/
    01_check_usb.sh
    02_check_port_owner.sh
    03_check_realsense.sh
    04_check_motors.sh
    05_check_zmq_streams.sh
    06_check_teleop.sh
    00_check_hw.sh
    01_check_gripper.sh
    check_motor_error.sh
  calibrate/
    calibrate_arm.sh
    calibrate_arm.py
    calibrate_side.sh
    capture_rest_pose.sh
    capture_rest_pose.py
    goto_rest.py
  camera/
    realsense_relay.py
    opencv_relay.py
    preview_front.sh
    preview_side.sh
    preview_zmq.py
    run_realsense_relay.sh
    run_side_relay.sh
    wait_for_zmq_stream.py
  teleop/
    10_run_teleop.sh
    11_run_teleop_left.sh
    12_run_teleop_right.sh
    teleoperate_with_zmq.py
    90_release_all_torque.sh
    31_replay_pen.sh
    20_record_pen.sh
    21_record_with_preview.sh
  recovery/
    check_gripper.py
    check_motor_error.py
    find_motor_range.py
    force_open_gripper.py
    reset_gripper_limits.py
    register_single_motor_id.py
    register_motor_id.sh
    register_motor_ids.sh
    register_gripper_id.sh
    set_gripper_direction.sh
    set_gripper_drive_mode.py
  train/
    30_train_pen.sh
```

### 실제 적용 원칙

현재 정리 기준은 아래 방식입니다.

- 사용자가 직접 치는 entrypoint shell은 번호가 붙은 top-level 파일로 유지
- 내부 helper `.py`와 덜 자주 쓰는 도구부터 하위 디렉터리로 이동
- 번호 없는 top-level 호환 wrapper는 남기지 않고 문서/호출부를 canonical entrypoint로 갱신

예:

- `scripts/lerobot/00_check_hw.sh`는 top-level entrypoint로 유지
- 실제 세부 체크 스크립트는 `scripts/lerobot/checks/`에 둠

이렇게 하면 사람이 실행하는 파일은 기억하기 쉽고, 내부 구현은 하위 디렉터리에서 관리할 수 있습니다.

---

## 정리 우선순위

### 우선순위 A. 지금 바로 바꿔야 하는 것

- canonical calibration 복사 생성
- `teleop.env(.example)` naming
- `10_run_teleop.sh`
- `04_check_motors.sh`
- `06_check_teleop.sh`
- `00_check_hw.sh`
- `01_check_gripper.sh`
- `set_gripper_direction.sh`
- canonical calibration naming

### 우선순위 B. 함께 바꾸면 좋은 것

- `11_run_teleop_left.sh`, `12_run_teleop_right.sh`
- `90_release_all_torque.sh`
- `checks/05_check_zmq_streams.sh`
- `checks/02_check_port_owner.sh`

### 우선순위 C. 후속 정리

- scripts 하위 디렉터리 분리
- `leader_1/2`, `follower_1/2` deprecated 제거
- 문서 업데이트

---

## 최종 권고

이번 전환은 “변수명만 left/right로 바꾸는 작업”이 아닙니다.

실제로는 아래를 하나의 작업으로 묶어야 합니다.

- env naming 전환
- runtime selector 전환
- calibration canonical 전환
- 사용자 프롬프트/로그 전환
- scripts 구조 정리 시작

가장 안전한 구현 순서는 다음과 같습니다.

1. `left/right` canonical naming 설계 확정
2. `teleop.env`와 런타임 스크립트 전환
3. calibration 파일 canonical 전환
4. 실제 hardware smoke test
5. 남은 pair/숫자 잔재 제거
6. scripts 디렉터리 구조 정리

이 순서로 가면 운영 혼란을 줄이면서 점진적으로 구조를 정리할 수 있습니다.
