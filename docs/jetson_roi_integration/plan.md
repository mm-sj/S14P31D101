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
- **Status**: Phase 1 logic 완료 + Jetson 실 환경 **F2 검증 완료** (PASS 2회 + RAISE 1회). 다음 = **F1 검증 (카메라 SHM 살려야)** — 환경 정리 중 (Step 6/9).
- **Last update**: 2026-05-19 20:53 Asia/Seoul

## Goal

본 sprint (S14P31D101-368) 에서 만든 ROI 변환 dataset 학습 모델을 Jetson 통합환경 (camera_daemon + policy_daemon + ShmCameraAdapter) 으로 안전히 이전. 성공 조건: ROI 학습 모델 추론 시 입력 frame 이 학습 시와 byte-level 동일 (또는 검증 가능한 분포 격차 내) — **학습-추론 mismatch 로 모델 망가지지 않음**.

## Locked decisions

- ROI 처리는 cv2.INTER_LINEAR 사용 (offline ffmpeg + online cv2 동일 backend) — golden frame test PSNR 60dB 검증됨.
- codec default = av1_nvenc (NVIDIA HW AV1, ratio 0.489, 5분/dataset) — `reference_lerobot_codec_postprocess.md` 메모리 + `codec_comparison_summary.json` 참조.
- IMAGENET_MEAN padding 색 mismatch 는 important 수준 (~11% 영역, 학습 가능 범위) — 후속 fix.
- ROI 모드 명명 = 사용자 기준 (카메라 시점의 거울상): roi-half-left = 사용자 왼팔 = image right + CW. 코드 변수 `HALF_ROI_LEFT/RIGHT` 도 같은 규칙.
- record_with_safety.py 의 patch 순서 (apply_camera_daemon_patch → apply_roi_patch) OK — 절대 바꾸지 말 것.
- **policy_daemon.py 의 F1 적용 위치**: `apply_frame_upload_patch()` 직후 (라인 455 다음). 외부 stream/upload 은 raw 유지, policy 입력만 ROI. Codex 권고 + record_with_safety.py 패턴과 일관 (2026-05-19 stitch 로 확정).
- **F2 fail-fast 위치**: `policy_daemon.py` 가장 안쪽 (`_load_runtime_env` 직후 / `apply_roi_patch()` 직전). profile env 선택 메커니즘이 코드 추적으로 안 잡혀서, 가장 안쪽에서 한 번만 verify 하는 게 안전 (run_master.py / j2.sh 단에서 막으면 우회 가능).
- **좌우/회전 매핑은 절대 변경 X**: `apply_roi_patch.py:55-56` 상수 (HALF_ROI_LEFT x=320 / HALF_ROI_RIGHT x=80), `apply_roi_patch.py:72-75` 회전 (CW/CCW), `apply_roi_patch.py:52-66` 주석 모두 "사용자 기준" 으로 박혀있음. F1/F2 작업은 이 매핑을 절대 건드리지 않음.

## Open questions

- profile env (`eval_{profile}.env`) 선택 메커니즘 코드 위치 — be/fe 가 어디서 어떻게 profile 명을 골라 `run_master.py` 로 넘기는지 (F2 fail-fast guard 가 막을 attack surface 전체 확인용).
- Jetson aarch64 용 ffmpeg static binary (libsvtav1/av1_nvenc 포함) 어디서 받나? BtbN 의 linux64 는 x86_64 만. → 별도 호스트 후처리 + hub push 후 Jetson download 우회로 충분?
- IMAGENET_MEAN fix 시 dataset 재변환 필요. 이미 학습된 모델 (la1_halfL_ep30, lab1to4_halfL_ep20) 도 재학습 vs 그냥 유지?

## Phases

1. **[DONE]** Phase 0 — 분석 + Codex review + docs 작성 — 2026-05-19. 산출물: `docs/yolo_lerobot/jetson_integration.md`, 본 plan/history. 핵심 발견: policy_daemon ROI patch 누락 (critical).
2. **[DONE]** Phase 1 (Critical) — F1 (policy_daemon apply_roi_patch 추가) + F2 (모델↔env mismatch fail-fast). 2026-05-19 Codex 페어 리뷰 거쳐 적용 완료, unit test 11/11 통과. 좌우/회전 매핑은 안 건드림 (Locked decisions 참조).
3. **[TODO]** Phase 2 (Important) — F3 (IMAGENET_MEAN shared RGB constant) + F4 (half ROI golden frame test) + F5 (ShmCameraAdapter.color_mode public attr).
4. **[TODO]** Phase 3 (Nice-to-have) — F6 (apply_roi_patch debug log) + F7 (unknown CAM_MODE fail-fast) + F8 (bimanual right-front 대응).
5. **[TODO]** Phase 4 — Jetson 5분 체크리스트 검증 + 통합 테스트 (record_with_safety + policy_daemon 양쪽).

