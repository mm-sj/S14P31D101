# 001 — 보조 카메라 팔이 task 종료 후 camera_aux 자세로 벌떡 복귀

## 증상

- 왼팔(`ARM_SIDE=left`)을 학습/녹화하는 동안 오른팔을 보조 카메라 자세
  (`config/lerobot/follower_right_camera_aux_pose.json`)로 잡아두는 모드에서,
  세션이 끝나고 다음 동작에서 오른팔이 **부드럽게 rest 로 가지 않고
  camera_aux 자세로 휙 돌아간다**.
- 종료 후 `14_rest_test.sh --side right park` 로 rest 자세를 다시 명령해도,
  그 다음에 어떤 도구든 오른팔에 다시 토크를 걸면 다시 벌떡 camera_aux 로 간다.
- 심지어 `90_release_all_torque.sh` 로 모든 토크를 끄고 손으로 자세를
  바꿔놓아도, 다음 teleop/record/policy 진입에서 다시 camera_aux 로 점프한다.

이 때문에 사용자는 매 세션 종료/시작 시 안전상의 위험 (의도치 않은 큰 모션)
을 감수하게 된다.

## 재현 조건

1. `config/lerobot/record.env` (또는 `robot.env`)에서
   `AUX_CAMERA_ARM_ENABLE=true|auto`, `AUX_CAMERA_ARM_HOLD=true` 로 설정.
2. `ARM_SIDE=left` 로 record/policy 실행.
   - `scripts/lerobot/20_record_pen.sh` 또는 `23_record_task_session.sh`
   - `scripts/lerobot/32_run_policy.sh`
3. 정상 종료, 또는 Ctrl+C 종료, 또는 ESC 종료.
4. (재현 A) 같은 세션의 `park_aux_camera_arm` 단계에서 오른팔이
   부드럽게가 아니라 짧은 시간 내에 큰 폭으로 움직인다.
5. (재현 B) 종료 후 다음 도구 (teleop, record, policy, rest_test 등)를
   오른팔에 대해 실행하면, 그 도구가 모터에 토크를 거는 순간
   오른팔이 camera_aux 자세로 점프한다.

## 근본 원인

Feetech/STS 계열 모터는 `Goal_Position` 레지스터가 **토크 OFF/ON 사이클을
넘어 EEPROM 이 아닌 RAM 영역에 보존**된다. 즉:

1. 보조 카메라 흐름은 `scripts/lerobot/calibration/internal/goto_follower_pose.py`
   를 `--hold` 로 띄워, 1 초 간격으로
   `Goal_Position = camera_aux_pose` 를 계속 써넣는다.
2. 종료 시 `goto_follower_pose.py` 의 `finally` 블록은 `disable_torque()` →
   `disconnect()` 만 수행하고 **`Goal_Position` 을 현재 위치로 되돌리지 않는다.**
   따라서 모터의 RAM `Goal_Position` 은 `camera_aux_pose` 값으로 남는다.
3. 다음에 `SOFollower.connect(calibrate=False)` 가 호출되면 내부적으로
   `configure()` → `with bus.torque_disabled(): ... ` 컨텍스트 종료 시점에
   **다시 토크가 ON 되며** (lerobot 의 `motors_bus.py`
   `torque_disabled()` 정의: 종료 시 자동 `enable_torque()`), 이 순간
   모터는 RAM 에 남아 있는 `Goal_Position = camera_aux_pose` 로 즉시 이동을
   시작한다.
4. 그 직후 `goto_follower_pose.py` / `goto_rest.py` 가
   `Present_Position` 을 읽어 `Goal = Present` 로 한 번 써주는 코드가 있지만
   (`goto_rest.py:271-272` 의 "급격한 스냅을 줄임" 주석 참조), 이미 모터는
   움직이기 시작한 뒤이므로 큰 모션이 한 번 새어 나간다.

요약하면:

- 모터 입장: "마지막으로 받은 명령(camera_aux)을 그대로 기억하고,
  토크가 다시 들어오면 거기로 가야 한다."
