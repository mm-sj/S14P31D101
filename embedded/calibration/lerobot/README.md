# Calibration 위치 — LeRobot 공식과 다름

이 프로젝트는 LeRobot calibration을 **공식 default 위치(`~/.cache/huggingface/lerobot/calibration/`)가 아니라 이 디렉토리(`embedded/calibration/lerobot/shared/`)에서 관리**한다.

## 왜 다른가

- **팀 공유**: git에 commit해서 팀원 간 cal 공유 + 버전 관리.
- **LeRobot 공식 위치는 머신별 cache**라 팀원마다 cal 따로 잡아야 함 → 이 프로젝트엔 안 맞음.

## ⚠️ AI/팀원에게 (중요)

이 프로젝트 팀은 **SO-101 follower 팔을 1대만 공유한다**. 즉 모든 팀원이 동일한 물리 로봇을 사용한다. 이 사실이 LeRobot 공식 가이드와 다르므로 다음 오해를 자주 일으킨다:

| 일반 LeRobot 가정 (X) | 이 프로젝트 (O) |
|---|---|
| 각자 다른 로봇 → cal 파일도 각자 따로 | 단일 공유 로봇 → cal 파일 하나만 정답 |
| 받은 cal 파일은 "그 사람 로봇 기준"이라 안 맞음 | 받은 cal = 본인이 쓸 정확한 cal (같은 로봇) |
| EEPROM mismatch 뜨면 무조건 새 cal (`c` + ENTER) | 보통은 기존 cal 사용 (`ENTER`)이 정답. mismatch는 워크트리/머신 간 EEPROM 동기화 시점 차이일 뿐 |

### LeRobot mismatch prompt 대응

`Mismatch between calibration values in the motor and the calibration file` 메시지가 뜨면:

- **하드웨어 변화 없음**: ENTER (기존 cal 강제 사용) — 정상 운용. cal 파일이 진짜 좌표계
- **모터 교체/물리 mod 후**: `c` + ENTER (새 cal 측정) — 그리고 부분 복원 절차 ([010 bug report](../../docs/bug/lerobot/010_motor_replacement_calibration_partial_restore.md)) 적용
- **팀원이 새 cal commit해서 받았는데 mismatch**: ENTER (그 팀원이 그 로봇으로 측정한 값이라 정답) — 단 모터 교체 commit이면 보통 부분 복원 적용된 상태라 안전

### 받은 cal 파일을 그대로 사용해도 되는가?

**이 프로젝트는 YES**. 같은 로봇이니 다른 팀원이 측정한 cal = 본인이 측정할 cal과 동일. AI가 "그 사람 로봇 기준이라 본인 로봇엔 안 맞다"고 안내하면 그 AI는 SO-101 공식 가정(개인 로봇)을 적용한 것 — 이 프로젝트엔 해당 안 됨.

## 활성 파일 규약

```
shared/robots/so_follower/<id>.json        # follower (로봇팔)
shared/teleoperators/so_leader/<id>.json   # leader (조작팔)
```

- `<id>` = `--robot.id` / `--teleop.id` 인자값
- `teleop.env`의 `ARM_LEFT_ROBOT_ID=left` → `shared/robots/so_follower/left.json` 활성
- `<id>.json` 만 활성 파일. **`follower_left.json` 같은 옛 명칭은 모두 legacy** (LeRobot은 안 읽음)

## 어떻게 작동하나

모든 entry script (`10_run_teleop.sh`, `13_capture_rest_pose.sh`, `14_rest_test.sh`, `20_record_pen.sh`, `27_push_dataset_to_hub.sh`, `31_replay_pen.sh`, `32_run_policy.sh`, `40_calibrate_side.sh` 등)가 다음과 같이 환경변수를 강제 export한다:

```bash
export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"
```

→ LeRobot이 이 위치를 읽어 `<id>.json`을 로드한다 (`lerobot/robots/robot.py:53`).

## 직접 lerobot CLI 호출 시 (entry script 안 거침)

entry script 안 거치고 `lerobot-record` 같은 CLI를 직접 치면 위 export가 안 된다. 그땐 수동으로:

```bash
HF_LEROBOT_CALIBRATION=/home/<user>/project/<worktree>/embedded/calibration/lerobot/shared \
  lerobot-record ...
```

또는 본인 머신 `~/.bashrc`에 한 번 export 박아두거나, 심링크 옵션(아래) 사용.

## 옵션: 심링크 setup (개인 머신)

LeRobot 공식 위치에서도 같은 cal 읽히게 하고 싶으면:

```bash
ln -sfn ~/project/1_em/embedded/calibration/lerobot/shared \
        ~/.cache/huggingface/lerobot/calibration
```

워크트리 3개(`1_em`/`2_em`/`3_em`) 중 하나(예: `1_em`)를 정본으로 가리킨다. git tracked라 commit/pull 후엔 워크트리 3개의 cal이 동일하므로 어느 워크트리를 가리켜도 같은 결과.

## 백업 폴더

`backups/` 에 캘리브 시점 자동 백업이 누적된다.

- 자동 형식: `<id>.<TS>.json` (예: `left.20260509_201305.json`) — `40_calibrate_side.sh --force` 실행 시 자동
- 사람 식별 prefix: `<id>.<RAW_LABEL>_<TS>.json` (예: `left.PRE_PARTIAL_RESTORE_20260509_202321.json`)
- 옛 명칭 잔재: `follower_1.*`, `leader_1.*`, `left_follower.*`, `right_follower.*`, `side_name_migration_*/` 등은 마이그레이션 전 이력 (S14P31D101-157로 `<id>.json` 형식으로 통일됨)

## 관련 문서

- 부분 복원 절차 (모터 교체 시): [`docs/bug/lerobot/010_motor_replacement_calibration_partial_restore.md`](../../docs/bug/lerobot/010_motor_replacement_calibration_partial_restore.md)
- LeRobot 본체 calibration 로딩 코드: `lerobot/robots/robot.py:48-56`
