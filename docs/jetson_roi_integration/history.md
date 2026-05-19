# History — jetson_roi_integration

## 2026-05-19 15:18 Asia/Seoul — 통합/시연 브랜치 셋업

- 사용자 결정: be/fe/em 모두 머지된 master 상태 위에서 통합 테스트 + 발표 시연을 한 브랜치로 진행. 정식 룰 (feature → part → master) 의 예외 — 단일 파트 변경분이 아니라 cross-part integration 검증이라 master 기반 분기가 맞는다는 판단.
- Jira 재사용 (번다운 보호): 신규 ticket 만들지 않고 기존 자기 할당 ticket 두 개를 묶어 사용.
  - **S14P31D101-212** (로봇+인식+음성 통합 테스트 케이스, SP=3) — 1차 ticket. description 보강 (Jetson ROI 학습 모델 추론 통합 + S14P31D101-214 산출물 동반 명시).
  - **S14P31D101-214** (시연 직전 smoke test 스크립트, SP=3) — 동반 ticket. 본 브랜치 산출물에 포함.
  - 둘 다 transition: "해야 할 일" → "진행 중" (transition id 21).
- Worktree: `git worktree add -b S14P31D101-212-test-jetson_demo-001-qa /home/gunho/project/jetson_demo origin/master`. upstream 은 `git branch --unset-upstream` 으로 origin/master tracking 해제 (시연 브랜치를 master pull 로 오염시키는 사고 방지).
- 브랜치 접미사 `-qa`: 212/214 parent 가 QA epic (S14P31D101-209) 인 점 반영. git_branch.md 정식 룰엔 없는 접미사지만, 시연 브랜치 자체가 예외 케이스.
- Next: F1 (policy_daemon apply_roi_patch) 부터 jetson_demo 워크트리에서 작업. fe/be 데몬과 함께 돌려가며 통합 검증.

## 2026-05-19 06:22 Asia/Seoul

- Plan 생성. Goal: 본 sprint S14P31D101-368 의 ROI dataset 학습 모델을 Jetson 통합환경 (camera_daemon + policy_daemon + ShmCameraAdapter) 으로 안전히 이전. **학습-추론 입력 분포 일관성 유지가 성공 조건**.
- 사용자 핵심 우려: "열심히 크롭 리사이징해서 모델 만들어놨더니 정작 카메라는 풀화면 다보여줘서 모델 고장내면 안되는거니까" — Codex review 가 이 우려를 정확히 적중 (아래 critical risk).
- Source: 본 sprint conversation (Jetson integration 검토 요청) + Codex review (job `task-mpbon9tf-37dbcy`, session `019e3cde-ce8d-7a73-a9c6-0d6daddce835`).
- 산출물:
  - `docs/yolo_lerobot/jetson_integration.md` 작성 (~430 라인, 9 섹션). 팀원/그쪽 AI 가 환경 구축 시 first read.
  - 본 plan.md + history.md (work-plan 형식 hand-off).
- Branch: S14P31D101-368-feat-yolo_mask-001-em (origin sprint commit 됨). 후속 fix 는 새 branch + 새 Jira ticket.

### Codex review 검증 결과 (4가지 통합 위험)

1. **ShmCameraAdapter 색공간**: SHM = BGR HWC uint8 (`vision/camera_sources.py:45`). ShmCameraAdapter 가 LeRobot config `color_mode=RGB` (default) → `cv2.COLOR_BGR2RGB` 변환 후 return (`lerobot_camera_adapter.py:192-196`). → **Jetson SOFollower 의 관측 frame = RGB HWC uint8** (default).
2. **shape 검증**: `SOFollower.observation_features` = (H,W,3) (`so_follower.py:71-78`). apply_roi_patch output = (480,640,3) 통일 (`lib/roi_preprocess.py:18-45`). LeRobot `validate_frame()` 가 (H,W,C)/(C,H,W) 만 검사. → 현재 config (640×480) 한 **OK**. 단 1280×720 같은 config 로 바뀌면 fail 가능.
3. **patch 호출 순서**: `record_with_safety.py:955-974` 는 apply_camera_daemon_patch → apply_roi_patch 순서 **OK**. **그러나 `policy_daemon.py:454` 는 apply_camera_daemon_patch 만 있고 apply_roi_patch 호출 없음** → critical.
4. **다른 SHM consumer 영향**: top_yolo_runner (`top_yolo_runner.py:82-106`), wrist_to_server (`wrist_to_server.py:49-67`), CameraClient 계열 모두 SOFollower 거치지 않음 → ROI patch 영향 **X**. raw frame 그대로.

### 🚨 critical risk (즉시 fix 필요)

**`policy_daemon.py:454`** 에 `apply_roi_patch()` 호출 누락. Jetson 의 `j2.sh:8` default = `POLICY_DAEMON=on` → 실사용 추론 경로는 policy_daemon. ROI 학습 모델 추론 시 **카메라 raw 풀화면 그대로 들어가 모델 망가짐**.

Fix 위치 (Codex 권고): `apply_camera_daemon_patch()` 이후, `apply_frame_upload_patch()` 이후 (외부 stream/upload raw 유지, policy 입력만 ROI). 코드 패턴:

