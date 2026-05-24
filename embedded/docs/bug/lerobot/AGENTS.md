# LeRobot 버그 기록

LeRobot 도메인(`scripts/lerobot/`, `config/lerobot/`, `calibration/lerobot/`,
`docs/*LeRobot*`)에서 발생하는 버그를 기록합니다.

## 사용 규칙

### 기록 대상

- 일회성 이슈, 반복 버그 모두 기록합니다.
- 커밋 메시지나 PR 본문만으로는 맥락이 부족한 문제는 여기에 문서화합니다.
- 파일명: `NNN_<짧은_식별자>.md` (3자리 ID, ID는 재사용 금지).

### 문서 필수 섹션

각 버그 문서(허브)에는 다음 섹션을 포함합니다:

| 섹션 | 설명 |
|------|------|
| 증상 | 사용자가 관찰한 현상 |
| 재현 조건 | 재현 단계 |
| 근본 원인 | 왜 발생하는가 |
| 영향 범위 | 어떤 스크립트/모드에 영향이 있는가 |
| 임시 회피 | 응급 우회 방법 |
| 영구 해결안 | 근본 수정 계획 |
| **시도 로그** | 해결 시도의 시간순 기록 (아래 규칙 참조) |
| 관련 파일/링크 | 관련 소스, 외부 참조 |

### 시도 로그 작성 규칙

**목적**: 다음 AI/개발자가 같은 삽질을 반복하지 않도록, 성공·실패한 시도를
모두 시간순으로 한 곳에 기록합니다.

```markdown
## 시도 로그

### 시도 A — <한 줄 요약> (❌ 실패 / ✅ 성공 / 🔶 부분 성공)
- **날짜**: 2026-04-30
- **변경 내용**: ...
- **결과**: 실패 — <왜 안 됐는지 구체적으로>
- **교훈**: 이 접근은 ~한 이유로 무효. 반복 금지.

### 시도 B — <한 줄 요약> (✅ 성공)
- **날짜**: 2026-05-01
- **변경 내용**: ...
- **결과**: 성공 — 증상 해소 확인.
```

핵심 원칙:
- **실패한 시도도 반드시 기록**합니다. "왜 안 됐는지"가 가장 가치 있는 정보입니다.
- 성공/실패를 이모지로 즉시 식별할 수 있도록 합니다.
- 시도 로그는 **허브 문서 안에 인라인**으로 누적합니다.

### Sub-doc 분리 규칙

기본적으로 모든 시도는 허브 문서 안에 인라인으로 기록합니다.
**한 시도가 설계 문서급으로 길어질 때만** 별도 파일로 분리합니다.

| 규칙 | 내용 |
|------|------|
| 분리 기준 | 시도 내용이 단독으로 50줄 이상이거나, 별도 설계 결정이 필요한 경우 |
| 파일명 | `NNN.1_attempt_<식별자>.md` (예: `003.1_attempt_a_torque_sync.md`) |
| 깊이 제한 | **1단계까지만**. `003.1.a` 같은 2단계 중첩은 금지 |
| 역링크 필수 | sub-doc 상단에 `> 🔗 허브: [003_팔_팔떡_해결하기](./003_팔_팔떡_해결하기.md)` 형태로 역링크 |
| 허브 참조 필수 | 허브의 시도 로그 해당 항목에 `→ 상세: [003.1_attempt_a_torque_sync](./003.1_attempt_a_torque_sync.md)` 링크 추가 |

**왜 이 제한?**
- 파일이 흩어지면 새 AI가 전체 맥락을 놓치고 이미 실패한 시도를 반복합니다.
- 허브를 한 번 읽으면 모든 시도의 성공/실패 여부를 파악할 수 있어야 합니다.

## 인덱스

