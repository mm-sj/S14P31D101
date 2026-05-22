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
DEFAULT_CALIB_PATH = ROOT_DIR / "calibration" / "camera_robot.json"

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
    def load(cls, path: str | Path = DEFAULT_CALIB_PATH) -> "CameraRobotCalibration":
        path = Path(path)
        if not path.exists():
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

def fk_end_effector(joint_deg: dict[str, float]) -> np.ndarray:
    """SO-ARM101 근사 FK: joint 각도(도) → 엔드이펙터 위치 (로봇 베이스 프레임, 미터).

    주의: DH 파라미터는 근사값. 정밀 캘리브레이션에서는 물리 측정값으로 교체할 것.
    지금은 책상 XY 평면에서의 대략적인 위치 추정에 사용.
    """
    import math

    # SO-ARM101 링크 길이 (미터, 근사)
    L1 = 0.104  # shoulder lift 축 ~ elbow 축
    L2 = 0.104  # elbow 축 ~ wrist 축
    L3 = 0.060  # wrist ~ 그리퍼 끝

    pan  = math.radians(joint_deg.get("shoulder_pan", 0.0))
    lift = math.radians(joint_deg.get("shoulder_lift", 0.0))
    elb  = math.radians(joint_deg.get("elbow_flex", 0.0))

    # 2D 평면 내 위치 (shoulder pan 축 기준)
    reach = (L1 * math.cos(lift)
             + L2 * math.cos(lift + elb)
             + L3 * math.cos(lift + elb))
    height = (L1 * math.sin(lift)
              + L2 * math.sin(lift + elb)
              + L3 * math.sin(lift + elb))

    x = reach * math.cos(pan)
    y = reach * math.sin(pan)
    z = height  # 베이스 기준 높이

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


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="카메라↔로봇 캘리브레이션")
    parser.add_argument("--collect", action="store_true", help="인터랙티브 점 수집 + 계산")
    parser.add_argument("--verify", action="store_true", help="기존 캘리브레이션 오차 확인")
    parser.add_argument("--test", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="단일 좌표 변환 테스트 (카메라 프레임, 미터)")
    parser.add_argument("--path", default=str(DEFAULT_CALIB_PATH),
                        help=f"캘리브레이션 파일 경로 (기본: {DEFAULT_CALIB_PATH})")
    args = parser.parse_args()

    calib_path = Path(args.path)

    if args.collect:
        _cli_collect(calib_path)
    elif args.verify:
        _cli_verify(calib_path)
    elif args.test:
        _cli_test(calib_path, args.test)
    else:
        parser.print_help()
