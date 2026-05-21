---
type: plan
status: 대기
owner: KGH
created: 2026-05-10
updated: 2026-05-10
verified: 2026-05-10
parent: ROADMAP
next: policy-daemon-y
---

# ACT 정책 발동 단축 — X 보수적 단축 (B 축소판)

## 목표

`32_run_policy.sh` 실행 ~30s 단축. **카메라 startup gap도 일부 X 범위** (Y와 분담).

## 범위 — B(보조 경로 안정화로 축소)

Y(`policy_daemon.py`)가 **2026-05-10 commit `749027c`로 mode sequence(outing)에 한정 구현됨**. 그러나 다음 경로에서 `32_run_policy.sh`가 여전히 실행됨:

- `POLICY_DAEMON=off` mode sequence (`server.py:75,109,112`)
- **일반 action `/api/robot/command`** (`server.py:403-404`, `policy_runner.py:99,113-114`) — daemon 미전환

→ X의 위험점 #1, #2, #3, #5, #6은 위 두 경로에서 그대로 살아있음. 보조 경로 안정화로 X 축소 진행.

자세한 코드 인용은 [`policy-daemon-y.md`](./policy-daemon-y.md#구현-상태-2026-05-10-commit-749027c-기준).

## 호출 경로 (두 갈래)

- **일반 command 경로**: BE `/api/robot/command` (`be/app/api/robot.py:62-118`) → `jetson_bridge.send_message` → Robot Server command handler → `_execute_policy` (`embedded/network/server.py:215-223`) → `gpu/policy_runner.run_policy` (`embedded/gpu/policy_runner.py:82,96-102`) → shell subprocess `32_run_policy.sh`
- **mode sequence 경로**: Robot Server `_run_policy_step` (`embedded/network/server.py:66-80`) → `32_run_policy.sh` (별도 subprocess)

## 시간 예산 — 검증된 고정 지연 (코드상)

| 출처 | 시간 | 코드 인용 |
|------|------|----------|
| `AUX_CAMERA_SETUP_WAIT_S` 기본값 | 4s | `32_run_policy.sh:573` (`AUX_CAMERA_ARM_ENABLE=true` 시) |
| wrist sender stop sleep | 1s | `:843` |
| top sender stop sleep | 1s | `:852` |
| RealSense `EVAL_FRONT_WARMUP_S` | 3s | `:357` 기본값 |
| wrist `EVAL_WRIST_*_WARMUP_S` | 1s | `:358,363` 기본값 |
| **계 (검증)** | **~10s** | |

## 시간 예산 — 측정 후 채울 가설

미검증 (외부 워크트리 로그 기반 인상). Step 1 실측 후 정정.

| 구간 | 가설 (s) | 검증 방법 |
|------|----------|----------|
| bash → preflight 도달 | ~16 | `date +%s%3N` 로그 |
| record_with_safety.py 부팅 (uv + import + ckpt → CUDA) | ~8 | 동일 |
| RealSense connect | ~4 | 동일 (warmup 포함) |
| UVC wrist connect | ~2 | 동일 |
| **합계 가설** | **~30** | |

## 위험점 (codex 진단 2026-05-10)

| # | 위험점 | 위험도 | 라인 |
|---|--------|--------|------|
| 1 | `pkill` 후 `sleep 1` (sender release 보장 X) | 상 | `32_run_policy.sh:838-844, 846-852` |
| 2 | `on_exit` nohup 재기동 race | 상 | `:716-728` |
| 3 | `print_policy_preflight` SystemExit(0) 삼킴 | 중 | `:582-639` (특히 `:613-615`) |
| 4 | E-STOP polling sleep 0.2 + wait | 상 | `:892-906` → [`e-stop-safety.md`](./e-stop-safety.md) |
| 5 | `pkill -f` 패턴 오탐 | 중~상 | `:840, 849` (Step 3에 통합) |
| 6 | preflight 별도 `uv run python` 호출 | 중 | `:582-583` 정의, `:813-814` 호출 |

## 단축안의 hidden risk (코덱스가 짚음)

- bash + jq + stat로 preflight 대체 → HF cache `refs/main`/`snapshots/`/blobs symlink 구조 가정 깨짐. **Python API 유지 + 결과 캐싱**이 정답
- `sleep 1` → `fuser` polling 대체 → V4L2 wrist엔 OK. **RealSense는 libusb 핸들도 점유** → false negative. **sender sentinel IPC**가 정답
- `AUX_CAMERA_SETUP_WAIT_S=4` 단축 → `kill -0`은 pose 도달 못 봄. 단축 시 arm 충돌. **도달 신호**가 정답

## 작업 step

### Step 1 — 밀리초 timestamp 로그 삽입

- [ ] `32_run_policy.sh` 다음 시점에 `date +%s%3N` 로그
  - 스크립트 시작 / policy preflight 시작·끝 / camera preflight 시작·끝 / aux setup 시작·끝 / sender stop (pkill 직전·직후) / record_with_safety.py 시작 (setsid 직후) / first stdout / RealSense connected / UVC connected / first frame upload (BE 측 수신 별도)
- [ ] 측정 명령: `git rev-parse HEAD > /tmp/measure_commit.txt && bash scripts/lerobot/32_run_policy.sh keys_left | tee /tmp/measure_$(date +%s).log`
- [ ] 1~2회 측정 → [측정 결과](#측정-결과)에 기록
- [ ] codex 리뷰 (logging 위치/형식)

### Step 2 — preflight 캐싱

- [ ] `print_policy_preflight()` Python API 유지
- [ ] 첫 호출 결과를 `outputs/policy_preflight_cache/<repo_hash>.txt`에 저장
- [ ] 두 번째부터 bash가 캐시 mtime 검사 후 사용. 정책 repo 변경 또는 cache > 7일이면 재실행
- [ ] config 실패는 SystemExit(0)으로 삼키지 말고 정확히 전파 (gate 역할)
- [ ] codex 리뷰

### Step 3 — sender release-complete IPC + 식별 정확화

- [ ] `top_to_server.py`/`wrist_to_server.py`에 sentinel
  - SIGTERM 후 release 완료 시 `/tmp/jabis_sender_${name}.released` 생성
  - 시작 시 unlink
- [ ] **RealSense**: `pipeline.stop()` 완료 + libusb 핸들 close 검증 후 sentinel
- [ ] `32_run_policy.sh:838-852` `pkill + sleep 1`을 `pkill + wait_for_sentinel(timeout=5s)` 교체
- [ ] sender 식별: `pkill -f` 대신 pidfile + cmdline 검증 (위험점 #5)
- [ ] sender owner와 인터페이스 합의
- [ ] codex 리뷰

### Step 4 — aux arm 도달 신호

- [ ] `goto_follower_pose.py`에 표준 메시지 (예: `[goto_pose] reached side=<side> error_deg=<x>`) 또는 종료 직후 sentinel
- [ ] `AUX_CAMERA_SETUP_WAIT_S=4` 고정 sleep을 도달 신호 대기로 교체
- [ ] tolerance 초과 시 fail-fast (arm 충돌 방지)
- [ ] codex 리뷰

### Step 5 — 통합 측정 + 회고

- [ ] 모든 step 적용 후 다시 timestamp 측정
- [ ] 절감폭 + 카메라 startup gap 기록
- [ ] Y 착수 여부 팀 회의 시 데이터로 사용

## 카메라 끊김 분담

- **ACT 실행 중 mid-stream**: `record_with_safety.py:524-594` frame mirror patch로 이미 완화 → 정상
- **ACT 시작 시 startup gap**: sender 정지 ~ LeRobot 첫 frame upload 공백 → X Step 3가 일부 단축, Y에서 추가 단축 목표 (미검증)

## 범위 밖

- E-STOP polling 정확도 → [`e-stop-safety.md`](./e-stop-safety.md)

## 리뷰 이력

- 2026-05-10 codex review (32 스크립트): 위험점 6 + hidden risk 3. "IPC 부재가 근본 원인" 결론.
- 2026-05-10 codex advisory (X vs Y): X→Y staged 추천. 첫 step = timestamp 로그.
- 2026-05-10 codex review (docs 구조): 호출 경로 라인 정정, 시간표 "검증" vs "가설" 분리, frame mirror patch 사실 추가, pkill -f 오탐 Step 3에 통합.

## 측정 결과

| 구간 | 1차 (ms) | 2차 (ms) | 비고 |
|------|----------|----------|------|
| (TBD — Step 1 후) | | | |
