# Jetson ROI Integration

- **Jira**:
  - origin sprint (완료): S14P31D101-368 (ROI dataset 학습/추론), S14P31D101-370 (docs hand-off)
  - 통합/시연 (진행 중): S14P31D101-212 (로봇+인식+음성 통합 테스트 케이스) + 동반 S14P31D101-214 (시연 직전 smoke test 스크립트)
- **Branches**:
  - origin sprint: S14P31D101-368-feat-yolo_mask-001-em (em 머지 완료)
  - 통합/시연: S14P31D101-212-test-jetson_demo-001-qa (master 기반)
- **Worktrees**:
  - 통합/시연: ~/S14P31D101-212-test-jetson_demo-001-qa (Jetson 2호기)
  - release: ~/S14P31D101 (참고용, 팀원이 halfL 마이그레이션 일부 진행)
- **Status**: 발표 D-Day (2026-05-21 09:00). Phase 2 진입 — 사용자가 중대 변경 명시: card_w1 새 모델 + game 통합 (game_mode_bimanual) + knock 신규 task (focus 졸음 watchdog). production env 4건 변경/신규 + server.py MODE_STEPS["game"] 단일화 + focus knock 흐름 통합 필요. Codex 작업 우선순위 review 위임 중.
- **Last update**: 2026-05-21 03:58 Asia/Seoul

## Goal

본 sprint (S14P31D101-368) 에서 만든 ROI 변환 dataset 학습 모델을 Jetson 통합환경 (camera_daemon + policy_daemon + ShmCameraAdapter) 으로 안전히 이전. **사용자 의도** (2026-05-19 21:00) : "팀원 코드 망가뜨리지 않고 평소대로 실행하면 알아서 카메라가 모델에 맞게 ROI 처리되어야 함" — production/eval_*.env 의 POLICY_REPO_ID 토큰(halfL/halfR/roi) 만 보고 자동으로 적절한 ROI 모드 활성. 성공 조건: ROI 학습 모델 추론 시 입력 frame 이 학습 시와 byte-level 동일.

## Locked decisions

- ROI 처리는 cv2.INTER_LINEAR 사용 (offline ffmpeg + online cv2 동일 backend) — golden frame test PSNR 60dB 검증됨.
- codec default = av1_nvenc (NVIDIA HW AV1, ratio 0.489).
- IMAGENET_MEAN padding 색 mismatch 는 important 수준 (~11% 영역) — 후속 fix.
- ROI 모드 명명 = 사용자 기준 (카메라 시점의 거울상): roi-half-left = 사용자 왼팔 = image right + CW. `apply_roi_patch.py:55-56, 72-75` 상수 + 주석 모두 "사용자 기준". F1/F2 작업은 절대 건드리지 않음.
- record_with_safety.py 의 patch 순서 (apply_camera_daemon_patch → apply_roi_patch) 절대 변경 X.
- **policy_daemon.py F1 적용 위치**: `_install_safety_patches()` 안. apply_camera_daemon + frame_upload 직후 apply_roi_patch().
- **policy_daemon.py F2 위치**: `_load_runtime_env` 직후 / `apply_roi_patch()` 직전. PolicyRuntime.__init__ + _load_to_cache 두 곳.
- **F2 정책 (2026-05-19 21:00 확장)**: 두 단계.
  1. `_auto_derive_roi_env_from_model(env, profile)` — env 에 LEROBOT_ROI_ENABLE/CAM_MODE 미명시면 POLICY_REPO_ID 토큰(halfL/halfR/roi) 보고 자동 setdefault. 명시되어있으면 안 건드림.
  2. `_validate_roi_env_guard(env, profile)` — 자동 추론 후에도 mismatch 면 RAISE (cross-wire 방어 그대로 유지).
- **apply_roi_patch dynamic env 평가 (2026-05-19 21:30 확장)**: patched 함수가 매 호출마다 `_is_enabled()` + `_cam_mode()` 평가. closure 캡처 안 함 → hot-swap 시 mode 변경 즉시 반영. Phase 2+ Codex 한계 해결.

## Open questions

- **[CRITICAL]** boot 시 ShmCameraAdapter [top] 10s 초과 SHM 접속 실패 — `/dev/shm/camera_*` 가 보이지 않는 상태. camera_daemon 은 30fps 캡처 로그 정상 출력 중. SHM 이름 규약 (camera_top 아닐 수도) 또는 두 개의 j2.sh + policy_daemon 동시 가동에 따른 경쟁 의심.
- profile env (`eval_{profile}.env`) 선택 메커니즘 코드 위치 — be/fe 에서 어떻게 profile 명을 정함.
- Jetson aarch64 용 ffmpeg static binary (libsvtav1/av1_nvenc 포함) 출처.
- IMAGENET_MEAN fix 시 dataset 재변환 + 기존 모델 재학습 필요?

## Phases

1. **[DONE]** Phase 0 — 분석 + Codex review + docs 작성 (2026-05-19).
2. **[DONE]** Phase 1 — F1 (apply_roi_patch 호출 추가) + F2 (mismatch fail-fast). unit test 11/11. Codex 페어 리뷰 거쳐 적용.
3. **[DONE]** Phase 1.5 (2026-05-19 21:00~21:30) — 사용자 의도 변경으로 추가 보강:
   - F2 → auto-derive + validate 두 단계 (env 미명시 시 모델 토큰 기반 자동 setdefault). unit test 11/11 PASS.
   - apply_roi_patch → dynamic env 평가 (patched 함수가 매번 _is_enabled/_cam_mode 호출, hot-swap 대응).
   - debug dump hook (`LEROBOT_ROI_DEBUG_DUMP_DIR` env 박혀있으면 raw/roi/combined PNG 저장, 처음 N번만).