- 우리 코드 입장: "토크 OFF 했고 disconnect 했으니 이제 안전하다고
  생각한다. 다음 connect 도 별 일 없겠지."
- 사용자 입장: "전역 변수처럼 자세가 어딘가 박혀 있어서 vrgs
  벌떡 일어선다."

추가로, `scripts/lerobot/20_record_pen.sh` 의 `cleanup_aux_camera_arm` /
`park_aux_camera_arm` 도 동일한 `Goal_Position` 잔류 패턴에 영향을 받는다.
보조 카메라 팔 hold 프로세스가 종료된 직후, park 프로세스가 connect 하는
순간 모터가 camera_aux 로 한 번 튀고, 그 다음 비로소 rest 보간이
시작된다. 사용자가 보는 "벌떡 후 천천히 rest" 가 이 순서다.

## 영향 범위

- 영향: 양팔 rig 에서 `AUX_CAMERA_ARM_ENABLE` 을 켠 모든 record/policy
  세션의 종료 후 안전. 모터 무리, 책상 위 물체와의 충돌 위험, 사용자 놀람.
- 도구별 진입점에서 동일하게 발생:
  - `scripts/lerobot/20_record_pen.sh`
  - `scripts/lerobot/21_record_with_preview.sh`
  - `scripts/lerobot/23_record_task_session.sh`
  - `scripts/lerobot/32_run_policy.sh`
  - `scripts/lerobot/14_rest_test.sh`
  - `scripts/lerobot/calibration/internal/goto_follower_pose.py`
  - `scripts/lerobot/calibration/internal/goto_rest.py`
- 동일한 메커니즘이 `goto_rest.py` 에도 잠재되어 있다. leader/follower 모두
  `Goal_Position` 이 직전 세션에서 어디로 설정되어 있었는지에 따라
  configure 직후 한 번 튄다.

## 임시 회피

> 응급 상황에서만 사용. 영구 해결책이 적용된 뒤에는 불필요.

1. 오른팔에 대해 새 도구를 띄우기 전에, **물리적으로 손으로 잡고** 토크
   ON 순간을 대기한다.
2. 또는 오른팔만 따로 재캘리브레이션 또는 `calibration/internal/goto_follower_pose.py
   --pose <현재 자세에 가까운 pose.json>` 으로 RAM `Goal_Position` 을
   덮어쓴다.
3. 또는 `90_release_all_torque.sh` 후 다시 도구를 띄우기 전에, 사용자가
   원하는 위치 (rest 자세)로 손으로 옮긴 뒤 `13_capture_rest_pose.sh
   --side right follower` 로 캡처해 두고, **그 위치로 이동시키는** 단발성
   `goto_follower_pose --pose follower_right_rest_pose.json` 을 한 번 돌려
   놓는다. 이 단발성 실행이 정상 종료되면 (영구 해결책 적용 후) RAM
   `Goal_Position` 이 rest 자세로 남는다.

위의 어느 방법도 근본 원인을 없애지 않는다.

## 영구 해결안

### Step 1 — 적용 완료 (저위험, 좁은 범위)

`scripts/lerobot/calibration/internal/goto_follower_pose.py` 의 `finally`
블록에서 `disable_torque()` 직전에 `Present_Position` 을 읽어
`Goal_Position = Present_Position` 으로 한 번 동기화한다. 그러면 정상 종료
시 모터의 RAM `Goal_Position` 은 항상 "현재 물리 위치" 가 되고,
다음 토크 ON 시 잔류 점프가 사라진다.

이 변경은 다음을 모두 깨끗하게 만든다.

- `setup_aux_camera_arm` → `--hold` 종료 (SIGTERM 으로 finally 진입)
- `park_aux_camera_arm` → `--pose <rest_pose>` 종료
- `18_camera_aux_test.sh` 의 move/hold 종료
- `19_capture_camera_aux_with_teleop.sh` 마지막 rest 복귀 후 종료

