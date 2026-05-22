# Phase 1 (하이브리드 접근) 인수인계

> **상태 (2026-05-23)**: 왼팔 정상 동작 검증 완료. 오른팔 그리드 자세 비정상 12개 후처리 대기.

탑캠으로 책상 위 물체 감지 → 캘리브레이션 → 그리드 IDW 보간 → 팔이 접근. Phase 2 ACT가 잡기 직전 단계까지 책임.

---

## 1. 빠른 시작 (이미 셋업된 상태라면)

```bash
# 카메라 서버가 떠있어야 함 (ws://localhost:8001/camera/top)

# 왼팔 — 마우스 5분 추적 데모 (검증된 정상 동작)
uv run python scripts/lerobot/runtime/track_demo.py --side left --duration 300 --force --conf 0.1 --save-debug
```

`--side right` 는 그리드 후처리 후 사용 가능.

---

## 2. 시스템 흐름

```
탑캠(D456) ───▶ YOLO mouse 감지 ───▶ depth deproject ───▶ cam_xyz
                                                              │
                                                              ▼
                                                       Kabsch SVD (캘리브)
                                                              │
                                                              ▼
                                                          robot_xyz
                                                              │
                                                              ▼
                                                       IDW 보간 (그리드, x/y만)
                                                              │
                                                              ▼
                                                  joint angles (저장된 자세)
                                                              │
                                                              ▼
                                                     SO-ARM101 이동
                                                              │
                                                              ▼
                                                        ACT(Phase 2) 트리거
```

**원칙**: Phase 1은 "근처로만" (±50~100mm). Phase 2 ACT가 정밀하게 잡음.

---

## 3. 핵심 파일 목록

### 데이터 (오늘 생성)
| 파일 | 내용 | 상태 |
|------|------|------|
| `calibration/camera_robot_left.json` | 왼팔 Kabsch (R, t) + 8점 | 89mm 오차, 사용 가능 |
| `calibration/camera_robot_right.json` | 오른팔 Kabsch + 8점 | 114mm 오차, 사용 가능 |
| `config/lerobot/approach_grid_left.json` | 왼팔 그리드 39점 | 검증 OK |
| `config/lerobot/approach_grid_right.json` | 오른팔 그리드 29점 | **자세 12개 비정상** — 후처리 대기 |
| `config/lerobot/home_pose_left.json` | 왼팔 홈 포즈 | OK |

### 코드 (오늘 작성/수정)
| 파일 | 역할 |
|------|------|
| `robot/calibration.py` | Kabsch SVD, FK, ArUco 감지, 마커 생성, CLI |
| `robot/hybrid_arm_controller.py` | ApproachPoseGrid, ArmController, scan CLI |
| `scripts/lerobot/runtime/detect_and_approach.py` | 한 번 감지 + 이동 (dry-run, save-debug, log 옵션) |
| `scripts/lerobot/runtime/track_demo.py` | N초 연속 마우스 추적, 감지율 통계 |

### 인쇄 자료
| 폴더 | 내용 |
|------|------|
| `embedded/docs/aruco_print/marker_ID0~14.png` | A4 1장당 1개 (150mm) |
| `embedded/docs/aruco_print/sheet_2x_ID*.png` | A4 1장당 2개 (76mm) |

---

## 4. 사전 준비

### 4.1 하드웨어
- Jetson Orin Nano 2호기 (`192.168.10.2`)
- Intel RealSense D456 책상 위 **0.83m 고정** (절대 옮기지 말 것)
- SO-ARM101 양팔 (`/dev/so101_left`, `/dev/so101_right`)

### 4.2 소프트웨어
```bash
# uv 환경 (Python 3.10)
cd /home/gunho/S14P31D101/embedded
uv sync

# ImageMagick (scan 모드 자동 뷰어용)
sudo apt install imagemagick

# YOLO 모델 — 첫 실행 시 자동 다운로드 (yolov8n.pt)
```

### 4.3 카메라 서버 실행 확인
```bash
# WS 응답 확인
curl -i http://localhost:8001/camera/top 2>&1 | head -3
# 또는 안 떠 있으면 j2.sh에서 toggle
```

---

## 5. 처음부터 셋업 (양팔)

### Step 1. ArUco 마커 인쇄 + 배치

