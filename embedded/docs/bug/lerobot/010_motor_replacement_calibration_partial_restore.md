# 010 — shoulder_lift 모터 교체와 calibration 부분 복원 절차

작성시간: 2026-05-09T20:30:00+09:00
상태: ✅ resolved

## 증상

- follower_left의 shoulder_lift (motor 2번)에서 record 도중 굉음 발생, 전원 차단 후 손으로 회전 시 "꺽꺽" 걸림 → STS3215 평기어 손상으로 진단
- 모터 교체 후 calibration 재측정이 필요한데, 옛 학습 데이터(`buds_left_fix_o1` 등)와 학습된 정책이 옛 좌표계 기반이라 데이터 호환성 우려
- 캘리브레이션 작업 중 "활성 cal 파일이 무엇인가"가 모호함:
  - `calibration/lerobot/shared/robots/so_follower/` 폴더에 `follower_left.json` (legacy)와 `left.json` (실제 사용)이 병존
  - 백업 폴더에 38+ 파일 누적

## 재현 조건

- shoulder_lift 모터에 누적 부하 (전체 팔 무게 + 페이로드)
- 또는 mechanical hard-stop 충돌 / teleop 추종 실패 시 PID 폭주
- LeRobot 표준 캘리브 절차는 6 motor를 한 번에 캘리브하므로, motor 한 개만 교체해도 풀 재캘리브가 필요한 것처럼 보임

## 근본 원인

### 1. shoulder_lift 기어 손상

- STS3215는 SO-101 팔 중 가장 부하가 큰 위치(shoulder_lift)에서 평기어가 자주 깨짐
- 한 번 톱니가 깨지면 부서진 조각이 다른 톱니까지 갉아내며 2차 손상 → 사용 중단 + 즉시 교체 필요

### 2. 활성 cal 파일 모호성

- `lerobot/robots/robot.py:53`:
  ```python
  self.calibration_fpath = self.calibration_dir / f"{self.id}.json"
  ```
- record_with_safety.py 호출 시 `--robot.id=left` (teleop.env의 `ARM_LEFT_ROBOT_ID=left`)
- → LeRobot은 `<dir>/left.json` 만 읽음. `follower_left.json`은 **참조되지 않는 legacy 파일**
- 옛 마이그레이션 (S14P31D101-157)에서 `follower_*` → `*` 명명 전환 시 옛 파일 삭제 누락

### 3. 백업 누적

- `40_calibrate_side.sh` 가 캘리브마다 `backups/<id>.<TS>.json` 자동 생성
- 자동 정리 로직 없어 수십 개 누적 (현재 38개)

## 영향 범위

- shoulder_lift 교체: follower_left 전체 (한쪽 팔 모방학습 dataset/policy 전부)
- 활성 cal 모호성: 모든 left/right follower 운영 (record/teleop/policy)
- 백업 누적: 디스크 부하는 미미하지만 디버깅 시 어느 파일이 의미 있는지 파악 비용

## 임시 회피

- (shoulder_lift 사용 불가 시) 반대팔(right)로 전환 — 단 해당 팔용 dataset/policy는 별도 필요
- (cal 모호성 임시 회피) `git ls-files` + `--robot.id` 인자 추적으로 활성 파일 매번 검증

## 영구 해결안

### shoulder_lift 교체 + cal 부분 복원 절차 (이번 작업으로 확립)

```
1. 새 STS3215 motor 단독 연결 (다른 motor 분리)
2. ID = 2 등록:
   ./scripts/lerobot/recovery/register_motor_id.sh --port /dev/so101_left --new-id 2
3. 새 motor를 raw=2048 (encoder 정중앙)로 setting → mount 시 안전 마진 최대
4. fully folded 자세로 horn에 결합 → 데이지체인 재연결
5. 풀 재캘리브:
   ./scripts/lerobot/40_calibrate_side.sh --force --side left --follower
   → 활성 left.json이 backups/left.<TS>.json 으로 자동 mv
   → 새 left.json 생성됨
6. 부분 복원 (학습 좌표계 보존):
   - shoulder_lift만 새 cal 사용 (새 motor라 필수)
   - 나머지 5개 motor (shoulder_pan/elbow_flex/wrist_flex/wrist_roll/gripper)는
     자동 백업된 옛 cal에서 복원
   - drive_mode/homing_offset/range_min/range_max 모두 옛 값 복원
7. 검증: 14_rest_test.sh + 32_run_policy.sh로 옛 정책 동작 확인
```

### 활성 폴더 cleanup

- `follower_left.json`, `follower_right.json` 삭제 (legacy, 미사용)
- `left.json`, `right.json`만 유지

### 백업 폴더 정책

- 모터 교체 같은 의미 있는 이벤트 시 사람이 식별 가능한 prefix로 명명 (예: `left.PRE_MOTOR_SWAP_<TS>.json`)
- 자동 백업은 최근 N개만 보관하도록 정리 스크립트 추가 검토

## 시도 로그

