# LeRobot host-local 카메라 셋업 가이드

작성일: 2026-05-07
관련 버그: [docs/bug/lerobot/009](./bug/lerobot/009_host_local_camera_paths.md)

이 문서는 **노트북 ↔ Jetson Orin Nano** 등 여러 머신에서 같은 LeRobot 코드를 돌릴 때 wrist 카메라 by-path 가 머신마다 달라서 깨지는 문제를 어떻게 셋업하는지 정리한다. 새 팀원/AI 가 보고 바로 진행할 수 있도록 이 문서만 따라 하면 record/eval/teleop 가 첫 시도에 동작하도록 작성됨.

## TL;DR

```bash
cd "$(git rev-parse --show-toplevel)/embedded"

# 1. host.local.env.example 을 복사
cp config/lerobot/host.local.env.example config/lerobot/host.local.env

# 2. by-path 식별 (인터랙티브 — 카메라 영상 보고 좌/우 라벨링)
./scripts/lerobot/00_check_hw.sh

# 3. config/lerobot/host.local.env 의 두 줄을 위에서 식별한 by-path 로 채움
#    (현재는 사용자가 직접 갱신. 후속 일정에 00_check_hw.sh 가 자동 갱신하도록 확장 예정)
#
#    HOST_WRIST_LEFT_DEVICE=/dev/v4l/by-path/<좌측 wrist by-path>-video-index0
#    HOST_WRIST_RIGHT_DEVICE=/dev/v4l/by-path/<우측 wrist by-path>-video-index0

# 4. 끝. 이제 record/eval/teleop entry 가 host.local.env 의 값을 자동으로 읽음.
./scripts/lerobot/26_record_left_no_wrist_right.sh   # 또는 23, 32, 10 등
```

## 왜 분리했나

- USB by-path 는 PCI/Tegra 컨트롤러 토폴로지에 종속 → **호스트마다 다름**.
- 같은 머신에서도 USB 리피터/허브 추가 시 `0:1.4` → `0:1.4.1` 처럼 한 단계 더 들어감 (cf. [docs/bug/lerobot/008](./bug/lerobot/008_record_with_safety_silent_exit.md)).
- 동일 모델 wrist 카메라 (Microdia U20CAM-720P 2대) 가 펌웨어 시리얼이 같음 (`SN0001`) → udev SYMLINK by serial 로도 unique 매핑 불가 → by-path 의존이 사실상 유일한 안정 키이지만 머신 의존.
- 머신 의존 값을 tracked `*.env` 에 박으면 다른 머신 사용자가 즉시 깨짐 → AGENTS.md "Environment Coupling" 룰 위반.
- 결정: **단일 git-ignored 파일** (`host.local.env`) 에 머신별 by-path 모음. 나머지 tracked `*.env` 들은 그 변수에 fallback 만 둠.

## 파일 구조

| 파일 | 역할 | tracked? |
|---|---|---|
| `config/lerobot/host.local.env` | 머신별 wrist by-path. 호스트마다 다른 값. | ❌ git-ignored |
| `config/lerobot/host.local.env.example` | 형식 + Jetson/노트북 예시 by-path 주석. 새 머신 셋업 시 copy. | ✅ tracked |
| `scripts/lerobot/lib/host_local_env.sh` | host.local.env 전용 source helper. set -a 활성 후 적재. | ✅ tracked |
| `scripts/lerobot/{32,20,23,10}_*.sh` | robot.env / record.env / teleop.env source **직전** 에 host_local_env.sh source. | ✅ tracked |
| `record.env / robot.env / teleop.env` | 머신 의존 device 변수는 `${HOST_WRIST_*_DEVICE:-}` fallback 만 보유. 머신 의존 값 직접 박지 않음. | ✅ tracked |

## 동작 흐름 (entry 시점)

`./scripts/lerobot/32_run_policy.sh ...` (또는 23/26/10) 실행 시:

```
1. entry: source lib/host_local_env.sh
   → HOST_WRIST_LEFT_DEVICE / HOST_WRIST_RIGHT_DEVICE 환경에 적재.

2. entry: source robot.env (또는 record.env / teleop.env)
   → robot.env 안의:
       EVAL_WRIST_LEFT_DEVICE="${HOST_WRIST_LEFT_DEVICE:-}"
     이 source-time 평가됨. 이 시점 HOST_* 가 이미 set 되어 있으므로 값이 채워짐.

3. entry: source lib/common_env.sh
   → 함수 정의 (build_robot_cameras_direct, validate_direct_camera_devices 등).

4. preflight (build_robot_cameras_direct):
   → EVAL_WRIST_LEFT_DEVICE / EVAL_WRIST_RIGHT_DEVICE required 체크 통과.
```

