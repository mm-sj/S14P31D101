# Jetson 통합 가이드 — ROI dataset 학습 모델의 추론 환경 이전

> **읽는 대상**: Jetson Orin Nano 통합환경 구축 중인 팀원 (또는 그쪽 AI).
> **목적**: 본 sprint (S14P31D101-368) 에서 만든 ROI 변환 dataset 으로 학습한 ACT 모델을 Jetson 환경에서 추론 시 **학습-추론 분포 일관성 유지**.
> **Codex review 반영**: `task-mpbon9tf-37dbcy` 결과 반영됨.

---

## 🚨 가장 중요한 발견 (꼭 먼저 읽어주세요)

**Jetson 의 `policy_daemon.py` 가 본 sprint 의 `apply_roi_patch()` 를 호출하지 않습니다**. `j2.sh` 의 default 가 `POLICY_DAEMON=on` 이므로 **실제 추론 경로는 policy_daemon** 인데, 거기서 ROI patch 가 빠져 있음 → ROI 학습 모델 추론 시 **카메라 raw frame 그대로 모델에 들어가 망가짐**.

```
embedded/scripts/lerobot/runtime/policy_daemon.py:439
  from record_with_safety import apply_camera_daemon_patch  # ✓ 있음
  ...
:454
  apply_camera_daemon_patch()  # ✓ SHM 어댑터 swap
                                # ✗ apply_roi_patch() 호출 누락!
```

**즉시 필요한 fix** (Critical):
1. `policy_daemon.py` 에 `apply_roi_patch()` 호출 추가 — `apply_camera_daemon_patch()` 이후, `apply_frame_upload_patch()` 이후
2. policy_daemon 시작 시 모델 이름 (`_halfL`/`_halfR`/`_roi`) ↔ `LEROBOT_CAM_MODE` mismatch 면 fail-fast

이 문서 끝의 **section 6 critical** 참조.

---

## 1. 통합 흐름도

### 1.1 정상 흐름 (record_with_safety.py — 노트북 record 또는 검증용)

```
┌─────────────────────────────────────────────────────────────────────────┐
│  Jetson Orin Nano                                                       │
│                                                                         │
│  camera_daemon (vision/camera_daemon.py)                                │
│         │  BGR raw uint8 → /dev/shm/camera_{top,arm-left,arm-right}     │
│         │                                                               │
│         ├─→ top_yolo_runner (WS JPEG, YOLO 추론) — ROI 영향 X            │
│         ├─→ wrist_to_server (SHM raw, 원격 stream) — ROI 영향 X         │
│         │                                                               │
│         └─→ ShmCameraAdapter (vision/lerobot_camera_adapter.py)         │
│                  │  RGB HWC uint8 (color_mode 기본 RGB)                 │
│                  ▼                                                       │
│             SOFollower.get_observation()                                 │
│                  │   ← apply_roi_patch 가 wrap (record_with_safety.py)  │
│                  ▼                                                       │
│             ROI 처리된 frame (480×640, letterbox)                       │
│                  ▼                                                       │
│             record_loop / ACT 추론                                       │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 ⚠️ Critical risk — policy_daemon.py 흐름 (j2.sh default)

```
┌─────────────────────────────────────────────────────────────────────────┐
│  policy_daemon.py:454                                                   │
│      apply_camera_daemon_patch()       ← SHM adapter swap (OK)         │
│      # apply_roi_patch() 호출 없음     ← ❌ ROI 안 됨                  │
│                                                                         │
│  SOFollower.get_observation()                                           │
│         │  RGB raw frame (480×640 풀화면)                              │
│         ▼                                                               │
│  ACT 추론 (학습은 ROI 영상 480×640 letterbox 였음)                     │
│         ▼                                                               │
│  ★ 학습/추론 분포 mismatch → 모델 fail                                 │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. 코드 구조

