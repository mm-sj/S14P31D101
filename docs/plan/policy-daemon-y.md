---
type: plan
status: 구현완료(부분)
owner: parksoyeon
created: 2026-05-10
updated: 2026-05-10
verified: 2026-05-10
parent: ROADMAP
prev: act-startup-x
---

# ACT 정책 발동 — Y policy_daemon.py

## 목표

`32_run_policy.sh`의 cold subprocess 패턴 제거 (mode sequence 한정).
- outing mode ACT 발동 ~2분 → ~3~5s (commit `749027c` 측정)
- ACT 시작 시 카메라 startup gap 축소 (idle 5fps BE 송출 — top, wrist_left)
- ACT 실행 중 mid-stream 끊김은 frame mirror patch로 이미 완화됨 (`record_with_safety.py:524-594`)

## 구현 상태 (2026-05-10 commit `749027c` 기준)

**완료**:
- `embedded/scripts/lerobot/runtime/policy_daemon.py` (554줄) 신규
- Unix socket `/tmp/policy_daemon.sock` (`policy_daemon.py:26`)
- PolicyRuntime: 모델/카메라/로봇 warm init 1회 (`:272-336`)
- `_run_lock`으로 정책 동시 실행 방지 (`:423,455`)
- profile 교체 시 기존 close + 새로 init (`:426-433`)
- `_arm_estop_guard` monkey patch — 매 frame ESTOP 체크 (이전 위험점 #4 개선) (`:363-373`)
- E-STOP 두 경로 감지: `/tmp/.estop` + `$ROOT_DIR/../.estop` legacy (`:60-61`)
- idle 5fps 카메라 BE 송출 (top, wrist_left) — `read_latest()` 동시성 (`:467-503`)
- `j2.sh` POLICY_DAEMON=on 시 sender 자동 off (`run_master.py:52,55-56`)
- `server.py:_run_policy_step` daemon Unix socket 호출로 재작성 (`server.py:75-114`)
- bash fallback 제거 (orphan 프로세스 사고 방지)

**잔여 — 후속 과제**:
- **GpuArbiter ActRuntime 미주입** (`server.py:175-177`, `arbiter.py:49`) — daemon이 ACT를 GPU에 상주시키지만 arbiter가 모름 → YOLO + policy 동시 GPU 점유 가능
- **일반 action path 미전환** (`server.py:403-404`, `policy_runner.py:99,113-114`) — daemon은 mode sequence(outing)만. 일반 action `/api/robot/command`는 여전히 `32_run_policy.sh` subprocess 사용
- **arm-right idle stream gap** (`run_master.py:52,55-56` ↔ `j2.sh:13,18`) — `j2.sh`는 R_ARM_CAM 유지 의도지만 `run_master.py`가 daemon-on이면 강제 off로 덮어쓰기 → FE arm-right 카메라 비는 경로
- **SIGTERM 핸들러 없음** (`policy_daemon.py:546-550`) — systemd kill 시 socket 남음, finally 미실행
- **warm init 실패 시 fallback 없음** (`:510, 546, 548`) — daemon 자체 종료
- **profile 교체 시 ~2분 cold start 다시** (`:426-433`)
- **timeout 360s vs episode 300s** — 마진 60s만 (`server.py:90`)
- **자동 cal write 위험** (`record_with_safety.py:38-53`) — `apply_calibration_auto_accept_patch`. 잘못된 cal 파일 시 EEPROM write가 motor bus로 즉시 확장
- **`__annotations__` 직접 할당 우회** (`policy_daemon.py:202-222`) — lerobot 업그레이드 시 깨질 risk
- **`stream_task` cleanup gap** (`:518-528`) — server start 실패 시 정리 안 됨

## 후속 작업 step

**즉시 (시연 전)**:
- [ ] arm-right stream smoke test (`POLICY_DAEMON=on sh j2.sh` 후 FE에서 top/arm-left/arm-right 모두 표시 확인)
- [ ] gap 확인되면 `run_master.py:56` `right_arm_cam` 강제 off 제거 — release blocker

**중기**:
- [ ] GpuArbiter ActRuntime 주입 통합 (`server.py:175-177` TODO 해소)
- [ ] 일반 action path도 daemon으로 전환 (현재 mode sequence 한정)
- [ ] SIGTERM 핸들러 추가 (graceful shutdown + socket cleanup)
- [ ] warm init 실패 시 retry 또는 graceful exit
- [ ] timeout 360s 재검토 (episode 300s + push_to_hub 대비 마진)

**선택적**:
- [ ] `apply_calibration_auto_accept_patch` 안전 검증 (잘못된 cal 파일 거부 로직)
- [ ] `__annotations__` 우회를 lerobot upstream에 PR 제안 (또는 lerobot 버전 고정)

## 리뷰 이력

- 2026-05-10 codex advisory (X vs Y): 미구현 사실 확인. X→Y staged 추천. Y 단독 보류.
- 2026-05-10 codex review (docs 구조): "카메라 끊김 0초" 단정 → "startup gap 축소"로 완화.
- **2026-05-10 codex review (post-`749027c`)**: 구현 완료 확인. 잔여 항목 10개 도출 (위 [구현 상태](#구현-상태-2026-05-10-commit-749027c-기준)). status `보류 → 구현완료(부분)`. owner = parksoyeon (commit author).

## 관련 링크

- 시스템: [`../architecture.md`](../architecture.md)
- 선행 작업: [`act-startup-x.md`](./act-startup-x.md)
- 결정 이력: [`../ROADMAP.md` §9](../ROADMAP.md#9-결정-이력-append-only)