4. **[IN PROGRESS]** Phase 2 — Jetson 실 환경 F1 검증. **camera SHM 접속 실패에서 막힘** (Open question 1번). 진단 + fix 후 raw vs ROI PNG dump 로 시각 검증.
5. **[TODO]** Phase 3 (Important) — F3 (IMAGENET_MEAN shared RGB constant) + F4 (half ROI golden frame test) + F5 (ShmCameraAdapter.color_mode public attr).
6. **[TODO]** Phase 4 (Nice-to-have) — F6 (apply_roi_patch debug log) + F7 (unknown CAM_MODE fail-fast) + F8 (bimanual right-front 대응).
7. **[TODO]** Phase 5 — 5분 체크리스트 + 통합 테스트.

## Next action

**우선순위 1: camera SHM 접속 실패 진단 + 환경 정리**

```
[1] 떠있는 process 정리 (2개의 j2.sh + policy_daemon)
    pgrep -af "j2.sh|policy_daemon|run_master|camera_daemon" 으로 PID 확인 후 kill.
[2] /dev/shm 안 camera_daemon 의 실제 SHM 이름 확인
    ls /dev/shm/ | grep -iE "camera|cam_|shm" — camera_top 이 아닐 가능성.
[3] camera_daemon 의 SHM 명명 규약 코드 추적
    embedded/vision/camera_daemon.py + camera_client.py + lerobot_camera_adapter.py.
[4] 단일 j2.sh 깨끗 재시작 후 SHM 접속 verify
    LEROBOT_ROI_DEBUG_DUMP_DIR=/tmp/roi_debug LEROBOT_ROI_DEBUG_DUMP_MAX=5 bash ./j2.sh
[5] policy_daemon.sock 생성 + SHM 접속 OK 확인 후 socket 호출:
    echo '{"action":"run","profile":"card_remove","task_id":"verify"}' | nc -U /tmp/policy_daemon.sock
[6] j2.log 에서 다음 로그 확인:
    - [roi_auto] profile='card_remove' ... auto-derived LEROBOT_ROI_ENABLE=true, LEROBOT_CAM_MODE=roi-half-left
    - [roi_patch] ✓ installed (dynamic ROI gated by env) — 이미 떴음
    - [adapter:front→top] camera_daemon 연결 성공
    - [roi_debug] front ... → roi (480,640,3)
[7] /tmp/roi_debug/ 안 PNG 확인 (raw / roi / combined). Jetson GUI 에서 eog 또는 xdg-open 으로 비교.
[8] 검증 OK 면 시연 production/eval_card_remove.env 변경분 (halfL 모델로 한 줄) commit 여부 결정.
```

### 현재 진척도 (전체 9 단계)

```
[1] 코드 작성 (F1+F2)                        ✅
[2] 노트북 unit test (F2 11/11)              ✅
[3] git push (5 commits + archive 1)         ✅
[4] Jetson 2호기 시연 브랜치 워크트리 셋업    ✅
[5] Jetson F2 검증 (logic gate)              ✅ (PASS 2회 + RAISE 1회)
[5.5] Auto-derive 보강 + dynamic patch       ✅ (2026-05-19 21:00~21:30, unit test 11/11)
[6] Jetson F1 검증 (ROI crop 실 동작)        🟡 ← **camera SHM 접속 실패에서 막힘**
[7] Phase 2 (F3/F4/F5 Important)             ⏳
[8] Phase 3 (F6/F7/F8 Nice-to-have)          ⏳
[9] 시연                                     ⏳
```

### 변경된 파일 (uncommitted)

```
embedded/scripts/lerobot/runtime/policy_daemon.py       # _auto_derive_roi_env_from_model 신규 함수 + 두 호출 위치(540, 1069) 직전에 호출 추가
embedded/scripts/lerobot/runtime/apply_roi_patch.py     # apply_roi_patch _is_enabled() 게이트 제거 + patched 안에서 매번 평가 + _process 안에서 cam_mode_now 매번 평가 + _maybe_dump_debug 신규 함수
embedded/config/lerobot/production/eval_card_remove.env # POLICY_REPO_ID 한 줄: masked → halfL (release 와 동일)
```

다 syntax check PASS. unit test (F2 auto-derive + validate) 11/11 PASS.

### 검증 진행 기준선

- **로봇팔 좌우 = 사용자 기준**: 사용자 왼팔 = image right (x=320~560) + CW. 사용자 오른팔 = image left (x=80~320) + CCW. 절대 변경 X.
- **Jetson 2호기 = gunho@192.168.100.230**.
- **destructive 명령은 사용자가 직접 실행** — Claude 가 자동 실행 X.
- **VSCode 터미널 paste 80자 wrap** — 긴 명령은 변수로, heredoc 회피.

## References

- [history.md](./history.md) — 전체 timeline
- [docs/yolo_lerobot/jetson_integration.md](../yolo_lerobot/jetson_integration.md) — 통합 가이드 풀버전
- MR #283: https://lab.ssafy.com/s14-final/S14P31D101/-/merge_requests/283
