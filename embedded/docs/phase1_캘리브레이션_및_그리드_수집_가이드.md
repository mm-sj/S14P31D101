# Phase 1 캘리브레이션 & 접근 그리드 수집 가이드

탑캠(D456) → 로봇 베이스 프레임 캘리브레이션, 그리고 팔 접근 자세 그리드 수집 전체 절차.
좌/우 팔 공통. 처음 셋업하거나 위치가 바뀌었을 때 참고.

---

## 개요: 두 단계 파이프라인

```
[단계 1] 카메라 캘리브레이션 (Kabsch SVD)
  탑캠 픽셀 + depth → 카메라 3D → 로봇 베이스 3D 변환 학습
  결과물: calibration/camera_robot.json

[단계 2] 접근 그리드 수집
  책상 위 여러 위치에서 팔 자세(관절 각도) + 로봇 xyz 쌍 기록
  결과물: config/lerobot/approach_grid_{side}.json
```

단계 1이 정확해야 단계 2도 정확하다.

---

## 하드웨어 사양 (2026-05 기준)

| 항목 | 값 |
|------|-----|
| 카메라 | Intel RealSense D456 |
| 카메라 높이 | 0.83m (책상면 기준) |
| 카메라 해상도 | 1280×800 (color), 1280×720 (depth) |
| 수평 FOV | ~87° (depth) / ~90° (color) |
| 책상 작업 영역 | 1100mm × 500mm |
| 0.83m에서 px/m | ~813 px/m |
| 0.83m에서 커버리지 | 가로 ~1575mm, 세로 ~990mm |

---

## ArUco 마커 사양 (현재 채택)

| 항목 | 값 | 이유 |
|------|-----|------|
| Dict | DICT_4X4_100 | 4×4 셀 — 멀리서도 셀이 크게 보임. 6×6/7×7보다 유리 |
| 마커 물리 크기 | ~150mm (A4 1열 출력 시) | 0.83m에서 122px → 우수한 감지 안정성 |
| 최소 권장 크기 | 80mm | 0.83m에서 65px — 마진 없음 |
| 출력 방법 | A4, 1열(`--cols 1`), 페이지 맞춤 | 마커 본체 150mm 자동 확보 |
| 마커 수 | 15개 (ID 0~14) | 5×3 격자로 책상 전체 커버 |

### 마커 파일 위치
```
docs/aruco_print/marker_ID0.png  ~ marker_ID14.png
```
로컬 PC로 전송 후 A4 페이지 맞춤 인쇄:
```bash
# 로컬 PC에서 실행
scp gunho@192.168.10.2:/home/gunho/S14P31D101/embedded/docs/aruco_print/marker_ID*.png ~/Downloads/
```

### 재생성 명령 (필요 시)
```bash
for i in $(seq 0 14); do
  uv run python -m robot.calibration --gen-markers 1 --dict DICT_4X4_100 \
    --start-id $i --cols 1 --output /tmp/marker_ID${i}.png
done
```

---

## 책상 마커 배치 계획 (5×3 격자)

```
책상 1100mm × 500mm  (로봇 기준: 앞쪽=작은 Y, 뒤쪽=큰 Y)

  ┌──────────────────────────────────────────────────────┐
  │ ID10      ID11      ID12      ID13      ID14          │  ← y=420mm
  │ (100,420) (325,420) (550,420) (775,420) (1000,420)   │
  │                                                        │
  │ ID5       ID6       ID7       ID8       ID9           │  ← y=250mm
  │ (100,250) (325,250) (550,250) (775,250) (1000,250)   │
  │                                                        │
  │ ID0       ID1       ID2       ID3       ID4           │  ← y=80mm
  │ (100,80)  (325,80)  (550,80)  (775,80)  (1000,80)    │
  └──────────────────────────────────────────────────────┘
     ↑                    ↑                    ↑
    100mm                550mm               1000mm

  인접 간격: 수평 225mm, 수직 170mm
  마커 크기: 150mm → 마커끼리 최소 75mm 여유
```