```bash
# 마커 PNG 위치
ls embedded/docs/aruco_print/
# marker_ID0.png ~ marker_ID14.png  (한 장에 1개, 150mm)
# sheet_2x_ID0-1.png ~ sheet_2x_ID14-15.png  (한 장에 2개, 76mm)

# A4 페이지 맞춤으로 인쇄
# 책상에 8~15개 분산 배치, 테이프 고정
```

**팔별 캘리브 시 주의**: 그 팔이 도달 가능한 영역에만 마커 배치 (왼팔/오른팔 각자).

### Step 2. 마커 자동 감지 확인

```bash
uv run python -m robot.calibration --detect-aruco

# → /tmp/aruco_markers.json 저장
# → /tmp/top_snapshot_aruco.png 에서 감지 결과 시각 확인
```

### Step 3. 캘리브레이션 (한 팔씩)

```bash
# 왼팔 (자동: 각 마커 위로 팔 이동 → Enter)
uv run python -m robot.calibration --collect --from-aruco --auto-fk --side left

# 오차 확인 (목표: XY 50mm 이하)
uv run python -m robot.calibration --verify --side left

# 오른팔도 같은 방식
uv run python -m robot.calibration --collect --from-aruco --auto-fk --side right
uv run python -m robot.calibration --verify --side right
```

**캘리브 수집 시 권고**:
- 그리퍼 높이 5~8cm 통일 (책상 위)
- 같은 열 마커는 시각 확인하면서 ID 헷갈리지 않기
- 8점 이상 (10~16 권장)

### Step 4. 접근 자세 그리드 수집

```bash
# 토크 해제 → 팔 자유롭게
uv run python -m robot.hybrid_arm_controller --side left --release

# 그리드 수집 (자동 display 뷰어 + 키보드 입력)
uv run python -m robot.hybrid_arm_controller --side left --scan --type-pixel
```

`--type-pixel` 모드 동작:
1. ImageMagick `display` 자동 백그라운드 띄움 (1초마다 갱신)
2. 라벨 + Enter → 탑캠 스냅샷 갱신
3. 뷰어에서 그리퍼 위치에 마우스 갖다 댐 → 픽셀 좌표 헤더에 표시
4. 터미널에 `480 250` 식으로 입력
5. robot_xyz 자동 계산 + 자세 저장

**그리드 수집 권고** (오른팔 비정상 자세 사례 교훈):
- **자세를 자연스럽게**: shoulder_pan ±30°, shoulder_lift ±60° 이내 유지
- 그리퍼 손가락 사이 **빈 공간** 픽셀 (책상 표면이 보이는 곳) 찍기
- 책상 도달 영역 전체 커버 (15~30점)
- 양팔 mirror 구조라 자세 만들 때 좌우 방향 헷갈리지 말기

### Step 5. 검증

```bash
# 한 번 감지 + dry-run (이동 X)
uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --dry-run --save-debug --log --conf 0.1

# 결과 로그 확인
cat /tmp/detect_approach_last.json | python3 -m json.tool

# 5분 추적 데모 (실제 이동)
uv run python scripts/lerobot/runtime/track_demo.py --side left --duration 300 --force --conf 0.1 --save-debug
```

---

## 6. 기술 상세

### 6.1 좌표계
| 프레임 | 원점 | 단위 |
|--------|------|------|
| 카메라 (cam) | D456 광학 중심 | m |
| 로봇 베이스 (robot) | 각 팔의 어깨 모터 축 | m |

**핵심**: 양팔은 **다른 베이스 프레임**. 캘리브 파일 분리 필수 (`camera_robot_left.json` / `_right.json`). 한 파일에 양팔 섞으면 Kabsch가 모순된 변환을 학습 → 오차 100mm → 290mm로 폭발 (실측).

### 6.2 Kabsch SVD (`robot/calibration.py`)
- 입력: `(cam_xyz, robot_xyz)` 쌍 N≥4
- SVD 분해로 최소제곱 회전+평행이동 학습
- `robot_xyz ≈ R @ cam_xyz + t`
- reprojection error = 학습 쌍의 평균 거리 오차

### 6.3 IDW 보간 (`robot/hybrid_arm_controller.py`)
```python
# k=4 가까운 그리드 점의 가중 평균
weights = 1.0 / (distance² + ε)
target_pose = Σ weights * grid_pose / Σ weights
```
**z는 무시** — x, y만 거리 계산에 사용. 그리드 점들의 z는 메타데이터.

