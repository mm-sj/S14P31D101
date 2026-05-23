"""카메라 좌표계 → 로봇 베이스 프레임 extrinsic 캘리브레이션.

Kabsch SVD 알고리즘으로 3D↔3D point correspondence에서 rigid transform (R, t) 계산.
탑카메라(D456)의 position_3d를 로봇 베이스 프레임으로 변환할 때 사용.

CLI 사용법:
    # 새 캘리브레이션 수집 (책상에 점 마킹 후 실행)
    uv run python -m robot.calibration --collect

    # 기존 캘리브레이션 오차 확인
    uv run python -m robot.calibration --verify

    # 단일 좌표 변환 테스트
    uv run python -m robot.calibration --test 0.12 0.05 0.55

Python API:
    cal = CameraRobotCalibration()
    cal.add_point([0.12, 0.05, 0.55], [0.23, -0.10, 0.00])
    ...
    R, t, err = cal.compute()
    robot_xyz = cal.transform([0.15, 0.07, 0.52])
    cal.save()
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger("robot.calibration")

ROOT_DIR = Path(__file__).resolve().parents[1]
CALIB_DIR = ROOT_DIR / "calibration"


def calib_path(side: str | None = None) -> Path:
    """side별 캘리브레이션 파일 경로.

    양팔은 각자 다른 베이스 프레임이라 캘리브 파일을 분리해야 한다.
    side=None 또는 'legacy'는 옛 공용 파일 (camera_robot.json) — backward compat.
    """
    if side in ("left", "right"):
        return CALIB_DIR / f"camera_robot_{side}.json"
    return CALIB_DIR / "camera_robot.json"


# 옛 코드 호환용: side='left' 기본 (현재 운영 표준)
DEFAULT_CALIB_PATH = calib_path("left")

MOTOR_NAMES = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]


class CameraRobotCalibration:
    """탑카메라 프레임 → 로봇 베이스 프레임 rigid body transform.

    최소 4개 점 필요, 6개 이상 권장.
    점들이 책상 전체 영역에 골고루 퍼져 있어야 정확도가 높아진다.
    """

    def __init__(self) -> None:
        self._cam_pts: list[list[float]] = []
        self._robot_pts: list[list[float]] = []
        self._R: Optional[np.ndarray] = None  # (3, 3) rotation matrix
        self._t: Optional[np.ndarray] = None  # (3,) translation vector
        self._error_m: Optional[float] = None

    # ------------------------------------------------------------------
    # 점 수집
    # ------------------------------------------------------------------

    def add_point(self, cam_xyz: list[float], robot_xyz: list[float]) -> None:
        """점 대응 쌍 추가.

        Args:
            cam_xyz:   D456 position_3d {x,y,z} 값 (카메라 프레임, 미터)
            robot_xyz: 로봇 베이스 프레임 좌표 (FK로 계산, 미터)
        """
        self._cam_pts.append([float(v) for v in cam_xyz])
        self._robot_pts.append([float(v) for v in robot_xyz])
        # R/t 무효화 — 점 추가 후 compute() 재호출 필요
        self._R = None
        self._t = None
        logger.debug("점 추가 (%d번째): cam=%s  robot=%s", len(self._cam_pts), cam_xyz, robot_xyz)

    def clear_points(self) -> None:
        self._cam_pts.clear()
        self._robot_pts.clear()
        self._R = None
        self._t = None
        self._error_m = None

    @property
    def num_points(self) -> int:
        return len(self._cam_pts)

    @property
    def is_computed(self) -> bool:
        return self._R is not None

    # ------------------------------------------------------------------
    # 행렬 계산 (Kabsch SVD)
    # ------------------------------------------------------------------

    def compute(self) -> tuple[np.ndarray, np.ndarray, float]:
        """Kabsch SVD로 최적 R, t 계산.

        Returns:
            (R, t, reprojection_error_m)
            reprojection_error_m: 평균 오차 (미터), ±0.01m 이하면 우수
        """
        if self.num_points < 4:
            raise ValueError(f"최소 4개 점 필요 (현재 {self.num_points}개)")

        cam = np.array(self._cam_pts, dtype=float)
        rob = np.array(self._robot_pts, dtype=float)

        cam_mean = cam.mean(0)
        rob_mean = rob.mean(0)
        cam_c = cam - cam_mean
        rob_c = rob - rob_mean

        H = cam_c.T @ rob_c
        U, _, Vt = np.linalg.svd(H)
        R = Vt.T @ U.T

        # 반사 보정: det(R) = -1이면 좌표계 반전 → 마지막 열 부호 반전
        if np.linalg.det(R) < 0:
            Vt[-1, :] *= -1
            R = Vt.T @ U.T

        t = rob_mean - R @ cam_mean

        # reprojection error: 예측값과 실제 로봇 좌표 평균 거리
        predicted = (R @ cam.T).T + t
        error = float(np.mean(np.linalg.norm(predicted - rob, axis=1)))

        self._R = R
        self._t = t
        self._error_m = error

        logger.info(
            "캘리브레이션 계산 완료: %d개 점, reprojection error=%.4fm (%.1fmm)",
            self.num_points, error, error * 1000,
        )
        if error > 0.02:
            logger.warning("오차 %.1fmm — 점 위치를 다시 확인하세요 (목표: ≤10mm)", error * 1000)
        return R, t, error

    # ------------------------------------------------------------------
    # 변환
    # ------------------------------------------------------------------

    def transform(self, cam_xyz: list[float] | np.ndarray) -> np.ndarray:
        """카메라 좌표 → 로봇 베이스 좌표 변환.

        Args:
            cam_xyz: D456 position_3d {x,y,z} 또는 길이 3 배열 (미터)

        Returns:
            로봇 베이스 프레임 좌표 np.ndarray shape (3,) (미터)
        """
        if self._R is None:
            raise RuntimeError("compute()를 먼저 실행하거나 load()로 로드하세요.")
        p = np.array(cam_xyz, dtype=float)
        return self._R @ p + self._t

    def transform_dict(self, position_3d: dict) -> dict[str, float]:
        """DetectedObject.position_3d dict → 로봇 프레임 dict 변환."""
        cam = [position_3d["x"], position_3d["y"], position_3d["z"]]
        rob = self.transform(cam)
        return {"x": float(rob[0]), "y": float(rob[1]), "z": float(rob[2])}

    # ------------------------------------------------------------------
    # 저장 / 로드
    # ------------------------------------------------------------------

    def save(self, path: str | Path = DEFAULT_CALIB_PATH) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "num_points": self.num_points,
            "reprojection_error_m": self._error_m,
            "cam_pts": self._cam_pts,
            "robot_pts": self._robot_pts,
            "R": self._R.tolist() if self._R is not None else None,
            "t": self._t.tolist() if self._t is not None else None,
        }
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        logger.info("캘리브레이션 저장: %s", path)

    @classmethod
    def load(cls, path: str | Path | None = None, side: str | None = None) -> "CameraRobotCalibration":
        """캘리브레이션 로드.

        path 우선; path=None 이면 side 사용 (side='left'/'right' 별 파일).
        둘 다 None 이면 옛 공용 파일 (camera_robot.json) — backward compat.
        """
        if path is None:
            path = calib_path(side)
        path = Path(path)
        if not path.exists():
            # side별 파일 없으면 옛 공용 파일 fallback (1회 마이그레이션 안내)
            legacy = CALIB_DIR / "camera_robot.json"
            if side and legacy.exists():
                logger.warning(
                    "side별 파일 %s 없음 → 공용 파일 fallback: %s "
                    "(side별로 재캘리브 권고)", path, legacy
                )
                path = legacy
            else:
                raise FileNotFoundError(
                    f"캘리브레이션 파일 없음: {path}\n"
                    "먼저 `python -m robot.calibration --collect` 를 실행하세요."
                )
        data = json.loads(path.read_text())
        cal = cls()
        cal._cam_pts = data.get("cam_pts", [])
        cal._robot_pts = data.get("robot_pts", [])
        if data.get("R") is not None:
            cal._R = np.array(data["R"])
            cal._t = np.array(data["t"])
            cal._error_m = data.get("reprojection_error_m")
        logger.info(
            "캘리브레이션 로드: %s (%d개 점, error=%.1fmm)",
            path, cal.num_points, (cal._error_m or 0) * 1000,
        )
        return cal

    @property
    def reprojection_error_m(self) -> Optional[float]:
        return self._error_m


# ------------------------------------------------------------------
# FK 헬퍼: LeRobot SOFollower 현재 관절각으로 엔드이펙터 위치 계산
# SO-ARM101 DH 파라미터 기반 (근사값 — 정확한 값은 URDF에서 가져올 것)
# ------------------------------------------------------------------

def fk_end_effector(joint_deg: dict[str, float], side: str = "left") -> np.ndarray:
    """SO-ARM101 풀 FK: joint 각도(도) → 엔드이펙터 위치 (로봇 베이스 프레임, 미터).

    shoulder_pan / shoulder_lift / elbow_flex / wrist_flex 4개 관절 사용.
    wrist_roll 은 위치에 영향 없음 (축 방향 회전). gripper 제외.
    """
    import math

    # SO-ARM101 링크 길이 (미터, 근사)
    L1 = 0.104  # shoulder_lift 축 ~ elbow_flex 축
    L2 = 0.104  # elbow_flex 축 ~ wrist_flex 축
    L3 = 0.060  # wrist_flex 축 ~ 그리퍼 끝단

    pan   = math.radians(joint_deg.get("shoulder_pan",  0.0))
    lift  = math.radians(joint_deg.get("shoulder_lift", 0.0))
    elb   = math.radians(joint_deg.get("elbow_flex",    0.0))
    wrist = math.radians(joint_deg.get("wrist_flex",    0.0))

    # 수직 평면 내 누적 피치
    p1 = lift
    p2 = lift + elb
    p3 = lift + elb + wrist

    reach  = L1 * math.cos(p1) + L2 * math.cos(p2) + L3 * math.cos(p3)
    height = L1 * math.sin(p1) + L2 * math.sin(p2) + L3 * math.sin(p3)

    x = reach * math.cos(pan)
    y = reach * math.sin(pan)
    z = height

    return np.array([x, y, z])


# ------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------

def _cli_collect(save_path: Path) -> None:
    """인터랙티브 점 수집 → 캘리브레이션 계산 → 저장."""
    import os
    import sys

    print("=" * 60)
    print("카메라 ↔ 로봇 캘리브레이션 수집")
    print("=" * 60)
    print()
    print("준비사항:")
    print("  1. 책상 위에 점을 6~8개 마킹 (스티커/테이프)")
    print("  2. 각 점에 대해 아래 입력:")
    print("     - 탑카메라 YOLO position_3d (x, y, z) — 미터")
    print("     - 로봇팔을 텔레오프로 그 점에 터치 → 관절각 → FK 위치")
    print()
    print("최소 4개 (권장 6개 이상). 책상 전체 영역에 골고루 배치.")
    print()

    cal = CameraRobotCalibration()

    # 기존 파일 있으면 이어서 수집할지 확인
    if save_path.exists():
        try:
            existing = CameraRobotCalibration.load(save_path)
            ans = input(f"기존 캘리브레이션 {existing.num_points}개 점 있음. 이어서 추가? [y/N] ").strip().lower()
            if ans == "y":
                for c, r in zip(existing._cam_pts, existing._robot_pts):
                    cal.add_point(c, r)
                print(f"  → {cal.num_points}개 점 로드됨\n")
        except Exception:
            pass

    idx = cal.num_points + 1
    while True:
        print(f"--- 점 {idx} ---")
        cam_in = input("  탑카메라 position_3d (x y z, 미터, 예: 0.12 0.05 0.55) [엔터=완료]: ").strip()
        if not cam_in:
            break
        try:
            cx, cy, cz = map(float, cam_in.split())
        except ValueError:
            print("  [오류] 숫자 3개를 공백으로 구분해 입력하세요.")
            continue

        rob_in = input("  로봇 FK 위치 (x y z, 미터, 예: 0.23 -0.10 0.02): ").strip()
        try:
            rx, ry, rz = map(float, rob_in.split())
        except ValueError:
            print("  [오류] 숫자 3개를 공백으로 구분해 입력하세요.")
            continue

        cal.add_point([cx, cy, cz], [rx, ry, rz])
        print(f"  → 저장 완료 (총 {cal.num_points}개)\n")
        idx += 1

        if cal.num_points >= 4:
            more = input("  점 더 추가? [Y/n] ").strip().lower()
            if more == "n":
                break

    if cal.num_points < 4:
        print(f"[오류] 최소 4개 필요 (현재 {cal.num_points}개). 종료.")
        sys.exit(1)

    print()
    print("캘리브레이션 계산 중...")
    _, _, error = cal.compute()
    print(f"  reprojection error: {error * 1000:.1f}mm", end="  ")
    if error <= 0.010:
        print("✓ 우수")
    elif error <= 0.020:
        print("△ 허용 범위")
    else:
        print("✗ 오차 큼 — 점 위치를 다시 확인하세요")

    cal.save(save_path)
    print(f"  저장: {save_path}")


def _cli_verify(save_path: Path) -> None:
    cal = CameraRobotCalibration.load(save_path)
    if not cal.is_computed:
        _, _, _ = cal.compute()

    cam = np.array(cal._cam_pts)
    rob = np.array(cal._robot_pts)
    predicted = (cal._R @ cam.T).T + cal._t
    errors = np.linalg.norm(predicted - rob, axis=1)

    print(f"캘리브레이션 검증: {cal.num_points}개 점")
    print(f"  평균 오차: {errors.mean() * 1000:.1f}mm")
    print(f"  최대 오차: {errors.max() * 1000:.1f}mm")
    print(f"  최소 오차: {errors.min() * 1000:.1f}mm")
    for i, (c, r, p, e) in enumerate(zip(cal._cam_pts, cal._robot_pts, predicted, errors)):
        print(f"  점 {i+1}: cam={c}  robot={r}  pred={p.round(4).tolist()}  err={e*1000:.1f}mm")


def _cli_test(save_path: Path, cam_xyz: list[float]) -> None:
    cal = CameraRobotCalibration.load(save_path)
    result = cal.transform(cam_xyz)
    print(f"변환 결과: cam={cam_xyz} → robot={result.round(4).tolist()}")


# ------------------------------------------------------------------
# 탑카메라 스냅샷 / 픽셀→3D 프로브 (2호기 D456 전용)
# ------------------------------------------------------------------

_SNAP_IMG    = Path("/tmp/top_snapshot.png")
_SNAP_DEP    = Path("/tmp/top_depth.npy")
_SNAP_INTR   = Path("/tmp/top_intrinsics.json")
_ARUCO_OUT   = Path("/tmp/aruco_markers.json")
_ARUCO_VIZ   = Path("/tmp/top_snapshot_aruco.png")
_ARUCO_SHEET = Path("/tmp/aruco_markers_sheet.png")


def _capture_color_depth():
    """camera_daemon localhost WS(color + depth) 로부터 한 프레임 캡처.

    SHM 대신 WS 를 쓰는 이유: 다른 브랜치 데몬이 top color 를 SHM 에 안 올릴 수 있음.
    localhost WS 는 항상 동작 (expose_ws/expose_depth_ws 가 true).

    Returns:
        (color_bgr, depth_raw_uint16, rs.intrinsics, depth_scale_m)
    """
    import sys

    from vision.network_camera_client import NetworkCameraClient, NetworkDepthClient

    color_client = NetworkCameraClient("top", host="localhost", port=8001)
    color_client.start()
    color = color_client.read_new(timeout_s=5.0)
    color_client.stop()
    if color is None:
        print("[오류] color 프레임 수신 실패 (ws://localhost:8001/camera/top, 5s 초과)")
        print("  camera_daemon 실행 + cameras_jetson_two.yaml 의 top.expose_ws=true 확인")
        sys.exit(1)

    depth_client = NetworkDepthClient("top", host="localhost", port=8001)
    depth_client.start()
    depth_frame = depth_client.read_new_depth(timeout_s=5.0)
    intr = depth_client.rs_intrinsics
    depth_client.stop()

    if depth_frame is None or intr is None:
        print("[오류] depth 프레임/intrinsics 수신 실패 (ws://localhost:8001/camera/top_depth)")
        print("  cameras_jetson_two.yaml 의 top.expose_depth_ws=true 확인")
        sys.exit(1)

    return color, depth_frame._data, intr, depth_frame._scale


def _sample_depth_3d(px: float, py: float, depth: np.ndarray, scale: float, intr):
    """픽셀 (px, py) 에서 3×3 패치 평균 depth 로 3D 좌표 계산. 실패 시 None."""
    import pyrealsense2 as rs

    pxi, pyi = int(round(px)), int(round(py))
    patch = depth[max(0, pyi - 1):pyi + 2, max(0, pxi - 1):pxi + 2].astype(float)
    valid = patch[patch > 0]
    if len(valid) == 0:
        return None
    z = float(valid.mean()) * scale
    return rs.rs2_deproject_pixel_to_point(intr, [float(px), float(py)], z)


def _cli_snapshot(serial: str | None) -> None:
    """D456 한 프레임 저장 → /tmp/top_snapshot.png + top_depth.npy + top_intrinsics.json"""
    import cv2
    import json as _json

    if serial:
        print("[경고] --serial 은 camera_daemon 실행 중에는 무시됩니다.")

    color, depth_raw, intr, depth_scale = _capture_color_depth()

    cv2.imwrite(str(_SNAP_IMG), color)
    np.save(str(_SNAP_DEP), depth_raw)
    _json.dump(
        {"fx": intr.fx, "fy": intr.fy, "ppx": intr.ppx, "ppy": intr.ppy,
         "scale": depth_scale, "width": intr.width, "height": intr.height},
        open(str(_SNAP_INTR), "w"),
    )
    print("저장 완료:")
    print(f"  이미지:     {_SNAP_IMG}")
    print(f"  depth:      {_SNAP_DEP}")
    print(f"  intrinsics: {_SNAP_INTR}")


# ------------------------------------------------------------------
# ArUco 마커 — 자동 검출 (스티커 + 픽셀 수기 입력 대체)
# ------------------------------------------------------------------

_ARUCO_DEFAULT_DICT = "DICT_4X4_50"


def _cli_gen_markers(
    count: int,
    dict_name: str,
    marker_px: int,
    start_id: int = 0,
    cols: int = 1,
    output_path: str | Path = _ARUCO_SHEET,
) -> None:
    """ArUco 마커 시트 PNG 생성 → /tmp/aruco_markers_sheet.png

    A4 인쇄 후 잘라서 책상에 부착.
    """
    import cv2
    import sys

    if not hasattr(cv2.aruco, dict_name):
        print(f"[오류] 알 수 없는 dict: {dict_name}. 예: DICT_4X4_50 / DICT_5X5_100")
        sys.exit(1)

    aruco_dict = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dict_name))

    if cols < 1:
        print("[오류] --cols 는 1 이상이어야 합니다.")
        sys.exit(1)

    quiet = marker_px // 6   # 흰색 여백 (quiet zone) — 감지율 향상
    cell = marker_px + quiet * 2  # 마커 + 양쪽 여백
    gap = 20
    label_h = 32
    rows = (count + cols - 1) // cols
    W = cols * (cell + gap) + gap
    H = rows * (cell + gap + label_h) + gap
    canvas = np.full((H, W), 255, dtype=np.uint8)

    for i in range(count):
        mid = start_id + i
        marker = cv2.aruco.generateImageMarker(aruco_dict, mid, marker_px)
        c, r = i % cols, i // cols
        ox = gap + c * (cell + gap)  # 셀 시작 x
        oy = gap + r * (cell + gap + label_h)  # 셀 시작 y
        # 흰 배경 박스
        canvas[oy:oy + cell, ox:ox + cell] = 255
        # 마커 (quiet zone 안쪽에 배치)
        canvas[oy + quiet:oy + quiet + marker_px,
               ox + quiet:ox + quiet + marker_px] = marker
        cv2.putText(canvas, f"ID {mid}", (ox, oy + cell + 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 2)

    output_path = Path(output_path)
    cv2.imwrite(str(output_path), canvas)
    print(f"마커 시트 저장: {output_path}")
    print(f"  dict={dict_name}, count={count}, size={marker_px}px, cols={cols}")
    print(f"  A4 출력 후 잘라서 책상에 부착 → --detect-aruco 실행")


def _cli_detect_aruco(dict_name: str) -> None:
    """탑카메라 한 프레임 캡처 → ArUco 마커 검출 → /tmp/aruco_markers.json 저장.

    Output JSON:
        {"markers": [{"id": 0, "pixel_center": [cx, cy], "cam_xyz": [x, y, z]}, ...]}
    """
    import cv2
    import json as _json
    import sys

    if not hasattr(cv2.aruco, dict_name):
        print(f"[오류] 알 수 없는 dict: {dict_name}")
        sys.exit(1)

    color, depth_raw, intr, depth_scale = _capture_color_depth()

    aruco_dict = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dict_name))
    params = cv2.aruco.DetectorParameters()
    detector = cv2.aruco.ArucoDetector(aruco_dict, params)

    corners, ids, _rejected = detector.detectMarkers(color)

    if ids is None or len(ids) == 0:
        print("[오류] ArUco 마커가 감지되지 않았습니다.")
        print("  - 마커가 카메라 시야 안에 있는지 확인")
        print(f"  - --dict 옵션이 시트 생성 시와 일치하는지 확인 (현재: {dict_name})")
        print(f"  - 조명/대비 확인 ({_SNAP_IMG} 로 영상 확인 가능)")
        sys.exit(1)

    results = []
    skipped = []
    for marker_corners, marker_id in zip(corners, ids.flatten()):
        corners_2d = marker_corners[0]  # shape (4, 2)
        cx = float(corners_2d[:, 0].mean())
        cy = float(corners_2d[:, 1].mean())

        p3d = _sample_depth_3d(cx, cy, depth_raw, depth_scale, intr)
        if p3d is None:
            skipped.append(int(marker_id))
            continue

        results.append({
            "id": int(marker_id),
            "pixel_center": [round(cx, 2), round(cy, 2)],
            "cam_xyz": [round(p3d[0], 4), round(p3d[1], 4), round(p3d[2], 4)],
        })

    results.sort(key=lambda x: x["id"])
    _ARUCO_OUT.write_text(_json.dumps({"markers": results, "dict": dict_name}, indent=2))

    # 시각화 — 검출된 마커 박스 + ID 그리기
    vis = color.copy()
    cv2.aruco.drawDetectedMarkers(vis, corners, ids)
    cv2.imwrite(str(_ARUCO_VIZ), vis)

    print(f"감지된 ArUco 마커: {len(results)}개")
    print(f"{'ID':>3}  {'pixel':>14}  {'cam_xyz (m)':>30}")
    for r in results:
        cx, cy = r["pixel_center"]
        x, y, z = r["cam_xyz"]
        print(f"  {r['id']:2d}  ({cx:6.1f},{cy:6.1f})  ({x:+.4f}, {y:+.4f}, {z:.4f})")
    if skipped:
        print(f"\n[경고] depth 없어 스킵된 마커 ID: {skipped}")

    print(f"\n저장: {_ARUCO_OUT}")
    print(f"검출 시각화: {_ARUCO_VIZ}")
    print("\n다음 단계:")
    print("  1. 각 마커 위치로 팔 이동 후 --read-joints 로 FK 좌표 메모")
    print("  2. --collect --from-aruco 로 자동 입력")


_ARUCO_DICT_CANDIDATES = [
    "DICT_4X4_50", "DICT_4X4_100", "DICT_4X4_250", "DICT_4X4_1000",
    "DICT_5X5_50", "DICT_5X5_100", "DICT_5X5_250", "DICT_5X5_1000",
    "DICT_6X6_50", "DICT_6X6_100", "DICT_6X6_250", "DICT_6X6_1000",
    "DICT_7X7_50", "DICT_7X7_100", "DICT_7X7_250", "DICT_7X7_1000",
    "DICT_ARUCO_ORIGINAL",
    "DICT_APRILTAG_16h5", "DICT_APRILTAG_25h9",
    "DICT_APRILTAG_36h10", "DICT_APRILTAG_36h11",
]


def _cli_scan_aruco_dicts() -> None:
    """탑캠 한 프레임 캡처 → 모든 흔한 ArUco dict 시도 → 어느 dict 가 마커를 찾는지 보고.

    친구가 인쇄해 준 카드의 dict 규격을 모를 때 사용.
    """
    import cv2

    color, _depth, _intr, _scale = _capture_color_depth()

    # 캡처 영상도 저장 — 사용자가 카메라가 카드를 보고 있는지 확인 가능
    cv2.imwrite(str(_SNAP_IMG), color)
    print(f"캡처 영상 저장: {_SNAP_IMG}")
    print()

    hits = []
    params = cv2.aruco.DetectorParameters()
    for dict_name in _ARUCO_DICT_CANDIDATES:
        if not hasattr(cv2.aruco, dict_name):
            continue
        d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dict_name))
        det = cv2.aruco.ArucoDetector(d, params)
        corners, ids, _rej = det.detectMarkers(color)
        n = 0 if ids is None else len(ids)
        if n > 0:
            ids_list = ids.flatten().tolist()
            hits.append((dict_name, n, ids_list))
            print(f"  ✓ {dict_name:24s} → {n}개 검출  IDs={ids_list}")
        else:
            print(f"    {dict_name:24s} → 0개")

    print()
    if not hits:
        print("[결과] 어떤 dict 로도 마커가 검출되지 않았습니다.")
        print("  - 카메라가 카드를 실제로 보고 있는지 /tmp/top_snapshot.png 확인")
        print("  - 카드 인쇄 품질/조명 확인")
        print("  - 카드 자체 손상 가능성")
        return

    print(f"[결과] {len(hits)}개 dict 에서 검출됨:")
    # 가장 많이 검출된 dict 추천
    best = max(hits, key=lambda x: x[1])
    print(f"  추천 dict: {best[0]}  ({best[1]}개 검출)")
    print(f"  다음 단계:")
    print(f"    uv run python -m robot.calibration --detect-aruco --dict {best[0]}")


def _read_fk_from_arm(side: str) -> Optional[list]:
    """토크 건드리지 않고 raw encoder → 각도 변환 → FK 반환. 실패 시 None."""
    try:
        import json as _json
        from robot.hybrid_arm_controller import _get_robot_port_id
        from lerobot.motors import Motor, MotorNormMode
        from lerobot.motors.feetech import FeetechMotorsBus

        port, _ = _get_robot_port_id(side)
        motor_order = ["shoulder_pan", "shoulder_lift", "elbow_flex",
                       "wrist_flex", "wrist_roll", "gripper"]

        calib_dir = ROOT_DIR / "calibration" / "lerobot" / "shared"
        calib_file = calib_dir / "robots" / "so_follower" / f"{side}.json"
        calib = _json.loads(calib_file.read_text()) if calib_file.exists() else {}

        bus = FeetechMotorsBus(
            port=port,
            motors={
                "shoulder_pan":  Motor(1, "sts3215", MotorNormMode.DEGREES),
                "shoulder_lift": Motor(2, "sts3215", MotorNormMode.DEGREES),
                "elbow_flex":    Motor(3, "sts3215", MotorNormMode.DEGREES),
                "wrist_flex":    Motor(4, "sts3215", MotorNormMode.DEGREES),
                "wrist_roll":    Motor(5, "sts3215", MotorNormMode.DEGREES),
                "gripper":       Motor(6, "sts3215", MotorNormMode.DEGREES),
            },
        )
        bus.connect()
        try:
            raw = bus.sync_read("Present_Position", motor_order, normalize=False)
        finally:
            bus.disconnect(disable_torque=False)  # 읽기만 하고 토크 유지

        # LeRobot DEGREES 정규화: (raw - mid) * 360 / 4095, drive_mode=1이면 부호 반전
        pose: dict[str, float] = {}
        for name in motor_order:
            r = int(raw[name])
            mc = calib.get(name, {})
            rmin = mc.get("range_min", 0)
            rmax = mc.get("range_max", 4095)
            mid = (rmin + rmax) / 2.0
            deg = (r - mid) * (360.0 / 4095.0)
            if mc.get("drive_mode", 0) == 1:
                deg = -deg
            pose[name] = deg

        fk = fk_end_effector(pose, side=side)
        return [round(float(v), 4) for v in fk]
    except Exception as e:
        print(f"  [FK 읽기 실패] {e}")
        return None


def _cli_collect_from_aruco(save_path: Path, auto_fk_side: Optional[str] = None) -> None:
    """/tmp/aruco_markers.json 의 cam_xyz 를 자동 사용, FK 좌표만 사용자가 입력.

    auto_fk_side 가 있으면 Enter 시 해당 팔에서 FK 자동 읽기.
    """
    import json as _json
    import sys

    if not _ARUCO_OUT.exists():
        print(f"[오류] {_ARUCO_OUT} 없음. 먼저 --detect-aruco 실행하세요.")
        sys.exit(1)

    data = _json.loads(_ARUCO_OUT.read_text())
    markers = data.get("markers", [])
    if len(markers) < 4:
        print(f"[오류] 마커 {len(markers)}개. 최소 4개 필요.")
        sys.exit(1)

    print("=" * 60)
    if auto_fk_side:
        print(f"ArUco 자동 FK 모드 ({len(markers)}개 마커, {auto_fk_side}팔)")
        print("각 마커 위치로 팔 이동 후 Enter → FK 자동 읽기")
        print("스킵하려면 's' + Enter")
    else:
        print(f"ArUco 자동 입력 모드 ({len(markers)}개 마커)")
        print("각 마커 위치에 팔을 이동 후 FK x y z 입력. 엔터=스킵.")
    print("=" * 60)
    print()

    cal = CameraRobotCalibration()
    if save_path.exists():
        try:
            existing = CameraRobotCalibration.load(save_path)
            ans = input(f"기존 캘리브레이션 {existing.num_points}개 점 있음. 이어서 추가? [y/N] ").strip().lower()
            if ans == "y":
                for c, r in zip(existing._cam_pts, existing._robot_pts):
                    cal.add_point(c, r)
                print(f"  → {cal.num_points}개 점 로드됨\n")
        except Exception:
            pass

    for m in markers:
        mid = m["id"]
        cam = m["cam_xyz"]
        print(f"--- 마커 ID {mid} (cam=({cam[0]:+.4f}, {cam[1]:+.4f}, {cam[2]:.4f})) ---")

        if auto_fk_side:
            inp = input(f"  [{auto_fk_side}팔] 마커 위로 이동 후 Enter (스킵=s): ").strip().lower()
            if inp == "s":
                print("  → 스킵")
                continue
            fk = _read_fk_from_arm(auto_fk_side)
            if fk is None:
                print("  → 스킵 (FK 읽기 실패)")
                continue
            rx, ry, rz = fk
            print(f"  FK 자동 읽기: x={rx:.4f}  y={ry:.4f}  z={rz:.4f}")
            confirm = input("  기록? [Y/n]: ").strip().lower()
            if confirm == "n":
                print("  → 스킵")
                continue

            # 캘리브레이션과 동시에 접근 포즈 그리드에도 저장
            try:
                from robot.hybrid_arm_controller import _capture_current_pose, ApproachPoseGrid, DEFAULT_MOVE_DURATION_S
                pose = _capture_current_pose(auto_fk_side)
                grid = ApproachPoseGrid.load(auto_fk_side)
                grid.add_point(
                    robot_pos={"x": rx, "y": ry, "z": rz},
                    pose=pose,
                    label=f"marker_{mid}",
                    move_duration_s=DEFAULT_MOVE_DURATION_S,
                )
                grid.save()
                print(f"  → 접근 포즈도 저장 (그리드 총 {grid.num_points}개)")
            except Exception as e:
                print(f"  [포즈 저장 스킵] {e}")
        else:
            fk_in = input(f"  FK 위치 (x y z, 미터): ").strip()
            if not fk_in:
                print("  → 스킵")
                continue
            try:
                rx, ry, rz = map(float, fk_in.split())
            except ValueError:
                print("  [오류] 숫자 3개 필요. 스킵.")
                continue

        cal.add_point(cam, [rx, ry, rz])
        print(f"  → 추가 (총 {cal.num_points}개)")
        print()

    if cal.num_points < 4:
        print(f"[오류] {cal.num_points}개 — 최소 4개 필요")
        sys.exit(1)

    print("캘리브레이션 계산 중...")
    _, _, error = cal.compute()
    print(f"  reprojection error: {error * 1000:.1f}mm", end="  ")
    if error <= 0.010:
        print("✓ 우수")
    elif error <= 0.020:
        print("△ 허용 범위")
    else:
        print("✗ 오차 큼")

    cal.save(save_path)
    print(f"  저장: {save_path}")


def _cli_probe(px: int, py: int) -> None:
    """저장된 depth(/tmp/top_depth.npy)에서 픽셀 (PX, PY) → 3D 좌표 출력.

    depth 없으면 스냅샷을 다시 찍거나 픽셀 좌표를 확인하세요.
    """
    import json as _json
    import sys

    if not _SNAP_DEP.exists() or not _SNAP_INTR.exists():
        print("[오류] depth 파일 없음. 먼저 --snapshot 실행하세요.")
        sys.exit(1)

    try:
        import pyrealsense2 as rs
    except ImportError as e:
        print(f"[오류] {e}")
        sys.exit(1)

    depth = np.load(str(_SNAP_DEP))
    intr_data = _json.loads(_SNAP_INTR.read_text())
    scale = intr_data["scale"]

    # 3×3 패치 평균으로 노이즈 제거
    patch = depth[max(0, py - 1):py + 2, max(0, px - 1):px + 2].astype(float)
    valid = patch[patch > 0]
    if len(valid) == 0:
        print(f"[오류] 픽셀 ({px}, {py}) 에 depth 없음. 스냅샷 재촬영 또는 픽셀 좌표 재확인.")
        sys.exit(1)
    z = float(valid.mean()) * scale

    intr = rs.intrinsics()
    intr.fx, intr.fy = intr_data["fx"], intr_data["fy"]
    intr.ppx, intr.ppy = intr_data["ppx"], intr_data["ppy"]
    intr.model = rs.distortion.none
    intr.coeffs = [0] * 5
    p = rs.rs2_deproject_pixel_to_point(intr, [float(px), float(py)], z)

    print(f"픽셀 ({px}, {py}) → 카메라 3D 좌표 (미터):")
    print(f"  x={p[0]:.4f}  y={p[1]:.4f}  z={p[2]:.4f}")
    print(f"  --collect 입력값: {p[0]:.4f} {p[1]:.4f} {p[2]:.4f}")

    # 캘리브레이션 변환 → 로봇 베이스 프레임
    try:
        cal = CameraRobotCalibration.load(DEFAULT_CALIB_PATH)
        robot_xyz = cal.transform(list(p))
        print()
        print(f"  → 로봇 베이스 프레임 (캘리브레이션 적용):")
        print(f"     x={robot_xyz[0]:.4f}  y={robot_xyz[1]:.4f}  z={robot_xyz[2]:.4f}")

        # 가장 가까운 접근 포즈 찾기
        try:
            from robot.hybrid_arm_controller import ApproachPoseGrid
            pos_dict = {"x": robot_xyz[0], "y": robot_xyz[1], "z": robot_xyz[2]}
            for side in ("left", "right"):
                grid = ApproachPoseGrid.load(side)
                if grid.num_points == 0:
                    continue
                nearest = grid.find_nearest(pos_dict)
                if nearest is None:
                    continue
                rp = nearest["robot_pos"]
                dist = float(np.linalg.norm(
                    np.array([rp["x"], rp["y"], rp.get("z", 0)]) - np.array(robot_xyz)
                ))
                print(f"     [{side}팔 nearest] {nearest['label']}  "
                      f"grid_pos=({rp['x']:.3f},{rp['y']:.3f})  거리={dist*1000:.0f}mm")
        except Exception as e:
            print(f"     (nearest 탐색 실패: {e})")
    except Exception as e:
        print(f"  (캘리브레이션 변환 불가: {e})")


def _cli_probe_roi(px_roi: int, py_roi: int, side: str, calib_path: Path) -> None:
    """ROI 픽셀 → 원본 픽셀 역변환 → 3D → 로봇 좌표 출력.

    ROI 정의 (apply_roi_patch.py 기준):
        left:  x=320, y=80, w=240, h=360  (원본 640×480 기준)
        right: x=80,  y=80, w=240, h=360
    ROI 이미지는 640×480으로 리사이즈됨.
    """
    # ROI 정의
    ROI = {
        "left":  {"x": 320, "y": 80, "w": 240, "h": 360},
        "right": {"x": 80,  "y": 80, "w": 240, "h": 360},
    }
    if side not in ROI:
        print(f"[오류] side는 'left' 또는 'right' 이어야 함. 입력: {side}")
        return

    r = ROI[side]
    # ROI 리사이즈 해상도 (640×480 고정)
    roi_w_out, roi_h_out = 640, 480

    # 역변환: ROI 픽셀 → 원본 픽셀
    px_orig = r["x"] + px_roi * (r["w"] / roi_w_out)
    py_orig = r["y"] + py_roi * (r["h"] / roi_h_out)

    print(f"ROI 픽셀 ({px_roi}, {py_roi}) → 원본 픽셀 ({px_orig:.1f}, {py_orig:.1f})")

    # 원본 픽셀로 3D 좌표 구하기
    _cli_probe(int(round(px_orig)), int(round(py_orig)))

    # 로봇 좌표 변환
    import json as _json
    import sys
    if not _SNAP_INTR.exists():
        return
    intr_data = _json.loads(_SNAP_INTR.read_text())
    depth = np.load(str(_SNAP_DEP))
    scale = intr_data["scale"]
    try:
        import pyrealsense2 as rs
    except ImportError:
        return
    px_i, py_i = int(round(px_orig)), int(round(py_orig))
    patch = depth[max(0, py_i-1):py_i+2, max(0, px_i-1):px_i+2].astype(float)
    valid = patch[patch > 0]
    if len(valid) == 0:
        return
    z = float(valid.mean()) * scale
    intr = rs.intrinsics()
    intr.width  = intr_data["width"];  intr.height = intr_data["height"]
    intr.fx     = intr_data["fx"];     intr.fy     = intr_data["fy"]
    intr.ppx    = intr_data["ppx"];    intr.ppy    = intr_data["ppy"]
    intr.model  = rs.distortion.none;  intr.coeffs = [0] * 5
    cam_xyz = rs.rs2_deproject_pixel_to_point(intr, [float(px_i), float(py_i)], z)

    if calib_path.exists():
        cal = CameraRobotCalibration.load(calib_path)
        robot_xyz = cal.transform(cam_xyz)
        print(f"→ 로봇 좌표: x={robot_xyz[0]:.4f}  y={robot_xyz[1]:.4f}  z={robot_xyz[2]:.4f}")


if __name__ == "__main__":
    import argparse
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="카메라↔로봇 캘리브레이션")
    parser.add_argument("--collect", action="store_true", help="인터랙티브 점 수집 + 계산")
    parser.add_argument("--verify",  action="store_true", help="기존 캘리브레이션 오차 확인")
    parser.add_argument("--test", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="단일 좌표 변환 테스트 (카메라 프레임, 미터)")
    parser.add_argument("--snapshot", action="store_true",
                        help="D456 스냅샷 저장 → /tmp/top_snapshot.png (픽셀 좌표 확인용)")
    parser.add_argument("--probe", nargs=2, type=int, metavar=("PX", "PY"),
                        help="저장된 depth에서 픽셀 (PX PY) → 3D 좌표 출력")
    parser.add_argument("--probe-roi", nargs=3, metavar=("PX", "PY", "SIDE"),
                        help="ROI 픽셀 → 원본 픽셀 역변환 → 3D → 로봇 좌표 (SIDE: left/right)")
    parser.add_argument("--gen-markers", type=int, metavar="N",
                        help="ArUco 마커 N개 시트 생성 → /tmp/aruco_markers_sheet.png")
    parser.add_argument("--scan-dicts", action="store_true",
                        help="탑캠 캡처 후 흔한 ArUco dict 모두 시도 → 어느 dict 가 맞는지 보고")
    parser.add_argument("--detect-aruco", action="store_true",
                        help="탑캠 캡처 + ArUco 자동 검출 → /tmp/aruco_markers.json")
    parser.add_argument("--from-aruco", action="store_true",
                        help="--collect 와 함께 사용: aruco_markers.json 자동 입력")
    parser.add_argument("--auto-fk", action="store_true",
                        help="--collect --from-aruco 와 함께 사용: Enter 시 팔 FK 자동 읽기")
    parser.add_argument("--side", default=None, choices=["left", "right"],
                        help="--auto-fk 사용 시 팔 선택 (left/right)")
    parser.add_argument("--dict", default=_ARUCO_DEFAULT_DICT,
                        help=f"ArUco dict (기본 {_ARUCO_DEFAULT_DICT})")
    parser.add_argument("--marker-px", type=int, default=300,
                        help="--gen-markers 마커 크기 픽셀 (기본 300)")
    parser.add_argument("--start-id", type=int, default=0,
                        help="--gen-markers 시작 ID (기본 0, 두 번째 시트는 17 등)")
    parser.add_argument("--cols", type=int, default=1,
                        help="--gen-markers 열 수 (기본 1, A4 단일-column layout)")
    parser.add_argument("--output", type=str, default="aruco_markers.png",
                        help="--gen-markers 출력 PNG 경로 (기본 aruco_markers.png)")
    parser.add_argument("--serial", default=None, help="D456 시리얼 (--snapshot 전용, 현재 무시)")
    parser.add_argument("--path", default=None,
                        help="캘리브레이션 파일 경로 (미지정 시 --side로 자동: camera_robot_{side}.json)")
    args = parser.parse_args()

    # 캘리브 경로 결정: --path 명시 우선, 아니면 --side 기반
    if args.path:
        cli_calib_path = Path(args.path)
    else:
        cli_calib_path = calib_path(args.side)
    print(f"[calib] path={cli_calib_path}  side={args.side or '(공용)'}")

    if args.collect and args.from_aruco:
        auto_side = args.side if args.auto_fk else None
        if args.auto_fk and not args.side:
            parser.error("--auto-fk 사용 시 --side left 또는 --side right 필요")
        _cli_collect_from_aruco(cli_calib_path, auto_fk_side=auto_side)
    elif args.collect:
        _cli_collect(cli_calib_path)
    elif args.verify:
        _cli_verify(cli_calib_path)
    elif args.test:
        _cli_test(cli_calib_path, args.test)
    elif args.snapshot:
        _cli_snapshot(args.serial)
    elif args.probe:
        _cli_probe(args.probe[0], args.probe[1])
    elif args.probe_roi:
        _cli_probe_roi(int(args.probe_roi[0]), int(args.probe_roi[1]), args.probe_roi[2], cli_calib_path)
    elif args.gen_markers:
        _cli_gen_markers(args.gen_markers, args.dict, args.marker_px,
                         args.start_id, args.cols, args.output)
    elif args.scan_dicts:
        _cli_scan_aruco_dicts()
    elif args.detect_aruco:
        _cli_detect_aruco(args.dict)
    else:
        parser.print_help()