| 파일 | 역할 | ROI patch 호출 |
|---|---|---|
| `embedded/vision/camera_daemon.py` | Jetson SHM frame producer | — (raw frame 만) |
| `embedded/vision/camera_sources.py:45` `:96` | `CameraSource.read() → BGR uint8 (H,W,3)` 계약 | — |
| `embedded/vision/lerobot_camera_adapter.py:192-196` | `ShmCameraAdapter._convert`, default RGB 변환 | — |
| `embedded/scripts/lerobot/runtime/record_with_safety.py:649` | `apply_camera_daemon_patch()` | ✓ main 에서 (Jetson record) |
| `embedded/scripts/lerobot/runtime/record_with_safety_local.py` | 노트북 (camera_daemon 제외) | ✓ main 에서 |
| `embedded/scripts/lerobot/runtime/policy_daemon.py:454` | Jetson 실사용 추론 daemon | ❌ **누락** |
| `embedded/scripts/lerobot/runtime/apply_roi_patch.py` | **본 sprint** SOFollower hook | (호출하는 entry 필요) |
| `embedded/scripts/lerobot/lib/roi_preprocess.py` | 학습/추론 공통 cv2 전처리 | — |
| `embedded/scripts/lerobot/60_make_processed_dataset.py` | dataset 후처리 (ffmpeg) | — |
| `embedded/scripts/lerobot/33_run_policy_roi.sh` | env 설정 + 32 위임 | — |

---

## 3. 통합 위험 검증 결과 (Codex review 반영)

### 3.1 ShmCameraAdapter.read() 색공간 / 형식 ✓

- **SHM producer = BGR HWC uint8**:
  - `CameraSource.read()` 계약: BGR uint8, shape=(H,W,3) (`vision/camera_sources.py:45`, `:96`)
  - RealSense: `rs.format.bgr8`
- **ShmCameraAdapter._convert (line 192-196)**:
  - LeRobot config `color_mode=RGB` (기본) → `cv2.COLOR_BGR2RGB` 변환 후 return
  - LeRobot 기본 ColorMode: `RealSenseCameraConfig:57`, `OpenCVCameraConfig:62` → `RGB`
- **결론**: Jetson SOFollower 의 관측 frame = **RGB HWC uint8** (default config 가정).
- `apply_roi_patch` 의 함수명/상수명은 BGR. `roi-center` 모드는 공간 변환만이라 색 무관. **`roi-half-*` 의 letterbox padding 색만 mismatch** (3.4 참조).

### 3.2 ROI 적용 후 shape 검증 ✓ OK

- `SOFollower.observation_features` = 카메라 config 의 (H, W, 3) 그대로 (`so_follower.py:71-78`)
- apply_roi_patch 모든 모드 output = (480, 640, 3) — `DEFAULT_TARGET_HW=(480,640)` 통일
- LeRobot `add_frame()` → `validate_frame()` 가 `(H,W,C)` 또는 `(C,H,W)` shape 만 검사 (`lerobot_dataset.py:1171-1182`, `utils.py:1089-1110`)
- **결론**: 현재 config (640×480) 한 shape mismatch 없음. **단 향후 config 가 1280×720 같은 값으로 바뀌면 fail** — 정정 필요.

### 3.3 patch 호출 순서

- **`record_with_safety.py` 경로** (line 955-974):
  ```python
  apply_camera_daemon_patch()  # ← SHM 어댑터 swap (먼저)
  ...
  apply_roi_patch()             # ← SOFollower.get_observation wrap (나중)
  lerobot_record.main()
  ```
  → **순서 OK**. apply_roi_patch 가 ShmCameraAdapter 위에서 동작.

- **`policy_daemon.py` 경로** (line 454):
  ```python
  apply_camera_daemon_patch()   # ← SHM 어댑터 swap
  # apply_roi_patch() ❌ 호출 없음
  ```
  → **CRITICAL — ROI 적용 안 됨**. 별도 fix 필요 (section 6.F1).

### 3.4 IMAGENET_MEAN padding 색 mismatch

- **offline (학습)**: `60_make_processed_dataset.py:79` 의 `IMAGENET_MEAN_BGR = "0x677a83"` → ffmpeg `pad=...:color=0x677a83`
  - ffmpeg color hex 는 **RGB 표기**: `0x67=103, 0x7a=122, 0x83=131` → **RGB(103, 122, 131)**
- **추론 (half ROI)**: `apply_roi_patch.py:57` 의 `IMAGENET_MEAN_BGR_TUPLE = (103, 116, 123)` (BGR 명시)
  - 현재 RGB frame 에 BGR tuple 그대로 채움 → 채널 swap
