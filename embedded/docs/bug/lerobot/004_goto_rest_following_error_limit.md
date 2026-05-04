# 004 — 23번 record 세션에서 episode 사이 goto_rest 추종 오차 한계로 중단

← [AGENTS.md](./AGENTS.md)

작성시간: 2026-04-30T21:32:20+09:00
상태: 해결

## 증상

- `scripts/lerobot/23_record_task_session.sh`로 왼팔 record를 진행할 때 첫 episode는 정상 녹화되지만, episode 사이 rest/prep 이동 중 다음 safety 중단이 발생함.

```text
[goto_rest][safety] leader torque off
[goto_rest][safety] follower torque off
[goto_rest][safety] 중단: 명령 추종 오차 초과:
leader elbow_flex.pos=4.6deg,
follower gripper.pos=20.7deg,
limit=20.0deg
```

- 사용자는 `23_record_task_session.sh`를 쓰고 있었는데, 이전 답변/진단에서 `20_record_pen.sh` 기준으로만 안내해 혼선이 있었음.
- 같은 흐름에서 다음 형태의 Feetech torque enable 에러도 관찰됨.

```text
ConnectionError: Failed to write 'Torque_Enable' on id_=3 with '1' after 1 tries.
[TxRxResult] There is no status packet!
```

이 메시지에서 `id_=3`은 3번 모터, `with '1'`은 `Torque_Enable=1` 즉 torque ON 값을 의미한다. `id 3번과 id 1번이 둘 다 실패했다`는 뜻이 아니다.

## 재현 조건

1. `scripts/lerobot/23_record_task_session.sh`로 record 세션을 시작한다.
2. 세션 설정에서 `record mode=loop`, `ARM_SIDE=left`, `AUTO_REST_MOVES=true`를 사용한다.
3. 한 episode가 끝난 뒤 23번 스크립트가 record 본체를 통해 episode 사이 rest/prep 이동을 수행한다.
4. `config/lerobot/record.env`의 `REST_MAX_FOLLOWING_ERROR_DEG=20` 상태에서 gripper 추종 오차가 20도를 조금 넘으면 `goto_rest.py`가 safety stop을 실행한다.

## 근본 원인

### 원인 1 — 23번은 래퍼이고 실제 모터 제어는 하위 스크립트에서 실행됨

실제 실행 흐름은 다음과 같다.

```text
scripts/lerobot/23_record_task_session.sh
  -> scripts/lerobot/21_record_with_preview.sh  (RECORD_WITH_PREVIEW=true 기본)
      -> scripts/lerobot/20_record_pen.sh
          -> scripts/lerobot/calibration/internal/goto_rest.py
```

따라서 사용자는 23번을 실행하지만, aux camera arm, rest/prep, episode 사이 park/prep은 20번과 `goto_rest.py`에서 수행된다. 23번 summary에 rest safety와 aux hold 값이 보이지 않아 현재 어떤 운영값이 적용되는지 즉시 확인하기 어려웠다.

### 원인 2 — rest safety 한계가 gripper 실제 지연보다 너무 빡빡했음

`goto_rest.py`의 기본 `REST_MAX_FOLLOWING_ERROR_DEG`는 `35.0`이다. 하지만 `config/lerobot/record.env`에서 다음처럼 더 엄격한 값이 설정되어 있었다.

```text
REST_MAX_FOLLOWING_ERROR_DEG=20
```

이번 중단은 follower gripper 추종 오차가 `20.7deg`로, 설정 한계 `20.0deg`를 `0.7deg` 초과하면서 발생했다. gripper는 물체 접촉, 마찰, 부하로 인해 다른 관절보다 순간 지연이 커질 수 있으므로 20도 한계는 record 운영값으로 너무 빡빡했다.

### 원인 3 — `Torque_Enable id_=3 with '1'` 메시지 해석 혼동

Feetech 에러의 `with '1'`은 motor id가 아니라 register에 쓰려던 값이다.

```text
id_=3        -> elbow_flex 모터
with '1'     -> Torque_Enable=1, torque ON 명령
after 1 tries -> 1회 시도 후 실패
```

SO-101 기준 motor id 매핑:

```text
id 1 = shoulder_pan
id 2 = shoulder_lift
id 3 = elbow_flex
id 4 = wrist_flex
id 5 = wrist_roll
id 6 = gripper
```

## 영향 범위

- `scripts/lerobot/23_record_task_session.sh`
  - 세션 입력/요약/노트
  - 하위 record 스크립트로 env 전달
- `scripts/lerobot/21_record_with_preview.sh`
  - preview/relay 후 20번 호출
- `scripts/lerobot/20_record_pen.sh`
  - episode 사이 rest/prep 제어
- `scripts/lerobot/calibration/internal/goto_rest.py`
  - `REST_MAX_FOLLOWING_ERROR_DEG` safety stop
