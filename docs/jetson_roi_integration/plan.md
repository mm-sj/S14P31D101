# Jetson ROI Integration

- **Jira**:
  - origin sprint (완료): S14P31D101-368 (ROI dataset 학습/추론), S14P31D101-370 (docs hand-off)
  - 통합/시연 (진행 중): S14P31D101-212 (로봇+인식+음성 통합 테스트 케이스) + 동반 S14P31D101-214 (시연 직전 smoke test 스크립트)
- **Branches**:
  - origin sprint: S14P31D101-368-feat-yolo_mask-001-em (em 머지 완료)
  - 통합/시연: S14P31D101-212-test-jetson_demo-001-qa (master 기반, fe/be/em 모두 머지된 상태 검증)
- **Worktrees**:
  - origin sprint: /home/gunho/project/master_yolo
  - 통합/시연: /home/gunho/project/jetson_demo
- **Status**: Phase 0 완료 — Phase 1 Critical fix (F1 policy_daemon apply_roi_patch) 작업 시작 단계, jetson_demo 브랜치에서 F1+F2 진행 + Jetson 5분 체크리스트 시연
- **Last update**: 2026-05-19 (jetson_demo 시연 브랜치 생성)

## Goal

본 sprint (S14P31D101-368) 에서 만든 ROI 변환 dataset 학습 모델을 Jetson 통합환경 (camera_daemon + policy_daemon + ShmCameraAdapter) 으로 안전히 이전. 성공 조건: ROI 학습 모델 추론 시 입력 frame 이 학습 시와 byte-level 동일 (또는 검증 가능한 분포 격차 내) — **학습-추론 mismatch 로 모델 망가지지 않음**.

## Locked decisions

- ROI 처리는 cv2.INTER_LINEAR 사용 (offline ffmpeg + online cv2 동일 backend) — golden frame test PSNR 60dB 검증됨.
- codec default = av1_nvenc (NVIDIA HW AV1, ratio 0.489, 5분/dataset) — `reference_lerobot_codec_postprocess.md` 메모리 + `codec_comparison_summary.json` 참조.
- IMAGENET_MEAN padding 색 mismatch 는 important 수준 (~11% 영역, 학습 가능 범위) — 후속 fix.
- ROI 모드 명명 = 사용자 기준 (카메라 시점의 거울상): roi-half-left = 사용자 왼팔 = image right + CW. 코드 변수 `HALF_ROI_LEFT/RIGHT` 도 같은 규칙.
- record_with_safety.py 의 patch 순서 (apply_camera_daemon_patch → apply_roi_patch) OK — 절대 바꾸지 말 것.

## Open questions

- `policy_daemon.py` 의 ROI patch 적용 위치: `apply_camera_daemon_patch()` 직후 vs `apply_frame_upload_patch()` 직후? Codex 권고 = upload_patch 직후 (외부 stream/upload raw 유지).
- Jetson aarch64 용 ffmpeg static binary (libsvtav1/av1_nvenc 포함) 어디서 받나? BtbN 의 linux64 는 x86_64 만. → 별도 호스트 후처리 + hub push 후 Jetson download 우회로 충분?
- IMAGENET_MEAN fix 시 dataset 재변환 필요. 이미 학습된 모델 (la1_halfL_ep30, lab1to4_halfL_ep20) 도 재학습 vs 그냥 유지?
- ROI 모델 ↔ env mismatch fail-fast 위치: policy_daemon, 33_run_policy_roi.sh, run_policy_pick.sh 중 어디?

## Phases

1. **[DONE]** Phase 0 — 분석 + Codex review + docs 작성 — 2026-05-19. 산출물: `docs/yolo_lerobot/jetson_integration.md`, 본 plan/history. 핵심 발견: policy_daemon ROI patch 누락 (critical).
2. **[TODO]** Phase 1 (Critical) — F1 (policy_daemon apply_roi_patch 추가) + F2 (모델↔env mismatch fail-fast) — 팀원 작업, 사용자 모델 망가짐 즉시 차단.
3. **[TODO]** Phase 2 (Important) — F3 (IMAGENET_MEAN shared RGB constant) + F4 (half ROI golden frame test) + F5 (ShmCameraAdapter.color_mode public attr).
4. **[TODO]** Phase 3 (Nice-to-have) — F6 (apply_roi_patch debug log) + F7 (unknown CAM_MODE fail-fast) + F8 (bimanual right-front 대응).
5. **[TODO]** Phase 4 — Jetson 5분 체크리스트 검증 + 통합 테스트 (record_with_safety + policy_daemon 양쪽).

## Next action

`/home/gunho/project/jetson_demo` 워크트리 (branch S14P31D101-212-test-jetson_demo-001-qa, master 기반) 에서 Phase 1 시작:

1. F1: `policy_daemon.py:454` 에 `apply_roi_patch()` 호출 추가 — `docs/yolo_lerobot/jetson_integration.md` section 6 F1 의 코드 패턴 그대로.
2. F2: ROI 모델 ↔ env mismatch fail-fast guard.
3. fe/be 와 함께 돌리는 통합 시연 (master HEAD 상태) — Jetson 5분 체크리스트 + S14P31D101-214 smoke test 산출물.

시연 브랜치 정책: 정식 룰 (feature → part → master) 의 예외. master 기반 분기 + upstream 해제 상태. MR target 결정 (또는 cherry-pick 으로 fix 만 em 에 보낼지) 은 시연 후 결정.

## References

- [history.md](./history.md)
- [docs/yolo_lerobot/jetson_integration.md](../yolo_lerobot/jetson_integration.md) — 통합 가이드 풀버전 (~430 라인, 9 섹션)
- [docs/yolo_lerobot/plan.md](../yolo_lerobot/plan.md) — origin sprint 진행
- [docs/yolo_lerobot/history.md](../yolo_lerobot/history.md) — origin sprint timeline
- [distribution_gap_summary.json](../yolo_lerobot/samples/distribution_gap_summary.json) — PSNR 42.1/SSIM 0.9911/ratio 0.735
- [codec_comparison_summary.json](../yolo_lerobot/samples/codec_comparison_summary.json) — av1_nvenc best balance
- MR #283: https://lab.ssafy.com/s14-final/S14P31D101/-/merge_requests/283
- Codex review: job `task-mpbon9tf-37dbcy`, session `019e3cde-ce8d-7a73-a9c6-0d6daddce835`