- **mismatch 영역**: half ROI 의 letterbox padding ≈ **11.25%** (54px × 640 / 480 × 640)
- **분포 격차** (측정 자료 `docs/yolo_lerobot/samples/distribution_gap_summary.json`):
  - PSNR mean 42.1 dB / SSIM mean 0.9911 (영상 레벨 차이 작음)
  - normalized tensor channel mean abs diff RGB `[0.0224, 0.0174, 0.0275]`
  - ResNet18 feature L2 ratio `0.735` (within-offline variation 보다 작음)
- **결론**: raw-vs-ROI 누락처럼 모델 즉시 망가뜨릴 수준은 **아니지만**, half 모드 학습/추론 일관성 목표에 어긋남. **important bug** — 후속 PR 에서 shared RGB/BGR-aware constant 로 통일 필요.

### 3.5 다른 SHM consumer 영향 ✓ 없음

- `top_yolo_runner`: `NetworkCameraClient` 로 camera_daemon WS JPEG 직접 (`top_yolo_runner.py:82-106`)
- `wrist_to_server`: `CameraClient.read_new()` 로 SHM 직접 (`wrist_to_server.py:49-67`)
- camera_daemon: SHM raw + WS JPEG (raw 동일) (`camera_daemon.py:97-103`, `:277-300`)
- **결론**: ROI patch 는 LeRobot SOFollower obs 만 적용. 다른 consumer 영향 X.

### 3.6 ShmCameraAdapter 의 color_mode public attribute 누락

- `policy_daemon.py:1307-1311` 의 idle stream 흐름이 `cam_obj.color_mode` 를 보고 RGB→BGR 변환 시도
- 현재 `ShmCameraAdapter` 에는 `color_mode` public attribute 없음 (`_color_mode_is_rgb` 만 internal)
- → policy_daemon idle stream 의 색공간 추정이 잘못될 가능성. **important** — `color_mode` public attr 노출 필요.

---

## 4. 환경 설정

### 4.1 env 변수

```bash
# 추론 시 필수
LEROBOT_ROI_ENABLE=true            # ROI hook 활성화
LEROBOT_CAM_MODE=roi-half-left     # 또는 roi-center, roi-half-right
                                    # 학습 모델과 일치해야 함

# 선택 (default 충분)
LEROBOT_ROI_FRONT_KEYS=front,left_front   # 처리할 카메라 key prefix

# Jetson policy_daemon 사용 시
EMBEDDED_RECORD_RUNTIME=record_with_safety   # record 시 (ROI patch 호출됨)
# policy_daemon 흐름은 자체 fix 필요 — section 6.F1
```

### 4.2 학습된 모델별 매핑

| 모델 이름 패턴 | LEROBOT_CAM_MODE | 비고 |
|---|---|---|
| `*_halfL_act_*` | `roi-half-left` | 사용자 왼팔 task (카메라 오른쪽 + CW) |
| `*_halfR_act_*` | `roi-half-right` | 사용자 오른팔 task (카메라 왼쪽 + CCW) |
| `*_roi_act_*` | `roi-center` | 매트 중앙 4:3 |
| (suffix 없음) | unset (raw) | 원본 모델 |

### 4.3 BtbN static ffmpeg

dataset 후처리 시 `av1_nvenc` / `libsvtav1` 필요. 시스템 ffmpeg 부족하면:

```bash
mkdir -p ~/.local/bin/ffmpeg-static && cd ~/.local/bin/ffmpeg-static && \
  curl -sL -o ffmpeg.tar.xz \
    https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz && \
  tar -xJf ffmpeg.tar.xz --strip-components=1
```

⚠️ **Jetson aarch64 별도 빌드 필요** (BtbN linux64 = x86_64). Jetson 후처리는 별도 호스트에서 미리 + hub push 후 Jetson 에서 download 권장.

---

## 5. Jetson 통합 5분 체크리스트

### 5.1 SHM producer 확인

```bash
ls -lh /dev/shm/camera_top /dev/shm/camera_arm-left /dev/shm/camera_arm-right
# 셋 다 있어야. 없으면 j1.sh / camera_daemon 가동 확인.
```

### 5.2 ShmCameraAdapter frame 검증

```bash
cd /home/gunho/project/master_yolo/embedded
uv run python - <<'PY'
from lerobot.cameras.realsense.configuration_realsense import RealSenseCameraConfig
from vision.lerobot_camera_adapter import ShmCameraAdapter

cfg = RealSenseCameraConfig(serial_number_or_name="dummy", width=640, height=480, fps=30)
cam = ShmCameraAdapter("front", cfg)
cam.connect()
f = cam.read_latest()
print("adapter frame:", f.shape, f.dtype, "default config is RGB")
cam.disconnect()
PY
# (480, 640, 3) uint8 이어야
```

