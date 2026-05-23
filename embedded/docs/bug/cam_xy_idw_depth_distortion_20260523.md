# IDW 보간 depth 왜곡 버그 (2026-05-23)

발견자: 김건호 + Claude  
파일: `embedded/robot/hybrid_arm_controller.py` (`interpolate_pose`)  
영향: Phase 1 좌표 기반 접근 — 팔이 엉뚱한 마커 위치로 이동

---

## 증상

ArUco 마커 5로 이동 시 마커 14 위치로 감. 마커 0과 1이 거의 같은 곳으로 감.

## 근본 원인: robot_xy 공간에서의 depth 왜곡

### 배경
캘리브레이션 변환: `robot_xyz = R @ cam_xyz + t` (Kabsch SVD rigid body transform)

IDW 보간은 가까운 k=4개 그리드 포인트의 관절값을 거리 역수(1/d) 가중평균한다.
**이 "거리"를 어느 좌표 공간에서 계산하느냐**가 핵심.

### 문제: robot_xy 공간의 거리 왜곡

회전행렬 R이 cam_z(깊이)를 robot_x, robot_y에 섞어넣는다:

```
robot_x = 0.854*cam_x + 0.008*cam_y − 0.520*cam_z + t_x
                                       ^^^^^
                                       R[0][2] = -0.520
```

**ArUco 마커**(테이블 위)와 **팔끝**(테이블 위 ~10cm)의 depth가 다르다:
- ArUco cam_z ≈ 0.82m (테이블 표면)
- 팔끝 cam_z ≈ 0.72m (그리퍼가 테이블 위에 있음)
- Δz = 0.10m

이 depth 차이가 robot_xy에 미치는 영향:
```
Δrobot_x = R[0][2] × Δz = -0.520 × 0.10 = -52mm
Δrobot_y = R[1][2] × Δz = -0.135 × 0.10 = -14mm
→ 합계 ~54mm 위치 편향
```

같은 (cam_x, cam_y) 위치인데도 depth만 다르면 robot_xy가 54mm 밀린다.

### 결과: 엉뚱한 이웃 선택

마커 5에 대한 nearest neighbor 비교:

| 좌표 공간 | 1위 이웃 | 거리 | pan 각도 | 팔 이동 방향 |
|-----------|----------|------|----------|-------------|
| robot_xy (버그) | scan_41 | 23mm | 93.8° | ← 마커 14 쪽 |
| **cam_xy (수정)** | **scan_17** | **21mm** | **78.7°** | **← 마커 5 쪽** |

마커 5와 마커 14가 robot_xy에서 같은 이웃을 공유하면서 같은 위치로 이동했다.
cam_xy에서는 올바르게 다른 이웃이 선택된다.

---

## 해결

`interpolate_pose()`에 `cam_xy` + `calib_R_t` 파라미터 추가.
제공 시 그리드 포인트를 `R^T @ (robot - t)` 로 cam 공간으로 역변환 후 2D 거리 계산.

```python
# 수정 전 (robot_xy 공간)
target = grid.interpolate_pose(rpos, k=4)

# 수정 후 (cam_xy 공간, depth 왜곡 회피)
target = grid.interpolate_pose(
    rpos, k=4,
    cam_xy=(cam[0], cam[1]),
    calib_R_t=(R, t),
)
```

### 왜 cam_xy 공간이 정확한가

- cam_xy는 카메라 센서에서 직접 측정한 값 (depth 무관)
- 그리드 수집 시와 조회 시 모두 같은 카메라를 사용
- z(depth)를 무시하므로 팔끝/테이블 높이 차이에 영향받지 않음
- 물리적 거리에 가장 근접한 2D 메트릭

### 왜 robot_xy 공간이 틀린가

- R이 cam_z를 robot_x, robot_y에 회전 (R[0][2]=-0.520)
- 팔끝 depth ≠ ArUco depth → 같은 위치도 robot_xy에서 ~54mm 편향
- 2D nearest neighbor가 물리적 거리를 반영하지 못함
- 결과: 물리적으로 먼 포인트가 가깝게, 가까운 포인트가 멀게 보임

---

## 영향 범위

- `aruco_approach_test.py`: cam_xy 모드 적용 완료
- `hybrid_arm_controller.py`: `interpolate_pose()` cam_xy 지원 추가 완료
- **Phase 1 운영 코드** (`approach_to_target` 등): cam_xy 모드로 호출하도록 수정 필요
- 왼팔: 동일 문제 잠재하지만 캘리브 오차 89mm로 작아 증상 경미할 수 있음

## 교훈

1. 캘리브레이션 회전행렬이 depth를 xy에 섞는다는 점을 인지해야 함
2. IDW 보간의 거리 메트릭은 수집·조회 좌표의 depth가 일관될 때만 유효
3. 카메라-로봇 변환 후 2D 거리 ≠ 물리적 2D 거리 (depth 혼입)
4. **cam_xy 공간이 depth-invariant하므로 2D 탐색에 적합**