### 시도 A — 옛 cal 파일을 잘못 백업 (`follower_left.json` 대상) (❌ 실패)
- **날짜**: 2026-05-09 19:55
- **변경 내용**: 모터 교체 직전 안전 차원에서 `follower_left.json`을 `backups/follower_left.PRE_MOTOR_SWAP_<TS>.json`으로 복사
- **결과**: 실패 — `follower_left.json`은 LeRobot이 읽지 않는 legacy 파일이라 학습 좌표계와 무관. 진짜 보호해야 할 파일은 `left.json`이었음
- **교훈**: 활성 cal을 백업할 땐 `--robot.id=<id>` 인자가 가리키는 `<id>.json`만 의미 있음. legacy 명칭 파일에 속지 말 것

### 시도 B — 40번 force 캘리브 후 자동 백업으로 옛 cal 보존 확인 (✅ 성공)
- **날짜**: 2026-05-09 20:13
- **변경 내용**: `40_calibrate_side.sh --force --side left --follower` 실행
- **결과**: 성공 — 스크립트가 활성 `left.json`을 `backups/left.20260509_201305.json`으로 자동 mv. **이 자동 백업이 학습 데이터 좌표계의 진짜 source**
- **교훈**: 사용자 사전 백업이 잘못되더라도, 40번 스크립트의 자동 백업이 안전망 역할. `--force` 시 활성 파일을 잃지 않도록 mv 처리됨

### 시도 C — gripper drive_mode 측정값 모호 (사용자 두 번째 캘리브 영향 의심) (🔶 부분 분석)
- **날짜**: 2026-05-09 20:23
- **변경 내용**: 활성 left.json의 gripper drive_mode가 0(normal)으로 측정됐는데, 학습 좌표계는 1(invert)
- **결과**: 사용자가 옛날에 drive_mode를 수동으로 1로 수정한 사실이 git HEAD에 박혀 있음을 확인. 백업 `left.20260509_201305.json`도 drive_mode=1
- **교훈**: cal 결과 해석 시 git HEAD와 비교해 사용자 수동 수정 여부 확인 필수. drive_mode가 다르면 같은 % 명령이 정반대 회전 방향으로 매핑됨 → 정책 호환성 치명적

### 시도 D — 부분 복원 (shoulder_lift만 새 cal, 나머지 5개 옛 cal 복원) (✅ 성공)
- **날짜**: 2026-05-09 20:23
- **변경 내용**:
  ```python
  new = json.load(open('shared/robots/so_follower/left.json'))     # 새 캘리브 결과
  old = json.load(open('backups/left.20260509_201305.json'))       # 학습 좌표계
  for motor in ['shoulder_pan', 'elbow_flex', 'wrist_flex', 'wrist_roll', 'gripper']:
      new[motor] = old[motor]
  json.dump(new, open('shared/robots/so_follower/left.json', 'w'), indent=4)
  ```
- **결과**: 성공 — shoulder_lift만 새 motor 좌표(`ho=-45, range=[890,3258]`), 나머지 5개는 학습 좌표계 그대로 복원. byte-by-byte로 git HEAD의 5개 motor와 일치 확인
- **교훈**: LeRobot 표준 도구는 motor 단위 부분 캘리브를 지원하지 않으므로, 풀 재캘리브 후 사후 JSON 머지가 합리적 우회. 안전망으로 `PRE_PARTIAL_RESTORE_<TS>.json` 별도 백업

### 시도 E — gripper 끝까지 안 닫힘 의심 → 사용자 오해로 판명 (✅ 성공/false alarm)
- **날짜**: 2026-05-09 20:35
- **변경 내용**: 부분 복원 후 사용자가 "rest 자세에서 gripper가 안 닫힌다"고 보고. 가설: motor 교체 중 gripper horn 정렬 어긋남
- **결과**: 사용자가 재확인 결과 정상 동작. rest pose 명령이 `gripper.pos=1.117` (≈0% close = 사실상 fully closed) — 항상 그랬음. 사용자 기억 착오
- **교훈**: cal byte 비교 + git history + rest_pose JSON 명령값까지 순서대로 검증하면 false alarm 빠르게 종료 가능. **cal과 mechanical 좌표계는 별개**라는 멘탈 모델이 디버깅에 핵심

## 관련 파일/링크

- `lerobot/robots/robot.py:53` — `--robot.id` → `<id>.json` 매핑
- `scripts/lerobot/40_calibrate_side.sh` — force 모드 자동 백업
- `scripts/lerobot/recovery/register_motor_id.sh` — motor ID 변경
- `scripts/lerobot/recovery/register_single_motor_id.py` — 단일 motor 자동 스캔
- `config/lerobot/follower_left_rest_pose.json` — rest pose 명령값
- `calibration/lerobot/shared/robots/so_follower/left.json` — 활성 cal (LeRobot 실제 read)
- `calibration/lerobot/backups/left.20260509_201305.json` — 학습 좌표계 보존 (영구 보관 권장)
- `calibration/lerobot/backups/left.PRE_PARTIAL_RESTORE_20260509_202321.json` — 부분 복원 직전 (= 새 캘리브 결과, 롤백용)
- 관련 Jira: 이번 사건은 별도 ticket 없음 (shoulder_lift hardware 사고 + 운영 정리)
