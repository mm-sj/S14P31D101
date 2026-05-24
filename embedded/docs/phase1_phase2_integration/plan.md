# Phase 1 + Phase 2 통합 구현

- **Jira**: S14P31D101-376 (관련)
- **Branch**: S14P31D101-376-phase1-phase2-integration
- **Worktree**: /home/gunho/S14P31D101/embedded
- **Status**: HOLD — 전시회 전 데이터 재수집 우선. 현재까지 구현 전부 커밋 보존.
- **Last update**: 2026-05-24 19:05 Asia/Seoul

## Goal

YOLO 기반 거친 접근(Phase 1) + ACT 정밀 조작(Phase 2)을 하나의 파이프라인으로 연결.
성공 기준: 탑캠이 물체를 감지하면 팔이 자동 접근하고, 접근 완료 후 ACT가 정밀 조작까지 수행.

## Locked decisions

- YOLO는 1호기 top_yolo_runner 이용 — policy_daemon에서 직접 YOLO 로드 X
- perception 데이터는 server.py WS(port 9000) 구독으로 수신 (_perception_stream_loop)
- 팔 이동은 bus.sync_write smoothstep 직접 사용 (서브프로세스 포트 충돌 회피)
- policy_daemon은 6개 모듈로 분리 (커밋 d9e9b42)
- position_3d null 시: bbox center + 고정 깊이(0.55m)로 cam_xy 추정
- phase1_auto: 마우스 안정 감지 → wm_remove, 키보드 → kboard_create_bimanual 자동 라우팅
- skip_initial_rest_check=True: phase1_auto → ACT 진입 시 rest pose 우회
- ACT inference FPS: Jetson에서 실제 5~6Hz (30Hz 목표 미달) — GPU + 카메라 파이프라인 병목
- 조기 종료 임계값: TASK_STABLE_THRESHOLD=8.0°, TASK_MAX_TIME_S=90s (host.local.env)

## HOLD 이유

전시회 대응을 위해 jetson2_master(시연 환경)로 복귀하고 데이터를 더 깔끔하게 재수집하기로 팀 결정.
이 브랜치의 모든 변경사항은 커밋/push로 보존. 전시회 후 재개 예정.

## 완료된 구현

1. **[DONE]** Bug 017 fix — SHM resource_tracker unregister (shm_transport.py)
2. **[DONE]** phase1 소켓 액션 — YOLO perception → IDW 보간 → 팔 접근 이동 (PASS)
3. **[DONE]** phase1_auto 소켓 액션 — 마우스/키보드 자동 감지 → Phase 1 → Phase 2 핸드오프
4. **[DONE]** perception_history deque — 안정 감지를 위한 최근 10개 스냅샷 이력
5. **[DONE]** skip_initial_rest_check — approach→ACT 직접 진입 (rest detour 제거)
6. **[DONE]** policy_daemon 6모듈 분리 (커밋 d9e9b42)

## 미완료 / 재개 시 우선순위

1. **ACT FPS 병목** — fastpath(n_action_steps=40)는 구현돼 있으나 카메라 파이프라인이 매 스텝 실행됨. 큐 팝 스텝에서 카메라 read 스킵하면 30Hz 가능.
2. **approach pose → ACT 학습 데이터** — 현재 모델은 rest pose 시작 기준. approach 자세에서 시작하는 에피소드 추가 수집 필요.
3. **e2e 통합 테스트** — 단일 마우스 한 개 놓고 phase1_auto 전체 파이프라인 검증.
4. **좌표 정밀도 개선** — lift_offset 튜닝, 접근 정확도 개선.

## References

- [history.md](./history.md)
- [Bug 017](../bug/lerobot/017_shm_color_deleted_by_resource_tracker.md)
- [6개 모듈](../../scripts/lerobot/runtime/) — daemon_config.py, daemon_state.py, policy_runtime.py, phase1_runner.py, stream_loops.py, policy_daemon.py
- 복귀 브랜치: jetson2_master (시연/전시회 환경)