### 5.3 ROI 함수 shape 확인

```bash
cd /home/gunho/project/master_yolo/embedded
uv run python - <<'PY'
import sys
sys.path.insert(0, "scripts/lerobot/runtime")
from vision.camera_client import CameraClient
from apply_roi_patch import _half_crop_rotate_letterbox
from scripts.lerobot.lib.roi_preprocess import crop_resize_bgr_hwc_uint8

c = CameraClient("top"); c.start()
f = c.read_latest()
print("raw:", f.shape, f.dtype)
print("roi-center:", crop_resize_bgr_hwc_uint8(f).shape)
print("roi-half-left:", _half_crop_rotate_letterbox(f, "left").shape)
c.stop()
PY
```

### 5.4 record_with_safety 경로 실행 + 로그 키워드 확인

```bash
LEROBOT_ROI_ENABLE=true \
LEROBOT_CAM_MODE=roi-half-left \
LEROBOT_ROI_FRONT_KEYS=front,left_front \
EMBEDDED_RECORD_RUNTIME=record_with_safety \
  ./scripts/lerobot/33_run_policy_roi.sh <eval_profile>
```

정상 로그 키워드 (있어야 함):
- `[camera_daemon_patch] make_cameras_from_configs patched`
- `[camera_daemon_patch] local rebind: ...`
- `[roi_patch] ✓ active cam_mode=roi-half-left`
- `[adapter:front→top]`

### 5.5 실행 후 grep 검증

```bash
rg "\[camera_daemon_patch\]|\[roi_patch\]|ShmCameraAdapter|adapter:front" outputs/policy_eval_logs -n
```

### 5.6 ⚠️ policy_daemon 사용 시

위 체크리스트는 `record_with_safety` 경로 검증. **`policy_daemon` 흐름 (j2.sh default) 에서는 별도 fix 후 위 로그 키워드 확인** (section 6.F1).

---

## 6. 우선순위 별 Fix 안

### Critical (즉시 fix)

#### F1. `policy_daemon.py` 에 `apply_roi_patch()` 호출 추가

**위치**: `apply_camera_daemon_patch()` 다음, `apply_frame_upload_patch()` 다음 (외부 stream/upload 는 raw 유지, policy 입력만 ROI).

```python
# policy_daemon.py 변경 예
from record_with_safety import apply_camera_daemon_patch, apply_frame_upload_patch
try:
    from apply_roi_patch import apply_roi_patch
except ImportError:
    apply_roi_patch = None

# main 안:
apply_camera_daemon_patch()
apply_frame_upload_patch()
if apply_roi_patch is not None:
    apply_roi_patch()  # env LEROBOT_ROI_ENABLE 안 켜져 있으면 no-op
```

#### F2. ROI 모델 ↔ env mismatch fail-fast guard

policy_daemon (또는 33_run_policy_roi) 시작 시:
- `POLICY_REPO_ID` 의 이름이 `_roi` / `_halfL` / `_halfR` 포함 + `LEROBOT_ROI_ENABLE` ≠ `true` → 즉시 abort + 사용자 에러 메시지
- `LEROBOT_CAM_MODE=roi-half-left` 인데 `POLICY_REPO_ID` 에 `_halfL` 없음 → 즉시 abort
- 이름 ↔ env 불일치 fail-fast

### Important (가능하면 fix)

#### F3. IMAGENET_MEAN shared constant 통일

```python
# embedded/scripts/lerobot/lib/roi_preprocess.py 에 추가
IMAGENET_MEAN_RGB = (123, 116, 103)  # ImageNet R/G/B mean
IMAGENET_MEAN_BGR = (103, 116, 123)  # BGR 표기 (cv2 array 사용 시)

def imagenet_mean_for_array(color_mode: str) -> tuple[int, int, int]:
    return IMAGENET_MEAN_RGB if color_mode.upper() == "RGB" else IMAGENET_MEAN_BGR
```

- `60_make` 의 ffmpeg color 도 `0x7b7467` (= RGB(123,116,103)) 으로 수정 + dataset 재변환
- `apply_roi_patch` 의 padding 도 RGB 값 사용 (Jetson default = RGB)

