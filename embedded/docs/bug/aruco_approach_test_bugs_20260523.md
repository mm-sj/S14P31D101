# Bug Report: aruco_approach_test.py (2026-05-23)

발견자: 김건호  
파일: `embedded/scripts/lerobot/runtime/aruco_approach_test.py`  
관련 파일: `embedded/config/lerobot/approach_grid_right.json`

---

## BUG-1: [Y/n] 프롬프트에서 n 이외의 입력이 이동을 유발

### 증상
- "10번 입력하면 마커 10이 아니라 1번으로 간다"
- "11을 입력하면 10으로 간다"

### 원인
```python
# 수정 전 (버그)
ans = input(f"  마커 ID {mid} 로 이동? [Y/n]: ").strip().lower()
if ans == "n":   # "n"이 아닌 모든 입력 → 이동 실행
    continue
```
사용자가 이동하려는 마커 ID(예: "10")를 입력하면, "n"이 아니므로 **현재 표시 중인 마커**로 이동함.  
마커 1 표시 중 → "10" 입력 → 마커 1 이동.  
마커 10 표시 중 → "11" 입력 → 마커 10 이동.

### 수정
```python
# 수정 후
ans = input(f"  마커 ID {mid} 로 이동? [Enter=이동 / n=스킵]: ").strip().lower()
if ans not in ("", "y"):   # Enter 또는 "y"만 이동
    continue
```

---

## BUG-2: 캘리브 오차로 인해 엉뚱한 그리드 포인트로 이동

### 증상
- "마커 ID 2로 이동" 선택 시 `marker_3` 포즈로 팔이 이동함
- 출력: `nearest : marker_3  거리=95mm`

### 원인
```
cam_xyz(마커2) → 캘리브 변환(오차 114mm) → robot_xyz 예측값 오차
→ find_nearest() 가 오차 때문에 marker_2보다 marker_3이 더 가깝다고 판단
```
reprojection error 114mm인 상태에서 캘리브 변환된 robot_xyz로 nearest를 찾으면
그리드에 저장된 실제 포즈와 다른 포인트가 선택될 수 있음.

수치:
- 마커 2의 캘리브 예측 robot_xyz: `(+0.0285, +0.2947)`
- marker_2 그리드 저장값: `(+0.074, +0.1952)` → 거리 109mm
- marker_3 그리드 저장값: `(-0.0124, +0.2086)` → 거리 95mm ← nearest 선택됨

### 수정
그리드에 `marker_{id}` 레이블이 존재하면 캘리브 변환을 우회하고 **직접 라벨 매칭**:
```python
label_map = {p["label"]: p for p in grid._points}

if marker_label in label_map:
    target = label_map[marker_label]   # 직접 매칭 (캘리브 오차 무관)
else:
    # fallback: 캘리브 변환 → find_nearest
    ...
```
ArUco ID를 이미 알고 있으므로 `marker_{id}` 레이블이 있으면 변환 불필요.

---

## BUG-3: marker_6, marker_7 그리드 데이터 오기록

### 증상
캘리브레이션 예측값 vs 그리드 저장값 비교:
```
marker_6: 예측 robot_x=+0.1895  그리드 저장=+0.1985  차이=~40mm (y 방향)
marker_7: 예측 robot_x=+0.3149  그리드 저장=+0.1913  차이=~130mm (x 방향!)
```

### 원인
marker_7 수집 시 팔이 마커 7 위치에 있지 않은 상태에서 Enter를 눌렀거나,
다른 마커 수집 도중 잘못된 타이밍에 기록된 것으로 추정.
(marker_6은 오차 범위 경계, marker_7은 130mm 오차로 명확한 오기록)

### 수정
해당 포인트 삭제 후 재수집:
```python
d['points'] = [p for p in d['points'] if p['label'] not in ('marker_6', 'marker_7')]
```
그리드: 13개 → 11개 (marker_6, marker_7 제거 완료)

---

## 현재 상태 (수정 후)

| 항목 | 상태 |
|------|------|
| `aruco_approach_test.py` 입력 버그 | ✅ 수정 완료 |
| `aruco_approach_test.py` 라벨 직접 매칭 | ✅ 수정 완료 |
| `approach_grid_right.json` marker_6/7 삭제 | ✅ 완료 |
| marker_6, marker_7 재수집 | ⬜ 필요 |

## 재수집 명령
```bash
uv run python -m robot.calibration --collect --from-aruco --auto-fk right --side right
# 마커 6, 7 위치에 팔 올린 후 Enter → 자동으로 그리드에도 저장됨
```