## Next action — Step 6 (F1 검증) 진입 단계

### 진척도 (전체 9 단계)

```
[1] 코드 작성 (F1+F2)                        ✅
[2] 노트북 unit test (F2 11/11)              ✅
[3] git push (5 commits + archive 1 commit)  ✅
[4] Jetson 2호기 시연 브랜치 워크트리 셋업    ✅
[5] Jetson F2 검증 (logic gate)              ✅ ← PASS 2회 + RAISE 1회 (2026-05-19 17~20:53)
[6] Jetson F1 검증 (ROI crop 실 동작)        🟡 ← 카메라 SHM 살리는 단계 중
[7] Phase 2 (F3/F4/F5 Important)             ⏳
[8] Phase 3 (F6/F7/F8 Nice-to-have)          ⏳
[9] 시연                                     ⏳
```

### Step 6 세부 흐름

1. **환경 정리** — 친구 j2.sh 떠있으면 종료. 현재 친구 미사용 + 사용자 단독 사용 가능 상태. D456 stale lock 확인.
2. **시연 브랜치 j2.sh 단독 가동** — `cd ~/S14P31D101-212-test-jetson_demo-001-qa && ./j2.sh`. camera_daemon 자동 띄워서 SHM 3개 publish.
3. **SHM 3개 확인** — `ls /dev/shm/camera_top /dev/shm/camera_arm-left /dev/shm/camera_arm-right` 셋 다 보여야.
4. **halfL eval env 준비** — 현재 production/ 에 halfL 모델의 eval env **없음** (전부 masked_act 계열). 사용자 학습한 halfL 모델의 eval_*.env 만들어야 (또는 노트북에서 push).
5. **F1 검증 = run 명령** — `{"action":"run","profile":"<halfL_profile>","task_id":"verify"}` → 응답 + `/tmp/j2.log` 에 `[roi_patch] ✓ active cam_mode=roi-half-left` + `[adapter:front→top]` 로그 떠야.
6. **시각화** — raw frame vs ROI 처리된 frame imwrite + scp 로 노트북 가져와 비교.
7. **cleanup** — 시연 후 archive 또는 정리.

### Jetson 환경 현재 상태 (Step 5 시점 확인)

- **워크트리 (2호기)**: `~/S14P31D101-212-test-jetson_demo-001-qa` (시연 브랜치), `~/S14P31D101` (release).
- **host.local.env**: 시연 브랜치 워크트리에 symlink 박힘 (`~/S14P31D101/embedded/config/lerobot/host.local.env` → 시연). `EVAL_WRIST_RIGHT_DEVICE` 등 host-specific 값 OK.
- **policy_daemon**: 떠있음 (PID 21883/21889, socket `/tmp/policy_daemon.sock`). status = idle (`profile: null, ready: false`).
- **camera_daemon**: 떠있지 않음 → SHM 3개 다 없음 → F1 검증 막혀있음.
- **production eval_*.env 목록**: bm_remove, buds_remove, card_remove, kboard_create_bimanual, kboard_creat, wm_remove (전부 masked_act 계열).

### 검증 진행 기준선 (메모리에서 plan.md 로 옮긴 핵심 룰)

- **로봇팔 좌우 = 사용자 기준** (카메라 시점 거울상): 사용자 왼팔 = image right (x=320~560) + CW. 사용자 오른팔 = image left (x=80~320) + CCW. `apply_roi_patch.py:55-56, 72-75` 절대 변경 X.
- **Jetson 2호기 = gunho@192.168.100.230**, `~/S14P31D101-...` 워크트리들. SHM 카메라/로봇팔 연결됨. archive 가이드는 2026-05-19 갱신 (`docs/archive/jetson_ssh_setup_guide.md`).
- **destructive 명령은 사용자가 직접 실행** — rm -rf 같은 거 Claude 자동 X.
- **VSCode 터미널 paste 80자 wrap** — 긴 명령은 변수로, heredoc 회피.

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