#### F4. half ROI golden-frame test 추가

ffmpeg offline 결과 vs `_half_crop_rotate_letterbox()` 결과 frame 비교. padding 포함 byte/PSNR 검증.

#### F5. `ShmCameraAdapter.color_mode` public attribute

```python
# vision/lerobot_camera_adapter.py
def __init__(self, ...):
    ...
    self.color_mode = config.color_mode  # public attr
```

policy_daemon idle stream 의 RGB↔BGR 변환 추정 fix.

### Nice-to-have

#### F6. apply_roi_patch 첫 frame debug log

첫 1 frame 적용 시점에 `before/after shape, dtype, cam_key, cam_mode` 로그 출력. mismatch 즉시 발견.

#### F7. unknown LEROBOT_CAM_MODE fail-fast

현재 unknown 모드면 `roi-center` fallback (`apply_roi_patch.py:143-145`). 오타 시 잘못된 ROI 적용보다 abort 가 안전.

#### F8. LEROBOT_ROI_FRONT_KEYS bimanual right-front 대응

향후 right-front 카메라 dataset 생기면 default 키 list 확장.

---

## 7. 알려진 함정

| 함정 | 증상 | 해결 |
|---|---|---|
| ⚠️ policy_daemon ROI patch 누락 | ROI 모델 추론 시 raw 풀화면 → 모델 fail | F1 fix 필수 |
| ROI 모델 ↔ env mismatch | 잘못된 모드 / 비활성으로 모델 fail | F2 fail-fast guard |
| LEROBOT_ROI_ENABLE 안 켬 | record_with_safety 흐름에서도 동일 fail | env 명시 확인 |
| half mode padding 색 mismatch | 11% 영역 채널 swap, 분포 격차 (~0.7 ratio) | F3 IMAGENET_MEAN 통일 + dataset 재변환 |
| PYTHONSTARTUP trick (이전 fix) | script 실행엔 PYTHONSTARTUP 무효 | record_with_safety[_local] main 에서 직접 호출 (이미 fix) |
| GPU 서버 huggingface_hub 옛 버전 | `allow_patterns="meta/"` trailing slash 해석 fail | `huggingface-cli download --local-dir` 로 prefetch |
| `60_make` front-key default 매칭 안 됨 | bimanual `left_front` 변환 시 ROI 적용 안 되고 cp | `--front-key observation.images.left_front` |
| Jetson aarch64 ffmpeg static 없음 | dataset 후처리 fail | 별도 호스트 후처리 + hub push 후 Jetson download |

---

## 8. 참고 자료

- 측정 자료: `docs/yolo_lerobot/samples/distribution_gap_summary.json` (PSNR/SSIM/ResNet18 feature distance)
- codec 비교: `docs/yolo_lerobot/samples/codec_comparison_summary.json` (av1_nvenc best balance)
- 측정 스크립트: `docs/yolo_lerobot/samples/measure_distribution_gap.py`, `measure_codec_comparison.py`
- 본 sprint plan: `docs/yolo_lerobot/plan.md`, `history.md`
- 본 sprint MR: https://lab.ssafy.com/s14-final/S14P31D101/-/merge_requests/283
- Codex review: job `task-mpbon9tf-37dbcy`, session `019e3cde-ce8d-7a73-a9c6-0d6daddce835`

---

## 9. 통합 작업 순서 (팀원용)

### Phase 1 — 우선 fix (Critical, 본 sprint 또는 즉시 후속 PR)

1. [ ] **F1**: `policy_daemon.py` 에 `apply_roi_patch()` 호출 추가
2. [ ] **F2**: ROI 모델 ↔ env mismatch fail-fast guard 추가
3. [ ] section 5 체크리스트로 검증 (record_with_safety + policy_daemon 양쪽)

### Phase 2 — 분포 정밀화 (Important, 후속 sprint)

4. [ ] **F3**: IMAGENET_MEAN shared constant 통일 + dataset 재변환
5. [ ] **F4**: half ROI golden-frame test
6. [ ] **F5**: ShmCameraAdapter.color_mode public attr

### Phase 3 — UX/안정성 (Nice-to-have)

7. [ ] **F6**: apply_roi_patch 첫 frame debug log
8. [ ] **F7**: unknown CAM_MODE fail-fast
9. [ ] **F8**: bimanual right-front 대응 (필요 시)