| ID | 제목 | 상태 |
|----|------|------|
| [001](./001_aux_camera_arm_snap_back.md) | 보조 카메라 팔(반대편 follower)이 task 종료/토크 해제 후 camera_aux 자세로 벌떡 복귀 | 부분 해결 (goto_follower_pose finally 패치) |
| [002](./002_torque_drop_on_disconnect.md) | record/teleop 시 팔 추락 + 벌떡 움직임 | ✅ 해결 (disconnect 토크유지 + Goal=Present 동기화) |
| [003](./003_aux_camera_hold_port_contention.md) | 보조 카메라 팔 hold 프로세스가 오른쪽 follower 포트를 계속 점유 | ✅ 해결 (`--keep-torque-on-exit` + record 기본 hold 해제) |
| [004](./004_goto_rest_following_error_limit.md) | 23번 record 세션에서 episode 사이 goto_rest 추종 오차 한계로 중단 | ✅ 해결 (`REST_MAX_FOLLOWING_ERROR_DEG=30` + 23번 summary/export 보강) |
| [005](./005_policy_no_motion_observation_mismatch.md) | policy eval 무동작과 학습/eval 관측 분포 불일치 의심 | 부분 해결 (eval ZMQ 통일로 무동작 해소) |
| [006](./006_policy_phase_stall_delta_batch_smoothness.md) | policy가 초반 동작 후 특정 phase에서 멈추고 delta 해석이 혼동됨 | 조사 중 |
| [007](./007_three_camera_30fps_instability.md) | 3개 카메라 30fps 운용 시 record/eval loop가 30Hz를 안정적으로 못 맞춤 | 부분 해결 (direct + Rerun preview 표준화, 재학습 검증 대기) |
| [008](./008_record_with_safety_silent_exit.md) | record_with_safety.py 자식이 stdout/stderr 0줄로 즉사 (32/23 공통, Rerun 검은 화면) | ✅ 해결 (LOG_PIPE 제거 + setsid + ESTOP polling 분리, calibration push 병행) |
| [009](./009_host_local_camera_paths.md) | 머신 의존 wrist 카메라 by-path 가 *.env 에 hard-code 되어 호스트 옮길 때마다 깨짐 | ✅ 해결 (host.local.env 패턴 + lib/host_local_env.sh) |
| [010](./010_motor_replacement_calibration_partial_restore.md) | shoulder_lift 모터 교체와 calibration 부분 복원 절차 (legacy `follower_*.json` 잔재 + 백업 누적 정리) | ✅ 해결 (부분 복원 절차 확립 + 활성/백업 폴더 cleanup) |
| [011](./011_uv_torch_jetson_index_blocks_x86.md) | Jetson 전용 torch 인덱스가 x86 record 흐름 차단 (RealSense 오진 + dataset 손상 cascade) | ✅ 해결 (platform marker 분기 + resolve_realsense_serial 분기 분리 + dataset 격리 패턴) |
| [013](./013_dataset_episodes_self_ref_corruption.md) | `buds_left_o1_plus_fix` 의 `meta/episodes` self-reference(`file_index`) 손상으로 `aggregate_datasets` FileNotFoundError | 부분 해결 (회피 적용·영구 fix 미실행) |
| [014](./014_record_video_encoding_truncated_png.md) | record episode 종료 시 `encode_video_frames` 의 `PIL.Image.open` 이 image_writer 가 partial flush 한 PNG 에 'image file is truncated' raise → 해당 episode 유실 | 조사 중 (회피 후보 식별) |
| [015](./015_orphan_png_buffer_cleanup.md) | record `images/<cam>/episode-NNN/` orphan PNG (← 키 폐기 잔재 + power-off / SIGKILL 시 save_episode 미실행 → mp4/parquet 미커밋) | 조사 중 (← 키 회피 patch 있음, power-off 케이스 미해결) |
| [016](./016_policy_eval_shoulder_lift_oob_extrapolation.md) | ACT policy eval 시 shoulder_lift 가 학습 데이터 분포 밖 음수 target (-114°) 예측 → LeRobot degrees mode absolute clamp 부재 + 환경 drift 의심 → motor mechanical limit 에서 stuck | 조사 중 (4-5 가설 식별, 시각 비교 + Codex round 2 patch 대기) |
| [017](./017_shm_color_deleted_by_resource_tracker.md) | camera_daemon color SHM이 reader 프로세스 종료 시 Python resource_tracker에 의해 unlink → policy_daemon 카메라 연결 실패 | ✅ 해결 (SharedMemoryReader에 resource_tracker.unregister 추가) |