## 호스트별 host.local.env 예시

### 노트북 (USB 리피터 경유, 2026-05-07 작성자 환경 기준)

```env
HOST_WRIST_LEFT_DEVICE=/dev/v4l/by-path/pci-0000:00:14.0-usb-0:2.3.1:1.0-video-index0
HOST_WRIST_RIGHT_DEVICE=/dev/v4l/by-path/pci-0000:00:14.0-usb-0:1.4.1:1.0-video-index0
```

### Jetson Orin Nano (carrier board USB)

```env
HOST_WRIST_LEFT_DEVICE=/dev/v4l/by-path/platform-3610000.usb-usb-0:1.3:1.0-video-index0
HOST_WRIST_RIGHT_DEVICE=/dev/v4l/by-path/platform-3610000.usb-usb-0:2.3:1.0-video-index0
```

(위 Jetson 값은 예시. 실제 값은 본인 Jetson 에서 `ls /dev/v4l/by-path/` 후 카메라 영상 보고 좌/우 라벨링 결과로 갱신.)

## 팀 공유 절차

`host.local.env` 자체는 git-ignored — commit 하지 않는다. 팀원 간 공유는 다음 중 하나:

1. **구글 드라이브** 의 `host.local.env.<hostname>` 사본을 받아 와서 `config/lerobot/host.local.env` 로 복사. (권장 — 머신 셋업 직후 1회)
2. 본인 머신에서 `00_check_hw.sh` 인터랙티브 식별 후 직접 입력.

다음 사람이 같은 머신을 쓸 때는 host.local.env 가 이미 그 값으로 있으니 추가 작업 불필요.

## 셋업 안 됐을 때의 동작

- `host.local.env` 가 없으면 `lib/host_local_env.sh` 가 `[host_local_env][warn]` 출력 후 진행. `HOST_WRIST_*` unset 상태.
- 그 결과 record/eval/teleop entry 의 wrist device 변수가 빈값 → preflight 에서 명확히 fail (e.g. `EVAL_WRIST_LEFT_DEVICE is required for direct camera backend`). silent fail 아님.

## 셋업이 잘 됐는지 확인

```bash
./scripts/lerobot/00_check_hw.sh   # wrist 카메라 영상이 left/right 정상으로 뜨는지

# 또는 짧은 sanity check:
bash -c '
ROOT_DIR=/home/gunho/project/em/embedded
source $ROOT_DIR/scripts/lerobot/lib/host_local_env.sh
set -a
source $ROOT_DIR/config/lerobot/robot.env
set +a
echo "HOST_WRIST_LEFT_DEVICE=$HOST_WRIST_LEFT_DEVICE"
echo "EVAL_WRIST_LEFT_DEVICE=$EVAL_WRIST_LEFT_DEVICE"
[[ -e "$EVAL_WRIST_LEFT_DEVICE" ]] && echo "OK ✓" || echo "MISSING ✗"
'
```

`OK ✓` 가 나오면 record/eval/teleop 모두 동작.

## 알려진 함정

- USB 포트 위치 바꾸면 by-path 변함 → host.local.env 갱신 필요. (cf. [docs/bug/lerobot/008](./bug/lerobot/008_record_with_safety_silent_exit.md))
- USB 리피터/허브 추가 시 by-path 끝에 `.1` 같은 hop 한 단계 추가됨.
- `WRIST_*_DEVICE` 변수가 record.env / robot.env / teleop.env 세 곳에 분산되어 있는 건 legacy. 모두 `${HOST_WRIST_*_DEVICE:-}` fallback 으로 통일됨 (2026-05-07).

## 후속 작업 (별건 일정)

- `00_check_hw.sh` 와 `scripts/lerobot/diagnostics/identify_wrist_cameras.py` 가 갱신 대상을 `teleop.env` 의 `WRIST_*_DEVICE` 가 아니라 `host.local.env` 의 `HOST_WRIST_*_DEVICE` 로 바꾸기.
- *.env.example 동기화 (host.local.env 패턴 안내 포함).
- HF dataset push 시 dataset_notes / wandb config 에 resolved env + git SHA + host id 자동 기록 (학습 reproducibility 보강).

## 변경 이력

- 2026-05-07: 문서 신설. host.local.env 패턴 도입 (009번 hub).
