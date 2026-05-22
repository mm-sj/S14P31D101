"""Phase 1 팔 접근 제어기 — 탑카메라 좌표 기반 접근 자세 이동.

흐름:
    1. top_yolo_runner → DetectedObject.position_3d (카메라 프레임)
    2. CameraRobotCalibration.transform() → 로봇 베이스 프레임 좌표
    3. ApproachPoseGrid.find_nearest() → 가장 가까운 사전 기록 접근 자세
    4. ArmController.approach() → goto_follower_pose.py 호출로 팔 이동
    5. 이동 완료 → Phase 2 (ACT) 트리거 준비

그리드 기록 CLI:
    # 팔을 텔레오프로 접근 자세에 위치시킨 뒤 실행
    uv run python -m robot.hybrid_arm_controller --record --side right --label center
    uv run python -m robot.hybrid_arm_controller --list --side right
    uv run python -m robot.hybrid_arm_controller --test --side right  # 전체 그리드 순회 테스트
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Optional

import numpy as np

from robot.hybrid_calibration import CameraRobotCalibration

logger = logging.getLogger("robot.arm_controller")

ROOT_DIR = Path(__file__).resolve().parents[1]
GOTO_POSE_SCRIPT = ROOT_DIR / "scripts" / "lerobot" / "calibration" / "internal" / "goto_follower_pose.py"
ROBOT_ENV_PATH = ROOT_DIR / "config" / "lerobot" / "robot.env"
GRID_DIR = ROOT_DIR / "config" / "lerobot"

MOTOR_NAMES = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]

# 접근 자세까지 이동 기본 시간 (초)
DEFAULT_MOVE_DURATION_S = 4.0
# 이동 타임아웃
MOVE_TIMEOUT_S = 30.0


# ------------------------------------------------------------------
# robot.env 파서
# ------------------------------------------------------------------

def _load_robot_env(path: Path = ROBOT_ENV_PATH) -> dict[str, str]:
    """robot.env에서 ARM_{SIDE}_ROBOT_PORT/ID 읽기."""
    if not path.exists():
        return {}
    env: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _get_robot_port_id(side: str) -> tuple[str, str]:
    """side (left/right) → (ROBOT_PORT, ROBOT_ID)."""
    # 환경변수 우선, 없으면 robot.env에서 읽기
    s = side.upper()
    port = (os.environ.get(f"ARM_{s}_ROBOT_PORT")
            or os.environ.get("ROBOT_PORT"))
    robot_id = (os.environ.get(f"ARM_{s}_ROBOT_ID")
                or os.environ.get("ROBOT_ID"))

    if not port or not robot_id:
        env = _load_robot_env()
        port = port or env.get(f"ARM_{s}_ROBOT_PORT", "")
        robot_id = robot_id or env.get(f"ARM_{s}_ROBOT_ID", side)

    if not port:
        raise RuntimeError(
            f"ROBOT_PORT를 찾을 수 없습니다 (side={side}). "
            f"ARM_{s}_ROBOT_PORT를 robot.env 또는 환경변수로 설정하세요."
        )
    return port, robot_id


# ------------------------------------------------------------------
# ApproachPoseGrid
# ------------------------------------------------------------------

class ApproachPoseGrid:
    """책상 위 접근 자세 룩업 테이블.

    형식 (config/lerobot/approach_grid_{side}.json):
    {
      "side": "right",
      "points": [
        {
          "label": "center",
          "robot_pos": {"x": 0.20, "y": -0.10, "z": 0.00},
          "pose": {"shoulder_pan": 45.0, ...},
          "move_duration_s": 4.0
        },
        ...
      ]
    }
    """

    def __init__(self, side: str) -> None:
        self.side = side
        self._points: list[dict] = []
        self._path = GRID_DIR / f"approach_grid_{side}.json"

    @property
    def num_points(self) -> int:
        return len(self._points)

    def add_point(
        self,
        robot_pos: dict[str, float],
        pose: dict[str, float],
        label: str = "",
        move_duration_s: float = DEFAULT_MOVE_DURATION_S,
    ) -> None:
        self._points.append({
            "label": label,
            "robot_pos": {k: round(float(v), 4) for k, v in robot_pos.items()},
            "pose": {k: round(float(v), 3) for k, v in pose.items()},
            "move_duration_s": move_duration_s,
        })

    def find_nearest(self, robot_pos: dict[str, float]) -> dict | None:
        """XY 평면 유클리드 거리 기준 가장 가까운 접근 자세 반환."""
        if not self._points:
            return None
        tx, ty = robot_pos["x"], robot_pos["y"]
        best = min(
            self._points,
            key=lambda p: (p["robot_pos"]["x"] - tx) ** 2 + (p["robot_pos"]["y"] - ty) ** 2,
        )
        dist = ((best["robot_pos"]["x"] - tx) ** 2 + (best["robot_pos"]["y"] - ty) ** 2) ** 0.5
        logger.info(
            "가장 가까운 접근 자세: '%s' (거리 %.3fm)",
            best.get("label", "?"), dist,
        )
        return best

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {"side": self.side, "points": self._points}
        self._path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        logger.info("접근 자세 그리드 저장: %s (%d개)", self._path, self.num_points)

    @classmethod
    def load(cls, side: str) -> "ApproachPoseGrid":
        grid = cls(side)
        if not grid._path.exists():
            logger.warning(
                "접근 자세 그리드 없음: %s\n"
                "먼저 `python -m robot.arm_controller --record --side %s` 실행",
                grid._path, side,
            )
            return grid
        data = json.loads(grid._path.read_text())
        grid._points = data.get("points", [])
        logger.info("접근 자세 그리드 로드: %s (%d개)", grid._path, grid.num_points)
        return grid

    def print_table(self) -> None:
        print(f"접근 자세 그리드 ({self.side}): {self.num_points}개")
        for i, p in enumerate(self._points):
            pos = p["robot_pos"]
            print(
                f"  {i+1:2d}. [{p.get('label', ''):12s}] "
                f"robot=({pos['x']:+.3f}, {pos['y']:+.3f}, {pos['z']:+.3f})  "
                f"dur={p['move_duration_s']:.1f}s"
            )


# ------------------------------------------------------------------
# ArmController
# ------------------------------------------------------------------

class ArmController:
    """Phase 1: 탑카메라 감지 좌표 → 접근 자세 이동.

    사용 예:
        ctrl = ArmController.create("right")
        result = await ctrl.approach(detected_obj.position_3d)
    """

    def __init__(
        self,
        side: str,
        calibration: CameraRobotCalibration,
        grid: ApproachPoseGrid,
    ) -> None:
        self.side = side
        self._calib = calibration
        self._grid = grid

    @classmethod
    def create(
        cls,
        side: str,
        calib_path: Optional[Path] = None,
    ) -> "ArmController":
        """캘리브레이션 + 그리드 로드해서 생성."""
        calib = CameraRobotCalibration.load(calib_path or ROOT_DIR / "calibration" / "camera_robot.json")
        grid = ApproachPoseGrid.load(side)
        return cls(side, calib, grid)

    async def approach(
        self,
        position_3d: dict[str, float],
        timeout_s: float = MOVE_TIMEOUT_S,
    ) -> dict:
        """탑카메라 position_3d → 접근 자세 이동.

        Args:
            position_3d: DetectedObject.position_3d {"x", "y", "z"} (카메라 프레임, 미터)
            timeout_s: 이동 타임아웃 (초)

        Returns:
            {"success": bool, "label": str, "dist_m": float, "message": str}
        """
        if self._grid.num_points == 0:
            msg = f"접근 자세 그리드 비어있음 (side={self.side})"
            logger.error(msg)
            return {"success": False, "label": "", "dist_m": 0.0, "message": msg}

        # 카메라 → 로봇 프레임 변환
        try:
            robot_pos = self._calib.transform_dict(position_3d)
        except RuntimeError as e:
            return {"success": False, "label": "", "dist_m": 0.0, "message": str(e)}

        logger.info(
            "[Phase1] cam=(%.3f, %.3f, %.3f) → robot=(%.3f, %.3f, %.3f)",
            position_3d["x"], position_3d["y"], position_3d["z"],
            robot_pos["x"], robot_pos["y"], robot_pos["z"],
        )

        # 가장 가까운 접근 자세
        point = self._grid.find_nearest(robot_pos)
        if point is None:
            msg = "가장 가까운 접근 자세를 찾지 못함"
            return {"success": False, "label": "", "dist_m": 0.0, "message": msg}

        dist = float(((robot_pos["x"] - point["robot_pos"]["x"]) ** 2
                      + (robot_pos["y"] - point["robot_pos"]["y"]) ** 2) ** 0.5)

        # 이동 실행
        result = await self._move_to_pose(
            pose=point["pose"],
            move_duration_s=point.get("move_duration_s", DEFAULT_MOVE_DURATION_S),
            timeout_s=timeout_s,
        )
        result["label"] = point.get("label", "")
        result["dist_m"] = round(dist, 4)
        return result

    async def _move_to_pose(
        self,
        pose: dict[str, float],
        move_duration_s: float,
        timeout_s: float,
    ) -> dict:
        """pose dict → 임시 JSON 파일 생성 → goto_follower_pose.py 호출."""
        port, robot_id = _get_robot_port_id(self.side)

        pose_data = {"pose": pose, "move_duration_s": move_duration_s}

        python_bin = str(ROOT_DIR / ".venv" / "bin" / "python")
        if not Path(python_bin).exists():
            python_bin = "python3"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, dir="/tmp"
        ) as f:
            json.dump(pose_data, f)
            tmp_path = f.name

        env = {
            **os.environ,
            "ROBOT_PORT": port,
            "ROBOT_ID": robot_id,
            "HF_LEROBOT_CALIBRATION": str(ROOT_DIR / "calibration" / "lerobot" / "shared"),
        }

        try:
            logger.info("[Phase1] 이동 시작 (side=%s, dur=%.1fs)", self.side, move_duration_s)
            proc = await asyncio.create_subprocess_exec(
                python_bin, str(GOTO_POSE_SCRIPT),
                "--pose", tmp_path,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
            output = stdout.decode(errors="replace")

            if proc.returncode == 0:
                logger.info("[Phase1] 이동 완료")
                return {"success": True, "message": "approach complete"}
            else:
                logger.error("[Phase1] 이동 실패 (rc=%d): %s", proc.returncode, output[-500:])
                return {"success": False, "message": f"exit code {proc.returncode}: {output[-200:]}"}

        except asyncio.TimeoutError:
            logger.error("[Phase1] 이동 타임아웃 (%ds)", timeout_s)
            proc.kill()
            await proc.wait()
            return {"success": False, "message": f"timeout after {timeout_s}s"}
        except Exception as e:
            logger.error("[Phase1] 이동 오류: %s", e)
            return {"success": False, "message": str(e)}
        finally:
            Path(tmp_path).unlink(missing_ok=True)


# ------------------------------------------------------------------
# 그리드 기록 헬퍼 (CLI 전용)
# ------------------------------------------------------------------

def _capture_current_pose(side: str) -> dict[str, float]:
    """팔로워 팔의 현재 관절 위치 읽기 (teleop 후 기록용)."""
    port, robot_id = _get_robot_port_id(side)
    import sys
    sys.path.insert(0, str(ROOT_DIR))

    calib_dir = ROOT_DIR / "calibration" / "lerobot" / "shared"
    os.environ.setdefault("HF_LEROBOT_CALIBRATION", str(calib_dir))

    from lerobot.robots.so_follower import SOFollower
    from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig

    follower = SOFollower(SOFollowerRobotConfig(port=port, id=robot_id))
    try:
        follower.connect(calibrate=False)
        obs = follower.get_observation()
        # obs 키는 "shoulder_pan.pos" 형태 → suffix 제거
        pose = {k.removesuffix(".pos"): round(float(v), 3)
                for k, v in obs.items() if k.endswith(".pos")}
        return pose
    finally:
        try:
            follower.disconnect()
        except Exception:
            pass


# ------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------

def _cli_record(side: str, label: str, robot_pos: Optional[list[float]]) -> None:
    """현재 팔 자세를 그리드에 기록."""
    print(f"[record] 현재 {side} 팔 자세 읽는 중...")
    pose = _capture_current_pose(side)
    print(f"  관절 자세: {pose}")

    if robot_pos:
        rpos = {"x": robot_pos[0], "y": robot_pos[1], "z": robot_pos[2]}
    else:
        pos_in = input("  이 자세에 대응하는 로봇 프레임 위치 (x y z, 미터): ").strip()
        rx, ry, rz = map(float, pos_in.split())
        rpos = {"x": rx, "y": ry, "z": rz}

    dur_in = input(f"  이동 시간 (초, 기본 {DEFAULT_MOVE_DURATION_S}): ").strip()
    dur = float(dur_in) if dur_in else DEFAULT_MOVE_DURATION_S

    grid = ApproachPoseGrid.load(side)
    grid.add_point(robot_pos=rpos, pose=pose, label=label, move_duration_s=dur)
    grid.save()
    print(f"  → 저장 완료 (총 {grid.num_points}개)\n")
    grid.print_table()


def _cli_test(side: str) -> None:
    """그리드 각 자세로 순서대로 이동 (확인용)."""
    import sys
    grid = ApproachPoseGrid.load(side)
    if grid.num_points == 0:
        print(f"[오류] 그리드 비어있음 (side={side})")
        sys.exit(1)

    grid.print_table()
    ans = input("\n모든 자세를 순서대로 이동합니다. 계속? [y/N] ").strip().lower()
    if ans != "y":
        print("취소.")
        return

    async def _run():
        # 테스트용으로 캘리브레이션 없이 직접 pose만 이동
        port, robot_id = _get_robot_port_id(side)
        python_bin = str(ROOT_DIR / ".venv" / "bin" / "python")
        if not Path(python_bin).exists():
            python_bin = "python3"

        for i, point in enumerate(grid._points):
            print(f"\n[{i+1}/{grid.num_points}] '{point.get('label', '')}' 이동 중...")
            pose_data = {"pose": point["pose"], "move_duration_s": point["move_duration_s"]}
            with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, dir="/tmp") as f:
                json.dump(pose_data, f)
                tmp = f.name
            env = {
                **os.environ,
                "ROBOT_PORT": port,
                "ROBOT_ID": robot_id,
                "HF_LEROBOT_CALIBRATION": str(ROOT_DIR / "calibration" / "lerobot" / "shared"),
            }
            proc = await asyncio.create_subprocess_exec(
                python_bin, str(GOTO_POSE_SCRIPT), "--pose", tmp, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=MOVE_TIMEOUT_S)
            Path(tmp).unlink(missing_ok=True)
            if proc.returncode == 0:
                print(f"  → 완료")
            else:
                print(f"  → 실패 (rc={proc.returncode}): {stdout.decode()[-200:]}")

            if i < grid.num_points - 1:
                input("  다음 자세로 이동하려면 엔터...")

    asyncio.run(_run())


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Phase 1 팔 접근 자세 그리드 관리")
    parser.add_argument("--side", choices=["left", "right"], required=True)
    parser.add_argument("--record", action="store_true", help="현재 자세를 그리드에 기록")
    parser.add_argument("--list", action="store_true", help="그리드 목록 출력")
    parser.add_argument("--test", action="store_true", help="그리드 자세 순회 이동 테스트")
    parser.add_argument("--label", default="", help="자세 레이블 (예: center, left, near)")
    parser.add_argument("--pos", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="로봇 프레임 위치 (미터)")
    args = parser.parse_args()

    if args.record:
        _cli_record(args.side, args.label, args.pos)
    elif args.list:
        ApproachPoseGrid.load(args.side).print_table()
    elif args.test:
        _cli_test(args.side)
    else:
        parser.print_help()