**포인트 분포 원칙**: Kabsch SVD는 수집 포인트 범위 안에서만 보간. 범위 밖은 외삽으로 오차 급증. 책상 가장자리(ID 0,4,10,14)까지 반드시 수집.

---

## 준비물

- 출력된 ArUco 마커 시트 15장 (A4, 페이지 맞춤)
- 마커를 책상에 고정할 테이프
- LeRobot 텔레오프 환경

---

## 단계 1: 카메라 캘리브레이션

### 핵심 개념

- ArUco 마커 ID는 캘리브레이션 데이터에 저장되지 않음
- 저장되는 것은 `(카메라 xyz, 로봇 FK xyz)` 쌍
- 시트를 여러 위치로 옮겨도 ID 충돌/덮어씌움 없음 — 그냥 쌍이 추가됨

### 캘리브레이션은 반드시 원본 전체 이미지로

크롭된 이미지로 수집하면 `intrinsics(ppx, ppy)` 기준이 틀어져 cam_xyz 오차 발생.
`--detect-aruco`는 항상 원본 1280×800 이미지 기준으로 동작.

### 수집 절차 (자동화 방식 — 권장)

```bash
# 0. 마커 시트 인쇄 완료 후 책상 5×3 격자 위치에 테이프로 고정

# 1. 탑캠으로 마커 자동 감지 + depth로 cam_xyz 자동 계산
uv run python -m robot.calibration --detect-aruco
# → /tmp/aruco_markers.json 저장
# → /tmp/top_snapshot_aruco.png 로 감지 결과 확인 (모든 ID 감지됐는지 체크)

# 2. 각 마커 위로 팔 이동 → Enter → FK 자동 읽기
uv run python -m robot.calibration --collect --from-aruco --auto-fk --side left
# 마커 ID 순서대로 안내됨
# 마커 위로 팔을 텔레오프로 이동 후 Enter → FK 자동 저장
# 스킵하려면 s + Enter

# 3. 오차 확인
uv run python -m robot.calibration --error
# 평균 오차 20mm 이하면 양호, 10mm 이하면 우수
# 43mm 이상이면 포인트 추가 수집 권장
```

> **ArUco dict 불일치 시**: 감지 안 되면 먼저 dict 자동 탐색 실행
> ```bash
> uv run python -m robot.calibration --scan-dicts
> uv run python -m robot.calibration --detect-aruco --dict DICT_4X4_100
> ```

### 캘리브레이션 품질 확인 후 2-pass 전략

```bash
uv run python -m robot.calibration --error
```

- **평균 20mm 이하**: 양호, 다음 단계 진행
- **특정 포인트만 오차 큼**: 해당 포인트 삭제 후 책상 해당 구역에 추가 포인트 수집
- **전체적으로 큼**: 포인트 분포 재확인 — 가장자리 커버됐는지 체크

---

## 단계 2: 접근 그리드 수집

### 핵심 개념

- 팔이 특정 위치에 있을 때 관절 각도(pose) + 그 위치의 robot_xyz 쌍을 기록
- YOLO가 물체를 감지하면 → robot_xyz 계산 → 가장 가까운 그리드 포인트들 IDW 보간 → 팔 이동
- 그리드가 없는 영역은 엉뚱한 자세로 보간됨

### scan 모드 활용 (권장)

```bash
# 1. 팔 토크 해제
uv run python -m robot.hybrid_arm_controller --side left --release

# 2. scan 모드 진입
uv run python -m robot.hybrid_arm_controller --side left --scan

# 3. 팔을 원하는 위치로 이동 → Enter
#    탑캠 스냅샷 저장됨 → /tmp/scan_preview.png 확인
#    팔끝 픽셀 좌표 입력 (px py)
#    robot_xyz 자동 계산 + 저장
```

