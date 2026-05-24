"""수집된 16개 대응점으로 left 캘리브레이션 계산 후 저장 (토크 잠금 재수집)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from robot.calibration import CameraRobotCalibration, calib_path

# cam_xyz (probe 결과), robot_xyz (read-joints FK 결과)
# 수집 방식: --release → 위치 → --enable-torque → --probe && --read-joints
# pixel 503,272 depth 실패 → && 로 read-joints 미실행 → 자동 제외 (16쌍 clean)
pairs = [
    # (cam_xyz,                        robot_xyz)
    ([0.1180, -0.2937, 0.8076],  [0.1666,  0.0553, 0.1808]),  # pixel (381,104)
    ([0.2428, -0.2950, 0.7997],  [0.1966,  0.0815, 0.1467]),  # pixel (442,102)
    ([0.2282, -0.2392, 0.8137],  [0.2029,  0.0575, 0.1481]),  # pixel (433,131)
    ([0.1570, -0.2108, 0.8260],  [0.1975,  0.0296, 0.1640]),  # pixel (398,146)
    ([0.2823, -0.1829, 0.8062],  [0.2037,  0.0309, 0.1119]),  # pixel (460,157)
    ([0.1812, -0.1203, 0.8200],  [0.2096, -0.0126, 0.1586]),  # pixel (410,188)
    ([0.2594, -0.1223, 0.8193],  [0.2095, -0.0216, 0.1270]),  # pixel (447,187)
    ([0.1186, -0.0508, 0.8266],  [0.1526, -0.0377, 0.1479]),  # pixel (380,221)
    ([0.2422, -0.0546, 0.8186],  [0.2009, -0.0660, 0.1403]),  # pixel (439,219)
    ([0.1681,  0.0368, 0.8282],  [0.1740, -0.0846, 0.1673]),  # pixel (403,262)
    ([0.3041,  0.0087, 0.8089],  [0.1750, -0.1127, 0.1197]),  # pixel (470,249)
    ([0.2531,  0.0655, 0.8127],  [0.1627, -0.1262, 0.1642]),  # pixel (445,276)
    # pixel (503,272) depth 실패 → skip
    ([0.4449,  0.0778, 0.8102],  [0.0650, -0.1826, 0.0845]),  # pixel (537,282)
    ([0.3143,  0.1110, 0.8081],  [0.1310, -0.1577, 0.1577]),  # pixel (475,298)
    ([0.2606,  0.1415, 0.8036],  [0.1307, -0.1549, 0.1665]),  # pixel (450,313)
    ([0.3768,  0.1599, 0.8124],  [0.0950, -0.1867, 0.1539]),  # pixel (504,321)
]

cal = CameraRobotCalibration()
for cam, rob in pairs:
    cal.add_point(cam, rob)

print(f"입력 점 수: {cal.num_points}개")
R, t, err = cal.compute()
print(f"reprojection error: {err*1000:.1f}mm", end="  ")
if err <= 0.010:
    print("✓ 우수")
elif err <= 0.020:
    print("△ 허용")
elif err <= 0.050:
    print("△ 보통")
else:
    print("✗ 오차 큼")

save_path = calib_path("left")
cal.save(save_path)
print(f"저장: {save_path}")

# 기존 대비 개선 확인
print(f"\n기존 error: 89.4mm  →  새 error: {err*1000:.1f}mm (16쌍, 토크 잠금 재수집)")
