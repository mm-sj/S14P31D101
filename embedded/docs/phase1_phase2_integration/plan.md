# Phase 1 + Phase 2 통합 구현

- **Jira**: S14P31D101-376 (관련)
- **Branch**: challenge
- **Worktree**: /home/gunho/S14P31D101/embedded
- **Status**: Step 1 PASS — policy_daemon에 phase1 액션 통합 구현 시작
- **Last update**: 2026-05-24 06:25 Asia/Seoul

## Goal

YOLO 기반 거친 접근(Phase 1) + ACT 정밀 조작(Phase 2) 를 하나의 파이프라인으로 연결.
성공 기준: 탑캠이 물체를 감지하면 팔이 자동 접근하고, 접근 완료 후 ACT가 정밀 조작까지 수행.

## Locked decisions

- YOLO는 policy_daemon 프로세스 내부에서 실행 — PyTorch 중복 로드 차단 (+624MB → +45MB)
- YOLO는 원본 이미지(640×480)에서 실행, ACT는 ROI 변환 이미지로 추론 — 두 좌표계 독립
- ROI 변환은 apply_roi_patch()가 robot.get_observation() monkey-patch로 처리 (2026-05-24 추가)
- 순차 실행: Phase 1 중 YOLO 로드 → Phase 1 완료 후 del model → Phase 2 ACT 추론
- policy_daemon은 항상 bi_so_follower 빌드, ARM_SIDE env로 단팔/양팔 분기

## Open questions

- Phase 1 완료 조건: _execute_goto 이동 완료 = done으로 처리할지, 아니면 실제 관절 위치 확인할지
- 양팔 동시 Phase 1: 왼팔 감지 완료 / 오른팔 감지 완료 시점이 다를 때 Phase 2 트리거 타이밍
- LEROBOT_ROI_ENABLE 환경변수 — phase1 액션 실행 시 자동으로 설정할지 caller 책임으로 둘지

## Phases

1. **[DONE]** ROI 변환 준비 — apply_roi_patch() policy_daemon _install_safety_patches()에 통합
2. **[DONE]** Step 1 검증 — 탑캠 원본 YOLO + ROI crop 독립 동작 확인 (step1_verify_yolo_roi.py PASS)
3. **[IN PROGRESS]** policy_daemon phase1 액션 — YOLO 내부 로드 + 감지+IDW이동 + 완료 후 del
4. **[TODO]** Phase 1 → Phase 2 핸드오프 — phase1 완료 시 자동 run 트리거
5. **[TODO]** Step 2 좌표 공간 변환 — original ↔ ROI 공간 변환 함수 + 단위 테스트
6. **[TODO]** 통합 e2e 테스트 — 탑캠 감지 → 접근 → ACT 정밀 조작 전체 흐름

## Next action

policy_daemon.py에 `"action": "phase1"` 소켓 핸들러 추가:
- 내부에서 YOLO 로드 (ultralytics lazy import, +45MB)
- NetworkCameraClient로 탑캠 프레임 취득
- YOLO 감지 → cam_xy → IDW → _execute_goto
- 완료 후 del model + gc.collect()
- 반환: {"status": "done", "detections": [...], "side": "left"|"right"|"both"}

## References

- [history.md](./history.md)
- [기존 계획서](../phase1_phase2_integration_plan.md)
- [step1_verify_yolo_roi.py](../../scripts/lerobot/runtime/step1_verify_yolo_roi.py)
- [detect_and_approach.py](../../scripts/lerobot/runtime/detect_and_approach.py)
- [apply_roi_patch.py](../../scripts/lerobot/runtime/apply_roi_patch.py)