> **주의**: scan 모드에서 FK는 사용하지 않음.
> FK 공식이 부정확하여 robot_pos가 틀리게 저장됨.
> 반드시 카메라 probe 방식으로 robot_xyz 취득.

### 그리드 커버리지 원칙

- 마우스(또는 물체)가 놓일 수 있는 모든 위치를 커버
- 인접 포인트 간 거리 150mm 이하 권장
- 범위 밖 위치는 외삽(extrapolation)이라 오차 급증

```bash
# 그리드 확인
uv run python -m robot.hybrid_arm_controller --side left --list

# 특정 포인트로 이동 테스트
uv run python -m robot.hybrid_arm_controller --side left --goto marker_0

# 전체 순회 테스트
uv run python -m robot.hybrid_arm_controller --side left --test
```

---

## 런타임 YOLO 크롭 ROI 전략

**캘리브레이션과 런타임 감지를 분리한다.**

| 단계 | 이미지 | 이유 |
|------|--------|------|
| 캘리브레이션 수집 | **원본 전체 이미지** | intrinsics 기준 일치 필수 |
| ArUco 감지 | 원본 전체 이미지 | 동일 이유 |
| YOLO 런타임 감지 | **크롭+리사이즈** | 소형 물체(버즈 등) 감지율 향상 |

### 런타임 크롭 좌표 역변환

```python
# 책상 영역 크롭 파라미터 (top_snapshot_aruco.png로 책상 귀퉁이 픽셀 확인 후 설정)
CROP_X, CROP_Y = 193, 197   # 책상 좌상단 픽셀 (원본 기준) ← 실측 필요
CROP_W, CROP_H = 894, 406   # 책상 영역 픽셀 크기 ← 실측 필요

# YOLO 입력: 크롭 이미지를 640×640 리사이즈
scale_x = 640 / CROP_W
scale_y = 640 / CROP_H

# YOLO 결과 (cx_crop, cy_crop) → 원본 픽셀 역변환
px_full = CROP_X + cx_crop / scale_x
py_full = CROP_Y + cy_crop / scale_y

# 이후 원본 좌표로 deproject → cam_xyz → Kabsch → robot_xyz
```

> CROP_X, CROP_Y 실측: `uv run python -m robot.calibration --detect-aruco` 후
> `/tmp/top_snapshot_aruco.png` 에서 책상 귀퉁이 픽셀 확인

### 왼팔/오른팔 분리

이미지 ROI 크롭으로 분리하지 않는다. robot_xyz 기준 좌표 필터링으로 분기:

```python
# detect_and_approach.py 또는 coordinator 에서
if robot_xyz[1] < 0:   # y < 0 → 왼쪽
    side = "left"
else:
    side = "right"
```

---

## 주요 주의사항

### 하드웨어

| 항목 | 내용 |
|------|------|
| 구조물 높이 | 캘리브 수집 ~ 그리드 수집 ~ 실제 운영 모두 동일해야 함. 높이 바뀌면 z값 전체 틀어짐 |
| 팔 베이스 위치 | 캘리브레이션 때와 동일한 위치 고정 필수 |
| 탑캠 위치 | 움직이면 캘리브레이션 전체 무효. 재수집 필요 |

### 모터 방향

| 관절 | 방향 | 비고 |
|------|------|------|
| shoulder_lift | **음수 = 위, 양수 = 아래** | 직관과 반대 |
| gripper | drive_mode=1 → **부호 반전** | 나머지는 drive_mode=0 |
| lift_offset | shoulder_lift에서 **빼야** 올라감 | `--lift-offset 15` → -15° 적용 |

```python
# 수동 정규화 시 반드시 적용
deg = (raw - mid) * (360.0 / 4095.0)
if calib.get(name, {}).get("drive_mode", 0) == 1:
    deg = -deg  # gripper만 해당
```

### 홈 포즈 경유 스킵 조건

