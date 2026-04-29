# 282 — posture 주기 전송 + size_3d.h 구현 계획

## 배경

- 프론트엔드 실시간 자세 그래프: posture 데이터가 음성 명령 시점에만 전송되어 빈 구간 발생
- 팀원 요청 (오창민): 물체의 실제 높이 `size_3d.h = cam_h - z` 계산해서 perception에 포함

---

## 좌표계 확인

- **원점**: 카메라 위치 (0, 0, 0)
- **+Z**: 카메라 → 물체 방향 (depth, 거리)
- **카메라 마운트 높이**: 530~550mm → `cam_h = 0.55m` (기본값)
- **물체 높이 계산**: `height = cam_h - z` (탑뷰 기준)

---

## 자세 판정 방식 요약

- YOLOv8-pose → 어깨/귀/코 keypoint 추출 (D405 카메라)
- MediaPipe FaceMesh + Pose → head pitch, CVA 계산
- **판정 임계값** (`vision/posture/thresholds.py`):
  - CVA < 52° → `turtle_neck`
  - CVA < 56° → `warning`
  - Forward offset (shoulder_z − head_z) > 2.5cm → 거북목
  - 캘리브레이션 후 baseline 대비 pitch delta 7° → `turtle_neck`
- **판정 우선순위**: distance_invalid > yaw_invalid > posture_lean > base_status

---

## 구현 계획

### 변경 파일 3개

---

### 1. `vision/vision_detector.py`

**size_3d.h 추가**

| 위치 | 변경 내용 |
|---|---|
| `DetectedObject` dataclass | `size_3d: dict \| None = None` 필드 추가 |
| `DetectedObject.to_dict()` | `"size_3d": self.size_3d` 포함 |
| `YoloDetector.__init__()` | `cam_h: float = 0.55` 파라미터 추가 |
| `YoloDetector.detect()` — position_3d 계산 직후 | `size_3d = {"h": round(max(0.0, cam_h - z), 4)}` 계산 후 DetectedObject에 주입 |
| `build_perception_json()` | timestamp를 밀리초 + Z suffix로 수정: `.isoformat(timespec='milliseconds').replace("+00:00", "Z")` |

---

### 2. `network/client.py`

**posture 포함 전체 perception 전송 메서드 추가**

`send_full_perception(objects, posture=None)` 신규 추가:

```python
def send_full_perception(self, objects: list, posture: dict | None = None):
    msg = {
        "type": "perception",
        "timestamp": datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace("+00:00", "Z"),
        "objects": objects,
    }
    if posture is not None:
        msg["posture"] = posture
    self._send_data_threadsafe(msg)
```

---

### 3. `scripts/vision_to_server.py`

**D405 PostureEngine 통합 + 주기 전송**

D456(YOLO)와 D405(자세)는 별개 물리 카메라. D405는 데몬 스레드로 분리.

추가/변경 내용:

| 항목 | 내용 |
|---|---|
| `--cam-h` 인자 | default 0.55, YoloDetector에 전달 |
| `--posture-interval` 인자 | default 15 (초), posture 전송 주기 |
| D405Camera + PostureEngine 초기화 | 기존 RealsenseCamera(D456)와 별개로 열기 |
| D405 처리 스레드 | `threading.Thread(daemon=True)` 로 분리, `latest_posture` 변수에 저장 |
| posture 타이머 | 매 posture_interval초마다 `send_full_perception(objects, posture)` 호출 |
| 객체 미감지 시에도 posture 전송 | `if detections:` 게이트 밖에서 posture 타이머 처리 |
| D405 연결 실패 시 | `posture=None`으로 graceful 처리 (best-effort) |

---

## 전송 메시지 스키마 (최종)

```json
{
  "type": "perception",
  "timestamp": "2026-04-29T10:30:00.123Z",
  "objects": [
    {
      "object_id": "obj_001",
      "name": "컵",
      "confidence": 0.92,
      "position_3d": {"x": 0.10, "y": 0.05, "z": 0.65},
      "size_3d": {"h": 0.05},
      "is_displaced": false
    }
  ],
  "posture": {
    "forward_offset_m": 0.031,
    "neck_duration_min": 0,
    "status": "warning",
    "cva_deg": 54.3
  }
}
```

---

## 검증 방법

1. `python scripts/vision_to_server.py --posture-interval 5` 로 실행
2. 2호기 server.py 로그에서 5초마다 `perception` 메시지 수신 확인
3. 객체 미감지 상태에서도 posture 포함 메시지 수신 확인
4. `size_3d.h` 값이 `cam_h(0.55) - z`와 일치하는지 수동 확인
5. 프론트에서 X축 시간 / Y축 `forward_offset_m` 또는 `cva_deg` 그래프 출력 확인

---

## 미결 사항

- `neck_duration_min`: 아직 미구현 (`thresholds.py` 주석 참조) — 현재 0으로 전송
