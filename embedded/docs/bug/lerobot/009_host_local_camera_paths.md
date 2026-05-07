# 009 — 머신 의존 wrist 카메라 by-path 가 *.env 에 hard-code 되어 호스트 옮길 때마다 깨짐

작성시간: 2026-05-07T18:50:00+09:00
상태: resolved (host.local.env 패턴 도입 + source 순서 fix)

## 증상

- `config/lerobot/record.env` 의 `RECORD_WRIST_LEFT_DEVICE` 가 어느 시점에 Jetson path (`/dev/v4l/by-path/platform-3610000.usb-...`) 로 commit 되어 있어 노트북에서 record 시 즉시 fail.
- 같은 카메라가 흐름별로 다른 변수명으로 분산:
  - `record.env: RECORD_WRIST_LEFT_DEVICE`
  - `robot.env: EVAL_WRIST_LEFT_DEVICE`
  - `teleop.env: WRIST_LEFT_DEVICE` 와 `ROBOT_CAMERAS` dict
- 머신 옮길 때마다 3~4 곳 갱신 필요. 하나만 commit 되어도 다른 머신에서 ConnectionError / preflight 실패.
- 대표 메시지:
  ```
  ConnectionError: Failed to open OpenCVCamera(/dev/v4l/by-path/platform-3610000.usb-usb-0:1.3:1.0-video-index0)
  ./scripts/lerobot/32_run_policy.sh: 줄 323: EVAL_WRIST_LEFT_DEVICE is required for direct camera backend
  [error] wrist camera가 하나 이상 필요합니다 (RECORD_WRIST_LEFT_DEVICE 또는 RECORD_WRIST_RIGHT_DEVICE).
  ```

## 재현 조건

- 브랜치: `S14P31D101-329-feat-network_lerobot-004-em` (2026-05-07).
- 노트북 작업 + 팀원 Jetson 작업 혼재.
- `record.env:52` (db9587f5, 박소연 2026-05-06 22:35) 가 Jetson by-path 로 commit 되어 다음 노트북 사용자(작성자) 가 record 시 즉사.

## 근본 원인

- USB by-path 는 PCI/Tegra 컨트롤러 토폴로지에 종속 → 호스트마다 다름.
- 같은 머신 안이라도 USB 리피터/허브 추가 시 `0:1.4` → `0:1.4.1` 처럼 한 단계 더 들어감 (cf. 008번).
- 동일 모델 Microdia U20CAM-720P 2대가 모두 `ID_SERIAL=Innomaker_..._SN0001` 로 펌웨어 시리얼이 같아 udev `SYMLINK by ID_SERIAL` 로도 unique 매핑 불가 → by-path 의존이 사실상 유일한 안정 키이지만 머신 의존.
- AGENTS.md "Environment Coupling" 룰: "머신 의존 값 하드코딩 금지" 위반이 origin.

## 영향 범위

- record (`23_record_task_session.sh` → `20_record_pen.sh`, `26_record_left_no_wrist_right.sh`)
- eval / 정책 inference (`32_run_policy.sh`, `33_run_policy_no_wrist_right.sh`, `server.py outing 모드`)
- teleop (`10_run_teleop.sh`)
- 위 entry 들이 사용하는 `lib/common_env.sh` 의 `build_robot_cameras_direct`, `validate_direct_camera_devices` 등.

## 임시 회피

환경변수 inline override (각 호스트에서 매 호출):
```bash
RECORD_WRIST_LEFT_DEVICE=/dev/v4l/by-path/<host-specific> \
  ./scripts/lerobot/26_record_left_no_wrist_right.sh
```

## 영구 해결안 — host.local.env 패턴 (D 안)

### 구조

| 파일 | 역할 | tracked? |
|---|---|---|
| `config/lerobot/host.local.env` | 머신별 wrist by-path 모음 (`HOST_WRIST_LEFT_DEVICE`, `HOST_WRIST_RIGHT_DEVICE`) | ❌ git-ignored |
| `config/lerobot/host.local.env.example` | 형식/Jetson·노트북 by-path 예시 + 셋업 가이드 | ✅ tracked |
| `scripts/lerobot/lib/host_local_env.sh` | host.local.env 전용 source helper. set -a 활성 후 적재 | ✅ tracked |
| `scripts/lerobot/{32,20,23,10}_*.sh` | robot.env/record.env/teleop.env source 직전에 host_local_env.sh source | ✅ tracked |
| `record.env / robot.env / teleop.env` | 머신 의존 device 변수는 `${HOST_WRIST_*_DEVICE:-}` fallback 만 보유 | ✅ tracked |

### 동작 흐름 (entry 시점)

1. entry script: `source lib/host_local_env.sh` → `HOST_WRIST_*_DEVICE` 환경 적재
2. entry script: `source robot.env` → `EVAL_WRIST_*_DEVICE="${HOST_WRIST_*_DEVICE:-}"` 가 source-time 평가되어 채워짐. record.env / teleop.env 도 동일.
3. entry script: `source lib/common_env.sh` → 함수 정의 + side runtime env 등.
4. preflight (`build_robot_cameras_direct`, `validate_direct_camera_devices`): `EVAL_WRIST_LEFT_DEVICE` required 체크 통과.

### 머신 분리

- 노트북: `host.local.env` 안에 `pci-0000:00:14.0-usb-0:2.3.1:1.0` 같은 PCI by-path.
- Jetson Orin Nano: `host.local.env` 안에 `platform-3610000.usb-usb-0:1.3:1.0` 같은 Tegra carrier path.
- 파일은 git-ignored — 팀 공유는 구글 드라이브의 `host.local.env.<hostname>` 사본을 받아 `config/lerobot/host.local.env` 로 복사.
- 운영 가이드: [docs/21_LeRobot_host_local_env.md](../../21_LeRobot_host_local_env.md)