```python
# policy_daemon.py
from record_with_safety import apply_camera_daemon_patch, apply_frame_upload_patch
try:
    from apply_roi_patch import apply_roi_patch
except ImportError:
    apply_roi_patch = None
...
apply_camera_daemon_patch()
apply_frame_upload_patch()
if apply_roi_patch is not None:
    apply_roi_patch()  # env LEROBOT_ROI_ENABLE 안 켜져 있으면 no-op
```

### IMAGENET_MEAN padding 색 mismatch (important)

- offline (학습) `60_make_processed_dataset.py:79`: `IMAGENET_MEAN_BGR = "0x677a83"` (ffmpeg pad color).
  - ffmpeg color hex = **RGB 표기**. `0x67=103, 0x7a=122, 0x83=131` → **RGB(103, 122, 131)**.
- 추론 (half ROI) `apply_roi_patch.py:57`: `IMAGENET_MEAN_BGR_TUPLE = (103, 116, 123)` (BGR 명시).
- ShmCameraAdapter 가 RGB frame 반환 → `np.full(..., (103,116,123), uint8)` 로 RGB frame 에 BGR mean 그대로 채움 → 채널 swap.
- 영역: half ROI 의 letterbox padding 약 **11.25%** (54px × 640 / 480 × 640).
- 영향: `distribution_gap_summary.json` 측정값 (PSNR 42.1dB, SSIM 0.9911, ResNet18 ratio 0.735) 기준 모델 즉시 망가뜨릴 수준은 아니지만, half 모드 학습/추론 일관성 목표에 어긋남.
- Fix 안: `lib/roi_preprocess.py` 에 shared `IMAGENET_MEAN_RGB`/`IMAGENET_MEAN_BGR` 상수 + `imagenet_mean_for_array(color_mode)` 함수. `60_make` ffmpeg color hex 도 `0x7b7467` (=RGB(123,116,103)) 으로 수정 + dataset 재변환.

### ShmCameraAdapter.color_mode public attribute 누락 (important)

- `policy_daemon.py:1307-1311` 의 idle stream 흐름이 `cam_obj.color_mode` 를 보고 RGB→BGR 변환 시도.
- 현재 ShmCameraAdapter 는 `_color_mode_is_rgb` (internal) 만 있음. public attr 없어서 idle stream 의 색공간 추정 잘못.
- Fix: `lerobot_camera_adapter.py:__init__` 에 `self.color_mode = config.color_mode` 추가.

### 환경 가이드 핵심

- env: `LEROBOT_ROI_ENABLE=true` + `LEROBOT_CAM_MODE=roi-half-left|roi-center|roi-half-right` (학습 모델 이름과 일치).
- 모델↔모드 매핑: `*_halfL_act_*` → `roi-half-left`, `*_halfR_act_*` → `roi-half-right`, `*_roi_act_*` → `roi-center`.
- BtbN static ffmpeg (libsvtav1/av1_nvenc 포함) 은 **linux64 (x86_64) 만**. Jetson aarch64 는 별도 빌드 필요. 임시 우회: 별도 호스트 후처리 + hub push → Jetson download.
- 검증 시점 핵심 로그 키워드 (있어야 함):
  - `[camera_daemon_patch] make_cameras_from_configs patched`
  - `[camera_daemon_patch] local rebind: ...`
  - `[roi_patch] ✓ active cam_mode=roi-half-left`
  - `[adapter:front→top]`

### 우선순위 별 Fix list

**Critical**:
- F1: policy_daemon.py apply_roi_patch() 호출 추가
- F2: ROI 모델 ↔ env mismatch fail-fast guard (POLICY_REPO_ID 이름 / LEROBOT_CAM_MODE / LEROBOT_ROI_ENABLE 정합성 검증)

**Important**:
- F3: IMAGENET_MEAN shared RGB constant 통일 + dataset 재변환
- F4: half ROI golden-frame test (ffmpeg offline vs apply_roi_patch in-memory PSNR 비교)
- F5: ShmCameraAdapter.color_mode public attr

**Nice-to-have**:
- F6: apply_roi_patch 첫 frame debug log (before/after shape/dtype/cam_key/cam_mode)
- F7: unknown LEROBOT_CAM_MODE fail-fast (현재 silent fallback to roi-center, `apply_roi_patch.py:143-145`)
- F8: LEROBOT_ROI_FRONT_KEYS 의 bimanual right-front 키 대응 (현재 default `front,left_front`)

### Sprint 368 timeline (이 plan 시작 직전)

- Phase 1-2: ROI 설계 + 분포 측정 (distribution_gap_summary.json — ratio 0.735)
- Phase 3: lab1to4_roi 학습 (libaom-av1 -g 30, ~17h)
- Phase 4: 추론 wrapper (apply_roi_patch + 33_run_policy_roi + run_policy_pick)
- Phase E: roi-half-left/right + 회전 + letterbox 모드 추가
- codec 검증: av1_nvenc default (ratio 0.489, 2.9s/file vs libaom-av1 285s/file) — `codec_comparison_summary.json`
- share_item fix (디렉토리 cp + 파일 symlink) — hub push 시 디렉토리 symlink 안 따라가는 문제 해결
- la1_halfL/lab1to4_halfL dataset 변환 + hub push 완료
- la1_halfL_ep30 모델 학습 + 노트북 추론 성공 (motor 통신 에러로 실 동작 미검증)
- MR #283 — em branch merge 완료, Jira 완료 처리
