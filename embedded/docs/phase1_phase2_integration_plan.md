# Phase 1 + Phase 2 통합 업무계획서

> 작성일: 2026-05-24
> 목표: YOLO 접근(Phase 1) + ACT 정밀조작(Phase 2) + ROI 변환 융합

---

## 현재 상태

### 완료된 것
- Phase 1 (접근): 탑카메라 YOLO 감지 → cam_xy IDW 보간 → 접근 자세 이동
- 양팔 동시 추적: dual_track_demo.py (cam_x 기준 좌우 분배)
- 그리드: 오른팔 56개, 왼팔 39개 (cam_xy 저장, 캘리브 독립적)
- ROI 전처리: prep_dataset.sh / 60_make_processed_dataset.py / roi_preprocess.py

### 미완료
- Phase 1 → Phase 2 자동 핸드오프
- ROI 변환 이미지 + YOLO 좌표 동시 활용
- 메모리 최적화 (Jetson 8GB 제약)

---

## 시스템 구조 (목표)

```
탑카메라 프레임 (640x480 원본)
    │
    ├─→ [1] 프론트엔드 (WebSocket, 기존 camera_daemon)
    │
    ├─→ [2] YOLO 감지 (원본 이미지)
    │       → pixel (px, py) → cam_xy → IDW → 접근 자세
    │       → Phase 1 완료 시 Phase 2 트리거
    │
    └─→ [3] ROI 변환 → ACT 추론 (Phase 2)
            → crop(80,80,480,360) + rotate + resize(640x480)
            → ACT policy → 정밀 조작
```

### 핵심 원칙
- YOLO는 **원본 이미지**에서 실행 (회전/크롭 없이)
- ACT는 **ROI 변환 이미지**로 추론 (학습 때와 동일)
- 좌표 전달 시 ROI 공간 ↔ 원본 공간 변환 수식 적용

---

## 작업 단계

### Step 1: ROI center crop + YOLO 동시 동작 검증
- [ ] 탑카메라 원본에서 YOLO 실행 → 좌표 추출
- [ ] 같은 프레임 ROI center crop (x=80,y=80,w=480,h=360 → 640x480)
- [ ] 두 결과가 독립적으로 정상 동작하는지 확인
- [ ] 메모리 사용량 측정

### Step 2: 좌표 공간 변환 구현
- [ ] 원본 pixel → ROI 공간 변환 함수
- [ ] ROI 공간 → 원본 pixel 역변환 함수
- [ ] half-right (90 CCW) / half-left (90 CW) 회전 포함
- [ ] 단위 테스트 (알려진 좌표 변환 검증)

```python
# 변환 예시 (roi-half-right: 오른팔)
# crop(80,80,240,360) + 90 CCW + resize(640x480)
def original_to_roi_right(px, py):
    # crop 적용
    cx = px - 80   # 0~240 범위
    cy = py - 80   # 0~360 범위
    # 90 CCW: (cx, cy) → (cy, 240-cx)
    rx = cy
    ry = 240 - cx
    # resize: 360x240 → 640x480
    rx = rx / 360 * 640
    ry = ry / 240 * 480
    return rx, ry
```

### Step 3: Phase 1 → Phase 2 핸드오프
- [ ] Phase 1 완료 조건 정의 (XY거리 < threshold)
- [ ] Phase 2 시작 트리거 (policy_daemon 호출)
- [ ] Phase 2 실행 중 Phase 1 비활성화 (팔 충돌 방지)
- [ ] Phase 2 완료/실패 시 Phase 1 복귀

### Step 4: 메모리 최적화
- [ ] YOLO와 ACT 동시 로드 시 메모리 측정
- [ ] 순차 실행 (Phase 1 끝 → YOLO 해제 → ACT 로드) vs 동시 상주 비교
- [ ] Ollama keep_alive 조정 (Phase 2 중 LLM 언로드 가능?)

---

## 메모리 예산 (Jetson Orin Nano 8GB)

| 프로세스 | 현재 RSS | 비고 |
|---------|---------|------|
| Ollama (qwen3:1.7b) | 2.2GB | keep_alive=5m, 필요 시 언로드 |
| policy_daemon (ACT) | 1.1GB | Phase 2 전용 |
| camera_daemon | 134MB | 상시 |
| YOLO (yolov8n) | ~300MB | Phase 1 전용 |
| GNOME + Xorg | 400MB | headless 시 절약 가능 |
| Chrome | 300MB | 시연 시 필요 |
| 기타 (BE, FE, etc) | ~200MB | |
| **합계** | **~4.6GB** | 여유 ~2.8GB |

### Phase 1 + Phase 2 순차 시나리오
```
대기 → [YOLO 로드 300MB] → 감지+접근 → [YOLO 해제] → [ACT 추론] → 완료
```
이 방식이면 YOLO와 ACT가 동시에 메모리 점유 안 함.

---

## ROI 모드별 변환 요약

| 모드 | crop 영역 | 회전 | 출력 | 용도 |
|------|----------|------|------|------|
| roi-center | (80,80,480,360) | 없음 | 640x480 | 양팔 공용 |
| roi-half-left | (320,80,240,360) | 90 CW | 640x480 | 왼팔 |
| roi-half-right | (80,80,240,360) | 90 CCW | 640x480 | 오른팔 |

---

## 관련 파일

| 파일 | 역할 |
|------|------|
| `scripts/lerobot/lib/roi_preprocess.py` | ROI 변환 (train/inference 공유) |
| `scripts/lerobot/runtime/apply_roi_patch.py` | 추론 시 ROI monkey-patch |
| `scripts/lerobot/runtime/dual_track_demo.py` | 양팔 YOLO 추적 |
| `scripts/lerobot/runtime/detect_and_approach.py` | 단일 감지+접근 |
| `robot/hybrid_arm_controller.py` | IDW 보간 + 팔 이동 |
| `scripts/lerobot/runtime/policy_daemon.py` | ACT 추론 데몬 |

---

## 리스크

1. **메모리 OOM**: YOLO+ACT 동시 로드 시 swap 과다 → 순차 실행으로 회피
2. **ROI 좌표 변환 오차**: 회전+리사이즈 과정에서 반올림 오차 → 단위 테스트 필수
3. **Phase 전환 타이밍**: 너무 빨리 전환 → ACT가 잘못된 시작점에서 시작
4. **카메라 점유 충돌**: 이미 camera_daemon이 multi-client 지원 → 문제 없음