### Step 2 — 합의 후 적용 (중위험, runtime 영향)

`scripts/lerobot/calibration/internal/goto_rest.py` 의 `finally` 블록에서
leader/follower 양쪽에 동일한 `Goal=Present` 동기화를 추가한다. 영향이
record 의 prep/park 전 흐름에 닿으므로, AGENTS.md 의 "Get agreement before
changing high-risk assets — shared runtime behavior" 규칙에 따라 사용자에게
보고 후 적용.

### Step 3 — 합의 후 적용 (중위험, configure 경로)

`SOFollower.configure()` 가 torque OFF→ON 으로 빠져나오는 순간 모터가
점프할 수 있는 일반적인 문제 자체에 대응하기 위해, 우리 쪽 wrapper
(`runtime/record_with_safety.py` 또는 별도 helper) 에서 connect 직후 첫
액션 전에 "토크 ON 직후 즉시 Goal=Present 로 한 번 써넣기" 를 강제한다.
LeRobot upstream 변경 없이 monkey-patch 또는 helper 함수로 구현.

이 단계는 보조 카메라 팔뿐 아니라, 단일 팔 record/teleop 의 첫 모션도
부드럽게 만든다.

### 후속 (장기)

- LeRobot upstream 의 `SOFollower.connect()` 또는
  `motors_bus.torque_disabled()` 컨텍스트가 "torque 재활성 직전 Goal=Present
  동기화" 옵션을 제공하도록 PR 또는 이슈 제안.

## 시도 로그

### 시도 A — goto_follower_pose.py finally 블록에 Goal=Present 동기화 추가 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**: `goto_follower_pose.py`의 `finally` 블록에서 `disable_torque()` 직전에 `Present_Position`을 읽어 `Goal_Position = Present_Position`으로 동기화
- **결과**: 성공 — 보조 카메라 팔 hold 프로세스 종료 후 잔류 `Goal_Position`으로 인한 점프 해소
- **적용 범위**: Step 1 (저위험, 좁은 범위)에 해당. `goto_follower_pose.py`만 수정.
- **남은 문제**: `goto_rest.py` 및 `SOFollower.configure()` 경로는 아직 미적용 (Step 2, 3)

## 검증 체크리스트

영구 해결안이 들어간 뒤 다음 시나리오로 회귀 확인:

- [ ] `AUX_CAMERA_ARM_ENABLE=true ARM_SIDE=left` 로 record 세션 정상 종료
      → 오른팔이 끊김 없이 camera_aux → rest 로 보간 이동.
- [ ] 위와 동일하지만 record 도중 Ctrl+C 종료 → `abort_now` 경로가
      동작하고 오른팔이 (의도대로 자동 park 없음) 현재 위치에서 멈춤.
      그 다음 `14_rest_test.sh --side right park` 가 점프 없이 부드럽게
      이동.
- [ ] 위 시나리오 종료 후 `90_release_all_torque.sh` 실행 → 사용자가 손으로
      오른팔을 임의 위치로 옮김 → `10_run_teleop.sh` 또는
      `32_run_policy.sh` 실행 → 오른팔이 손으로 둔 위치에서 의도된 시작
      자세로만 부드럽게 이동, 갑작스러운 점프 없음.

## 관련 파일/링크

- `scripts/lerobot/20_record_pen.sh`
  - `setup_aux_camera_arm`, `park_aux_camera_arm`, `cleanup_aux_camera_arm`
- `scripts/lerobot/calibration/internal/goto_follower_pose.py`
- `scripts/lerobot/calibration/internal/goto_rest.py`
- `scripts/lerobot/runtime/record_with_safety.py`
- `config/lerobot/follower_left_camera_aux_pose.json`
- `config/lerobot/follower_right_camera_aux_pose.json`
- `config/lerobot/follower_left_rest_pose.json`
- `config/lerobot/follower_right_rest_pose.json`
- 외부: `lerobot/motors/motors_bus.py` `torque_disabled()` 컨텍스트 정의
  (uv venv 내부)