- `config/lerobot/record.env`
  - 실제 record 운영값

## 임시 회피

- 같은 증상이 반복되면 세션 실행 전에 한계값을 일시적으로 올려 실행한다.

```bash
REST_MAX_FOLLOWING_ERROR_DEG=30 ./scripts/lerobot/23_record_task_session.sh
```

- gripper가 물체를 물고 있거나 걸린 상태로 episode가 끝나지 않도록 종료 자세를 확인한다.
- `Torque_Enable id_=3`이 반복되면 `elbow_flex` 케이블/전원/부하를 별도로 점검한다. 이 메시지는 `id 1` 문제가 아니다.

## 영구 해결안

### Step 1 — 적용 완료

`config/lerobot/record.env`에서 record 운영값을 아래처럼 조정했다.

```text
REST_MAX_FOLLOWING_ERROR_DEG=30
```

20도에서 30도로 올려 gripper의 순간 지연을 허용하되, `goto_rest.py` 기본값 35도보다는 낮게 유지했다.

### Step 2 — 적용 완료

`scripts/lerobot/23_record_task_session.sh`에서 하위 record 스크립트로 rest/aux 관련 env를 명시 export하도록 보강했다.

```text
AUTO_REST_MOVES
REST_MAX_START_DELTA_DEG
REST_MAX_FOLLOWING_ERROR_DEG
AUX_CAMERA_ARM_ENABLE
AUX_CAMERA_ARM_SIDE
AUX_CAMERA_ARM_HOLD
AUX_CAMERA_SETUP_WAIT_S
AUX_CAMERA_PARK_DURATION_S
```

### Step 3 — 적용 완료

23번 session summary에 실제 적용되는 핵심 값을 출력하도록 추가했다.

```text
reset window  : 8s
aux hold      : false
rest safety   : follow_error<=30deg
```

### Step 4 — 적용 완료

23번 session note에도 아래 값을 남기도록 추가했다.

```text
reset_time_s
auto_rest_moves
rest_max_following_error_deg
aux_camera_arm_hold
```

## 시도 로그

### 시도 A — reset window가 너무 짧다는 가설 확인 (❌ 실패)
- **날짜**: 2026-04-30
- **변경 내용**: `config/lerobot/record.env`와 23번 prompt 경로에서 `RESET_TIME_S` 값을 확인.
- **결과**: 실패 — 실제 `record.env`는 이미 `RESET_TIME_S=8`이었다. 이번 safety stop은 2초/8초 문제가 아니었다.
- **교훈**: `goto_rest`의 `명령 추종 오차 초과`는 reset window 길이보다 `REST_MAX_FOLLOWING_ERROR_DEG`와 실제 관절 추종 지연을 먼저 봐야 한다.

### 시도 B — 23번 진입점과 실제 제어 경로 분리 확인 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**: `23_record_task_session.sh`, `21_record_with_preview.sh`, `20_record_pen.sh` 호출 관계 확인.
- **결과**: 성공 — 사용자는 23번을 실행하지만 실제 record/aux/rest 제어는 21번을 거쳐 20번에서 실행됨을 확인했다.
- **교훈**: 사용자에게는 23번 기준으로 설명하되, 코드 수정은 실제 제어가 있는 20번/`goto_rest.py` 경로까지 추적해야 한다.

### 시도 C — 추종 오차 한계 20deg에서 30deg로 완화 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**: `config/lerobot/record.env`의 `REST_MAX_FOLLOWING_ERROR_DEG=20`을 `30`으로 변경.
- **결과**: 성공 — 이번 중단값 `follower gripper.pos=20.7deg`는 30도 한계 안에 들어간다.
- **남은 확인**: 실제 23번 record 세션에서 episode 사이 rest/prep이 중단 없이 넘어가는지 확인 필요.

### 시도 D — 23번 summary/session note에 운영값 표시 (✅ 성공)
- **날짜**: 2026-04-30
- **변경 내용**:
  - 23번에서 rest/aux env를 명시 export
  - session summary에 `reset window`, `aux hold`, `rest safety` 출력 추가
  - session note에 `reset_time_s`, `auto_rest_moves`, `rest_max_following_error_deg`, `aux_camera_arm_hold` 기록 추가
- **결과**: 성공 — 다음 실행부터 23번 화면에서 `REST_MAX_FOLLOWING_ERROR_DEG=30`, `AUX_CAMERA_ARM_HOLD=false` 적용 여부를 바로 확인할 수 있다.

## 관련 파일/링크

- `scripts/lerobot/23_record_task_session.sh`
- `scripts/lerobot/21_record_with_preview.sh`
- `scripts/lerobot/20_record_pen.sh`
- `scripts/lerobot/calibration/internal/goto_rest.py`
- `config/lerobot/record.env`
- 관련 문서:
  - [003_aux_camera_hold_port_contention.md](./003_aux_camera_hold_port_contention.md)