```python
# hybrid_arm_controller.py
HOME_SKIP_LIFT_THRESHOLD_DEG = 15.0   # shoulder_lift < 15° 이면 스킵
HOME_SKIP_ELBOW_THRESHOLD_DEG = 40.0  # abs(elbow_flex) < 40° 이면 스킵
# 두 조건 모두 만족해야 스킵 (하나라도 초과 → 홈 경유)
```

### 파일 경로

```
calibration/camera_robot.json           ← Kabsch 캘리브레이션 결과
config/lerobot/approach_grid_left.json  ← 왼팔 접근 그리드
config/lerobot/approach_grid_right.json ← 오른팔 접근 그리드 (별도 수집 필요)
config/lerobot/home_pose_left.json      ← 왼팔 홈 포즈
config/lerobot/home_pose_right.json     ← 오른팔 홈 포즈 (별도 수집 필요)
docs/aruco_print/marker_ID0~14.png      ← 출력용 ArUco 마커 (A4 페이지 맞춤)
```

---

## 세션 이력 및 현재 캘리브레이션 상태

### 2026-05-23 세션 결과

**실제 진행 사항**

- 마커 10개 출력 (A4 페이지 맞춤, 140mm 실제 크기)
- 책상에 테이프로 고정
- 왼팔 8포인트 수집 (IDs 0-7), 오른팔 8포인트 수집 (IDs 8-15)
- 총 16포인트 calibration/camera_robot.json 저장

**현재 상태**: `calibration/camera_robot.json` — 왼팔 8점, 오차 89.4mm (3D) / 72mm (XY)

---

### 핵심 발견: 양팔 혼합 = 캘리브레이션 파괴

**증상**: 왼팔 8점만 → 85mm, 왼팔+오른팔 16점 → 289mm (오차 3.4배 증가)

**원인**: 왼팔 FK와 오른팔 FK는 **각자 자신의 베이스 프레임** 기준 좌표다.

```
왼팔  cam_x = +0.19 ~ +0.56  →  robot_x = 0 ~ +0.19m   (카메라 오른쪽)
오른팔 cam_x = -0.45 ~ -0.04  →  robot_x = 0 ~ +0.19m  (카메라 왼쪽)
```

카메라 기준으로 완전히 반대편(cam_x 부호 반대)인데 robot_x 범위가 동일 → 단일 강체 변환 불가능.  
Kabsch SVD가 모순된 구속조건을 억지로 풀어서 오차 폭발.

**규칙**: 한 캘리브레이션 파일 = 한 팔만. 두 팔 혼합 절대 금지.

```bash
# 오른팔 별도 캘리브레이션 (별도 파일 미지원 → 임시 방법)
# 현재 코드는 calibration/camera_robot.json 단일 파일만 지원
# 오른팔 태스크 추가 시 오른팔 기준으로 재수집 필요
```

---

### 현재 89.4mm 오차 원인 분석

왼팔 8개 포인트 개별 XY 오차:

| ID | cam_x | cam_y | robot_x | robot_y | XY오차 | 의심 |
|----|-------|-------|---------|---------|-------|------|
| 0  | +0.44 | -0.26 | +0.142  | +0.135  | 54.8mm | |
| 1  | +0.44 | **-0.12** | +0.173  | -0.033  | **99.7mm** | ID0(cam_y=-0.26)과 같은 열, 위아래 혼동 의심 |
| 2  | +0.41 | +0.01 | +0.125  | -0.162  | 47.9mm | |
| 3  | +0.56 | +0.00 | -0.028  | -0.183  | 33.7mm | |
| 4  | +0.23 | -0.14 | +0.183  | -0.013  | 51.8mm | |
| 5  | +0.23 | **-0.28** | +0.189  | +0.067  | **102.8mm** | ID4(cam_y=-0.14)과 같은 열, 위아래 혼동 의심 |
| 6  | +0.19 | +0.01 | +0.172  | -0.077  | 84.8mm | |
| 7  | +0.28 | +0.12 | +0.137  | -0.143  | **101.1mm** | 팔 도달 경계 부근 FK 오차 |