### 6.4 안전 옵션 (`_safety_check`)
| 옵션 | 동작 |
|------|------|
| (기본) | 위험 시 `[y/N]` 묻기 |
| `auto_skip_dangerous=True` | 위험 자세 자동 스킵 (안전 우선) |
| `force_continue=True` | 위험 무시 강제 진행 |
| 위험 기준 | 임의 관절 Δ > 60° |

`track_demo --force` 는 후자.

### 6.5 lift-offset
- 그리퍼가 책상에 부딪히지 않게 shoulder_lift를 위로 보정
- 기본 15° (높이 ~7.5mm 위로)
- **shoulder_lift 음수가 위** (모터 방향 직관과 반대 — `feedback_so101_shoulder_lift_direction.md`)
- 코드: `target_pose["shoulder_lift"] -= lift_offset_deg`

### 6.6 그리드 수집 모드 정리
- ~~`--fk` (자동 FK)~~ — 제거됨. 좌표계 불일치로 IDW 부정확.
- `--scan` (기본): cv2 윈도우 클릭 입력 (X11 GUI 필요)
- `--scan --type-pixel`: 키보드 입력 + 자동 display 뷰어 (SSH 친화)

---

## 7. 검증 체크리스트

- [ ] 카메라 서버 떠있음 (port 8001)
- [ ] `--detect-aruco` 로 마커 8개 이상 감지
- [ ] 캘리브 reprojection error XY 50mm 이하 (양호) / 100mm 이하 (사용 가능)
- [ ] 그리드 10점 이상, 책상 도달 영역 커버
- [ ] 모든 그리드 자세 shoulder_pan ±60° 이내 (비정상 제거 또는 재수집)
- [ ] `detect_and_approach --dry-run` 결과 robot_xyz가 실제 마우스 위치와 합리적
- [ ] `track_demo` 에서 마우스 옮기면 따라 이동

---

## 8. 트러블슈팅

### "cv2 윈도우 안 뜸 (Qt xcb error)"
SSH 세션이면 X11 forwarding 없음. 해결:
```bash
DISPLAY=:0 uv run python -m robot.hybrid_arm_controller --side left --scan
# 또는 키보드 모드
uv run python -m robot.hybrid_arm_controller --side left --scan --type-pixel
```

### "마우스 감지 안 됨 (감지율 < 30%)"
- `--conf 0.1` 임계값 낮춤
- 책상 정리 (배경 잡동사니 줄임)
- YOLO 모델 업그레이드: `detect_and_approach.py` line 98 `YOLO("yolov8s.pt")` (정확도↑, 속도↓)

### "팔이 이상한 곳으로 감"
shoulder_pan 큰 값 (±90° 이상) 만으로 비정상이라 단정 X — 왼팔 정상 동작 자세에도 -86~-115° 점 다수 존재. **lift 값과 robot_pos.y** 을 함께 봐야 함.

1. 캘리브 reprojection error 확인 — 100mm 넘으면 캘리브 자체가 원인:
```bash
uv run python -m robot.calibration --verify --side <side>
```
2. 그리드 자세 다중 기준 진단:
```bash
python3 -c "
import json
d = json.load(open('config/lerobot/approach_grid_<side>.json'))
for i,p in enumerate(d['points']):
    pose = p['pose']; rp = p['robot_pos']
    sl, sp = pose['shoulder_lift'], pose['shoulder_pan']
    flags = []
    if abs(sl) > 80: flags.append(f'lift {sl:+.0f}°(과꺾임)')
    if abs(sp) > 60: flags.append(f'pan {sp:+.0f}°')
    if flags: print(f'{i+1} {p[\"label\"]}: {\", \".join(flags)} y={rp[\"y\"]:+.3f}')
"
```
3. FK vs recorded robot_pos 체계적 오프셋 검증 — **양팔 동일 FK 공식 쓰는데 한 팔만 오프셋 크면 그 팔 캘리브가 부정확** (오른팔 사례: dx=+140mm 오프셋 발견).

### "양팔 캘리브 한 파일에 합치니 오차 폭증"
**절대 합치지 말 것**. 각 팔의 베이스 프레임이 다름 → 단일 Kabsch가 모순된 변환을 학습. 좌표계 분리는 필수.

### "그리드 robot_pos와 자세 FK 위치가 큰 차이"
- 100mm 이내: FK 자체 오차 (정상 범위)
- 150mm+: 라벨 밀려쓰기 또는 자세 비정상 의심 → 그 점 제거 또는 재수집

---

## 9. 사고 기록 (한 번 더 안 겪게)