## 시도 로그

### 시도 A — record.env 의 RECORD_WRIST_LEFT_DEVICE 를 노트북 path 로 수동 갱신 (🔶 임시)
- **날짜**: 2026-05-07
- **변경 내용**: `RECORD_WRIST_LEFT_DEVICE=/dev/v4l/by-path/pci-0000:00:14.0-usb-0:2.3.1:1.0-video-index0` 직접 수정.
- **결과**: 임시 동작. 단 commit 시 다음 Jetson 사용자가 다시 깨짐 → 영구 해결 아님.
- **교훈**: 머신 의존 값을 tracked 파일에 박는 것 자체가 cycle 만들어냄. 구조적 fix 필요.

### 시도 B — `lib/common_env.sh` 안에서 host.local.env source (❌ 실패 — source 순서 문제)
- **날짜**: 2026-05-07
- **변경 내용**: `lib/common_env.sh` 첫 부분에 host.local.env source. 모든 entry 가 이미 lib/common_env.sh 를 source 하므로 추가 entry 변경 없을 줄 알았음.
- **결과**: ❌ 32_run_policy.sh 에서 `EVAL_WRIST_LEFT_DEVICE is required for direct camera backend` 그대로. 이유 — 32 의 source 순서가 `source robot.env (line 265)` → `source common_env.sh (line 276)`. robot.env 의 `EVAL_WRIST_*="${HOST_WRIST_*:-}"` 가 source-time 평가되는 시점에 HOST_* 가 unset 이라 빈 문자열로 박힘.
- **교훈**: env 파일 안의 변수 fallback 표현은 source 시점에 평가됨. host.local.env 는 robot.env / record.env / teleop.env 보다 **반드시 먼저** source 되어야 함.

### 시도 C — `lib/host_local_env.sh` 분리 + 모든 entry 의 robot.env source 직전에 호출 (✅ 성공)
- **날짜**: 2026-05-07
- **변경 내용**:
  - `scripts/lerobot/lib/host_local_env.sh` 신규. host.local.env 전용 source helper. set -a 사용.
  - `lib/common_env.sh` 의 host.local.env source 부분 제거 (host_local_env.sh 로 분리).
  - 4개 entry (`32_run_policy.sh`, `20_record_pen.sh`, `23_record_task_session.sh`, `10_run_teleop.sh`) 의 robot.env / record.env / teleop.env source 직전에 `source lib/host_local_env.sh` 한 줄 추가.
  - `record.env:52,60` `RECORD_WRIST_*_DEVICE="${HOST_WRIST_*_DEVICE:-}"` 로 fallback.
  - `robot.env:36,44` `EVAL_WRIST_*_DEVICE="${HOST_WRIST_*_DEVICE:-}"` 로 fallback.
  - `teleop.env:90~95` `WRIST_*_DEVICE="${HOST_WRIST_*_DEVICE:-}"` 로 fallback. 기존 hard-coded `ROBOT_CAMERAS` dict 는 빈값으로 (10_run_teleop 의 `build_robot_cameras_direct` 가 동적 빌드).
  - `host.local.env.example` 신규 (tracked, 가이드 + Jetson/노트북 예시 by-path).
  - `host.local.env` 신규 (gitignored, 노트북 by-path).
  - `.gitignore` 에 `config/lerobot/host.local.env` 추가.
- **결과**: ✅ 32_run_policy.sh + 26_record_left_no_wrist_right.sh 둘 다 카메라 connect 까지 정상 진행. 사용자(작성자) 콘솔 검증 완료.
- **교훈**:
  - 머신 의존 값은 단일 source (host.local.env) 에 모으고 git-ignored. tracked 파일은 fallback 표현만.
  - source 순서가 entry 별로 다양하므로 host.local.env source 도 entry 마다 명시적으로 첫 줄에 호출. lib 함수에 묻으면 entry 의 robot.env source 와 race 가능.
  - codex 권고로 채택한 패턴. 근거 — 변경 위험 작음 / 의도 명확 / 향후 metadata 자동 기록 등 확장 용이.

## 후속 작업 (별건)

- `00_check_hw.sh` + `scripts/lerobot/diagnostics/identify_wrist_cameras.py` 가 갱신 대상을 `teleop.env` 의 `WRIST_*_DEVICE` 가 아니라 `host.local.env` 의 `HOST_WRIST_*_DEVICE` 로 바꾸기.
- `record.env.example` / `robot.env.example` / `teleop.env.example` 를 host.local.env 패턴 반영해 동기화.
- HF dataset push 또는 record 종료 시 dataset_notes / wandb config 에 resolved env (`HOST_WRIST_*_DEVICE`) + git SHA + host id 자동 기록 (codex 권고 — reproducibility 보강).
- `docs/11_LeRobot_볼펜_pick_place.md:192,197` 의 옛 `ZMQ_WRIST_*_DEVICE` 안내 정리.

## 관련 파일/링크

- 운영 가이드: `docs/21_LeRobot_host_local_env.md`
- `scripts/lerobot/lib/host_local_env.sh`
- `scripts/lerobot/lib/common_env.sh`
- `config/lerobot/host.local.env.example`
- `config/lerobot/record.env`, `robot.env`, `teleop.env`
- `scripts/lerobot/32_run_policy.sh`, `20_record_pen.sh`, `23_record_task_session.sh`, `10_run_teleop.sh`
- 관련 hub: [008](./008_record_with_safety_silent_exit.md) (silent fail), 기각 가설 history.
- 도입 commit (2026-05-07 박소연 db9587f5) → 충돌 발생 → 본 hub 의 fix.