**오차 원인 2가지**:
1. **위아래 마커 혼동**: ID0↔ID1, ID4↔ID5 쌍이 cam_x 거의 동일 → 같은 열에서 위/아래 구분 실패 가능
2. **팔 높이 불균일**: robot_z 범위 0.018m~0.140m (12cm 차이) → 높이가 낮을수록 FK 오차 더 큼

**다음 수집 시 개선**:
- 수집 시 모든 포인트에서 **gripper 높이 책상+5~8cm 통일** (robot_z ≈ 0.05~0.08m 유지)
- 같은 열 마커는 로봇을 먼저 뒤쪽/앞쪽으로 이동하면서 어느 마커 위인지 시각 확인 후 Enter
- 마커 ID 번호를 책상에 눈에 띄게 적어두면 혼동 방지

---

## 다음 세션 시작 체크리스트

### 캘리브레이션 재수집 (권장)

- [ ] 탑캠 위치/높이 고정 확인 (0.83m, 이전 세션 동일 위치)
- [ ] 마커가 책상에 그대로 있으면 그대로 사용 (재출력 불필요)
- [ ] `--detect-aruco` 실행 → 감지 ID 확인
- [ ] **[핵심]** `--collect --from-aruco --auto-fk --side left` 수집 시 **모든 포인트에서 gripper 높이 책상+5~8cm 유지**
- [ ] `--error` 로 평균 오차 확인 → 목표: XY 50mm 이하
- [ ] 오차 50mm 이하 달성 후 scan 모드로 접근 그리드 수집

### 캘리브레이션 없이 바로 그리드 수집만 할 경우

- [ ] 현재 파일(89.4mm, 왼팔 8점) 그대로 사용
- [ ] scan 모드로 접근 그리드 수집 (팔 도달 가능 전 영역)
- [ ] `detect_and_approach.py --dry-run` 으로 전체 파이프라인 검증

---

## 오른팔 셋업 체크리스트

- [ ] 오른팔용 robot.env 설정 (`ARM_RIGHT_ROBOT_PORT`, `ARM_RIGHT_ROBOT_ID`)
- [ ] `calibration/lerobot/shared/robots/so_follower/right.json` 존재 확인
- [ ] 홈 포즈 기록: `config/lerobot/home_pose_right.json`
- [ ] 접근 그리드 수집: `approach_grid_right.json` (좌팔과 독립적으로 수집)
- [ ] `--lift-offset` 값 오른팔 기준 재확인

---

## 빠른 참조 명령어

```bash
# 마커 생성 (필요 시)
uv run python -m robot.calibration --gen-markers 1 --dict DICT_4X4_100 --start-id N --cols 1 --output /tmp/marker_IDN.png

# 캘리브레이션
uv run python -m robot.calibration --detect-aruco              # 마커 감지
uv run python -m robot.calibration --collect --from-aruco --auto-fk --side left  # 포인트 수집
uv run python -m robot.calibration --calibrate                 # 재계산
uv run python -m robot.calibration --error                     # 오차 확인
uv run python -m robot.calibration --probe PX PY               # 픽셀 → robot xyz

# 그리드 관리
uv run python -m robot.hybrid_arm_controller --side left --release      # 토크 해제
uv run python -m robot.hybrid_arm_controller --side left --scan         # 대화형 수집
uv run python -m robot.hybrid_arm_controller --side left --record --pos X Y Z --label NAME
uv run python -m robot.hybrid_arm_controller --side left --list         # 목록
uv run python -m robot.hybrid_arm_controller --side left --read-joints  # 현재 관절 + FK

# 전체 파이프라인 테스트
uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --dry-run --save-debug
uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --log --save-debug
```