1. **양팔 합쳐서 캘리브** → 89mm → 289mm 오차 폭발. **분리 필수**.
2. **`--fk` 모드 그리드** → 캘리브 좌표계와 불일치, IDW 어긋남. **제거됨**.
3. **자동 수집 자세 비정상** → 사용자가 손으로 자세 만들 때 mirror 구조 헷갈리거나 작업 영역 밖까지 수집 → shoulder_lift +83~+102°, 오른팔이 +y(왼팔 영역) 침범 자세 발생. **자세 검증 + 작업 영역 제한 필요**.
4. **scan 모드 cv2 GUI 실패 (SSH)** → 모든 점 자동 스킵, 그리드 비어있게 됨. **`--type-pixel` 옵션 + 자동 display 뷰어로 해결**.
5. **YOLO 마우스 감지 12%** → 책상 어수선 + conf 너무 높음. **책상 정리 + `--conf 0.1` 로 80%+** 까지 회복.
6. **오른팔 FK 체계적 오프셋** (codex 진단, 2026-05-23) — 왼팔 FK→recorded 오프셋 dx=+12mm (정상), 오른팔 dx=**+140mm** (이상). 원인: `calibration.py:242 fk_end_effector()` 가 좌/우 공통 공식 사용 → 양팔 베이스 원점 차이 미반영. 캘리브 reprojection error 114mm 의 주범. **shoulder_pan 큰 값(±90°+)이 비정상이라고 단정 X** — 왼팔 정상 동작에도 -86~-115° 점 존재. 진짜 비정상 판정 기준: `shoulder_lift |값| > 80°` (왼팔 max 78.9°) + `오른팔에서 robot_y > +0.1` (왼팔 영역 침범).
7. **단순 부호 반전 후처리 불가** (codex 시뮬레이션) — shoulder_pan 부호만 뒤집으면 FK_y가 반대 부호 되어 recorded와 더 멀어짐. IK 없이 후처리로 자세 정상화 불가능 → **재캘리브 + 재수집이 정답**.

### 권고 절차 (오른팔 캘리브/그리드 다시 할 때)
1. **재캘리브**: 마커 8~12개를 책상 **넓은 영역**에 분산 (오른팔 작업 영역만이 아니라 도달 가능한 책상 전 영역). 그리퍼 높이 5~8cm 통일. 목표 reprojection error: **왼팔 수준 (~89mm)** 또는 더 낮게.
2. **그리드 작업 영역 제한**: 오른팔은 **robot_y < 0 방향 중심** 수집. shoulder_pan **-50~+30°** 범위 자세만. shoulder_lift는 **±60° 이내** 권고.
3. **수집 중 즉시 검증**: 매 5점 마다 `--list` 로 자세 값 확인. 극단 값 보이면 그 점 즉시 삭제 + 재시도.

---

## 10. 다음 작업 후보

- 오른팔 그리드 자세 후처리 (비정상 12개 제거 또는 재수집)
- 객체 두께 보정 (박스 옆 책상 depth 측정 → lift-offset 동적 조정)
- YOLO 모델 업그레이드 (yolov8n → yolov8s)
- ROI 크롭으로 소형 객체 감지율 ↑

---

## 부록: 자주 쓰는 명령 모음

```bash
# 캘리브
uv run python -m robot.calibration --detect-aruco
uv run python -m robot.calibration --collect --from-aruco --auto-fk --side {left|right}
uv run python -m robot.calibration --verify --side {left|right}
uv run python -m robot.calibration --probe PX PY            # 픽셀 → cam_xyz
uv run python -m robot.calibration --test X Y Z             # cam_xyz → robot_xyz

# 그리드
uv run python -m robot.hybrid_arm_controller --side {left|right} --release
uv run python -m robot.hybrid_arm_controller --side {left|right} --scan --type-pixel
uv run python -m robot.hybrid_arm_controller --side {left|right} --list
uv run python -m robot.hybrid_arm_controller --side {left|right} --goto LABEL
uv run python -m robot.hybrid_arm_controller --side {left|right} --read-joints

# 검증
uv run python scripts/lerobot/runtime/detect_and_approach.py --side {left|right} --dry-run --save-debug --log --conf 0.1
uv run python scripts/lerobot/runtime/track_demo.py --side {left|right} --duration 60 --force --conf 0.1 --save-debug

# 마커 생성 (필요 시)
uv run python -m robot.calibration --gen-markers N --dict DICT_4X4_100 --start-id 0 --cols 1 --output /tmp/marker.png
```
