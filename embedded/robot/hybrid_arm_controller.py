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
    uv run python -m robot.hybrid_arm_controller --test --side right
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
DEFAULT_MOVE_DURATION_S = 2.5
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
        entry: dict = {
            "label": label,
            "robot_pos": {k: round(float(v), 4) for k, v in robot_pos.items()
                          if k != "_cam_xy"},
            "pose": {k: round(float(v), 3) for k, v in pose.items()},
            "move_duration_s": move_duration_s,
        }
        if "_cam_xy" in robot_pos:
            entry["cam_xy"] = robot_pos["_cam_xy"]
        self._points.append(entry)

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

    def interpolate_pose(self, robot_pos: dict[str, float], k: int = 4,
                         cam_xy: tuple[float, float] | None = None,
                         calib_R_t: tuple | None = None) -> dict | None:
        """가까운 k개 포인트를 거리 역수로 가중평균한 보간 자세 반환.

        cam_xy + calib_R_t 제공 시 cam 공간에서 탐색 (depth 왜곡 회피).
        """
        if not self._points:
            return None

        # cam_xy 공간 탐색: 저장된 cam_xy 우선, 없으면 R^T @ (robot - t) 역변환
        if cam_xy is not None:
            import numpy as _np
            qx, qy = cam_xy
            scored = []
            for p in self._points:
                if "cam_xy" in p:
                    # 저장된 cam_xy 직접 사용 (캘리브 독립적)
                    cx, cy = p["cam_xy"]
                elif calib_R_t is not None:
                    R, t_vec = calib_R_t
                    rv = _np.array([p["robot_pos"]["x"], p["robot_pos"]["y"], p["robot_pos"]["z"]])
                    cam = _np.asarray(R).T @ (rv - _np.asarray(t_vec))
                    cx, cy = float(cam[0]), float(cam[1])
                else:
                    continue
                dx = cx - qx
                dy = cy - qy
                d = (dx*dx + dy*dy) ** 0.5
                scored.append((d, p))
        else:
            tx, ty = robot_pos["x"], robot_pos["y"]
            scored = []
            for p in self._points:
                dx = p["robot_pos"]["x"] - tx
                dy = p["robot_pos"]["y"] - ty
                d = (dx*dx + dy*dy) ** 0.5
                scored.append((d, p))
        scored.sort(key=lambda x: x[0])

        # 정확히 일치하면 그대로 반환
        if scored[0][0] < 1e-6:
            return scored[0][1]

        # k개 IDW 가중평균
        top_k = scored[:min(k, len(scored))]
        weights = [1.0 / d for d, _ in top_k]
        total_w = sum(weights)

        interp_pose = {name: 0.0 for name in MOTOR_NAMES}
        for w, (_, p) in zip(weights, top_k):
            for name in MOTOR_NAMES:
                interp_pose[name] += (w / total_w) * p["pose"].get(name, 0.0)

        # 보간된 robot_pos (참고용)
        interp_rpos = {
            "x": sum(w/total_w * p["robot_pos"]["x"] for w,(_, p) in zip(weights, top_k)),
            "y": sum(w/total_w * p["robot_pos"]["y"] for w,(_, p) in zip(weights, top_k)),
            "z": sum(w/total_w * p["robot_pos"].get("z", 0.0) for w,(_, p) in zip(weights, top_k)),
        }
        dur = sum(w/total_w * p.get("move_duration_s", DEFAULT_MOVE_DURATION_S)
                  for w,(_, p) in zip(weights, top_k))

        labels = [p.get("label","?") for _, (_, p) in zip(weights, top_k)]
        logger.info("보간 자세: %s 가중평균 (k=%d)", labels, len(top_k))

        return {
            "label": f"interp({','.join(labels)})",
            "robot_pos": interp_rpos,
            "pose": {k: round(v, 3) for k, v in interp_pose.items()},
            "move_duration_s": round(dur, 1),
        }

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

        # cam_xy 공간 IDW 보간 (depth 왜곡 회피)
        import numpy as _np
        calib_R_t = (_np.asarray(self._calib._R), _np.asarray(self._calib._t))
        cam_xy = (position_3d["x"], position_3d["y"])
        point = self._grid.interpolate_pose(
            robot_pos, k=4, cam_xy=cam_xy, calib_R_t=calib_R_t,
        )
        if point is None:
            msg = "접근 자세 보간 실패"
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
    """팔로워 팔의 현재 관절 위치 읽기. 토크 상태 변경 없이 raw encoder 직접 읽기."""
    import json as _json
    port, _ = _get_robot_port_id(side)

    from lerobot.motors import Motor, MotorNormMode
    from lerobot.motors.feetech import FeetechMotorsBus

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
        pose[name] = round(deg, 3)
    return pose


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



# ------------------------------------------------------------------
# 홈 포즈 로더
# ------------------------------------------------------------------

HOME_POSE_MOVE_DURATION_S = 2.0  # 홈 포즈로 이동할 때 사용하는 기본 시간 (초)
# 홈 경유 스킵 조건 (두 조건 모두 만족해야 스킵)
# shoulder_lift: 음수=위, 양수=아래 → 이 값 미만이면 팔이 충분히 올라있음
HOME_SKIP_LIFT_THRESHOLD_DEG = 15.0
# elbow_flex: 이 값 미만이면 팔이 과도하게 펴지지 않음
HOME_SKIP_ELBOW_THRESHOLD_DEG = 40.0


def _load_home_pose(side: str) -> Optional[dict[str, float]]:
    """config/lerobot/home_pose_{side}.json 에서 홈 포즈 읽기.

    파일이 없으면 None 반환 (via_home 스킵 신호).
    """
    p = GRID_DIR / f"home_pose_{side}.json"
    if not p.exists():
        logger.debug("홈 포즈 파일 없음, via_home 스킵: %s", p)
        return None
    try:
        return {k: float(v) for k, v in json.loads(p.read_text()).items()}
    except Exception as e:
        logger.warning("홈 포즈 파일 읽기 실패 (%s): %s", p, e)
        return None


# 관절 1개가 이 각도 이상 움직이면 경고
_SAFE_DELTA_DEG = 60.0


def _safety_check(current: dict[str, float], target: dict[str, float],
                  auto_skip_dangerous: bool = False,
                  force_continue: bool = False) -> bool:
    """이동 전 관절 delta 안전 체크.

    auto_skip_dangerous=True: 위험 시 자동 False (안전 우선)
    force_continue=True:      위험 시 자동 True  (강제 진행, 사용자 책임)
    둘 다 False(기본):         input() 으로 사용자에게 물음
    둘 다 True:                auto_skip_dangerous 우선 (안전 측)
    """
    print("\n[안전 체크] 현재 → 목표 관절 delta:")
    danger = False
    for name in MOTOR_NAMES:
        cur = current.get(name, 0.0)
        tgt = target.get(name, 0.0)
        delta = abs(tgt - cur)
        flag = " ⚠️ 큰 이동!" if delta > _SAFE_DELTA_DEG else ""
        print(f"  {name:20s}: {cur:+7.1f}° → {tgt:+7.1f}°  (Δ{delta:.1f}°){flag}")
        if delta > _SAFE_DELTA_DEG:
            danger = True

    if danger:
        print(f"\n  ⚠️  {_SAFE_DELTA_DEG}° 초과 관절이 있습니다.")
        if auto_skip_dangerous:
            print("  → 자동 스킵 (안전 우선)")
            return False
        if force_continue:
            print("  → 강제 진행 (안전 체크 무시)")
            return True
        ans = input("  그래도 계속? [y/N] ").strip().lower()
        return ans == "y"
    return True


def _execute_goto(side: str, point: dict, duration_override: Optional[float] = None,
                  lift_offset_deg: float = 0.0, via_home: bool = True,
                  auto_skip_dangerous: bool = False,
                  force_continue: bool = False) -> None:
    """단일 포인트로 팔 이동 (안전 체크 포함).

    lift_offset_deg: shoulder_lift에 더할 각도 (+= 올라감). 바닥 긁힘 방지용.
    via_home: True이면 목표 자세로 이동하기 전에 홈 포즈를 경유한다 (기본 ON).
              config/lerobot/home_pose_{side}.json 가 없으면 자동 스킵.
    arm_daemon이 실행 중이면 소켓 경로 사용 (~0.1s), 없으면 subprocess fallback (~10s).
    """
    from robot import arm_daemon as _daemon_mod

    label = point.get("label", "?")
    target_pose = dict(point["pose"])
    if lift_offset_deg != 0.0:
        # shoulder_lift 음수 방향이 위 → offset을 빼야 올라감
        target_pose["shoulder_lift"] = round(target_pose["shoulder_lift"] - lift_offset_deg, 3)
        print(f"  [lift 보정] shoulder_lift -{lift_offset_deg}° 적용 → {target_pose['shoulder_lift']:.1f}° (위로 {lift_offset_deg}°)")
    dur = duration_override or point.get("move_duration_s", DEFAULT_MOVE_DURATION_S)

    print(f"\n목표 자세: '{label}'  (이동 시간 {dur}s)")

    # ── 현재 관절 읽기 (데몬 우선 — 포트 충돌 방지) ──────────────────
    _daemon_up = _daemon_mod.is_running(side)
    print("현재 관절 읽는 중...")
    try:
        if _daemon_up:
            resp = _daemon_mod.send_cmd(side, {"op": "read"}, timeout=5.0)
            if resp.get("status") != "ok":
                raise RuntimeError(f"daemon read 실패: {resp}")
            current_pose = {k: float(v) for k, v in resp["pose"].items()}
        else:
            current_pose = _capture_current_pose(side)
    except Exception as e:
        raise RuntimeError(f"현재 관절 읽기 실패 (side={side}): {e}") from e

    if not _safety_check(current_pose, target_pose,
                         auto_skip_dangerous=auto_skip_dangerous,
                         force_continue=force_continue):
        print("취소.")
        return

    # ── 데몬 경로 (빠른 경로) ─────────────────────────────────────────
    if _daemon_up:
        print(f"  [데몬] /tmp/arm_daemon_{side}.sock 사용")
        if via_home:
            home_pose = _load_home_pose(side)
            if home_pose is not None:
                current_lift = current_pose.get("shoulder_lift", 0.0)
                current_elbow = current_pose.get("elbow_flex", 0.0)
                skip = (current_lift < HOME_SKIP_LIFT_THRESHOLD_DEG
                        and abs(current_elbow) < HOME_SKIP_ELBOW_THRESHOLD_DEG)
                if skip:
                    print(
                        f"[via_home] 스킵 — shoulder_lift={current_lift:.1f}°"
                        f" elbow_flex={current_elbow:.1f}° (모두 임계값 미만)"
                    )
                else:
                    print(
                        f"[via_home] 홈 경유 ({HOME_POSE_MOVE_DURATION_S}s)..."
                    )
                    r = _daemon_mod.send_cmd(
                        side,
                        {"op": "goto", "pose": home_pose, "duration_s": HOME_POSE_MOVE_DURATION_S},
                        timeout=HOME_POSE_MOVE_DURATION_S + 10.0,
                    )
                    if r.get("status") != "ok":
                        print(f"  → 홈 이동 실패: {r}")
                        return
            else:
                print(f"[via_home] home_pose_{side}.json 없음, 경유 스킵")

        print(f"이동 중 ({dur}s)...")
        r = _daemon_mod.send_cmd(
            side,
            {"op": "goto", "pose": target_pose, "duration_s": dur},
            timeout=dur + 10.0,
        )
        if r.get("status") == "ok":
            print("  → 이동 완료 ✅ (토크 유지)")
        else:
            print(f"  → 실패: {r}")
        return

    # ── subprocess 경로 (데몬 없을 때 fallback) ───────────────────────
    print("  [fallback] 데몬 미실행 — subprocess 사용 (약 10s 오버헤드)")

    via_json_path: Optional[str] = None
    if via_home:
        home_pose = _load_home_pose(side)
        if home_pose is not None:
            current_lift = current_pose.get("shoulder_lift", 0.0)
            current_elbow = current_pose.get("elbow_flex", 0.0)
            skip = (current_lift < HOME_SKIP_LIFT_THRESHOLD_DEG
                    and abs(current_elbow) < HOME_SKIP_ELBOW_THRESHOLD_DEG)
            if skip:
                print(
                    f"[via_home] 스킵 — shoulder_lift={current_lift:.1f}°"
                    f" elbow_flex={current_elbow:.1f}° (모두 임계값 미만)"
                )
            else:
                print(
                    f"[via_home] 홈 경유 — shoulder_lift={current_lift:.1f}°"
                    f" elbow_flex={current_elbow:.1f}°"
                )
                home_tmp = tempfile.NamedTemporaryFile(
                    mode="w", suffix=".json", delete=False, dir="/tmp"
                )
                json.dump({"pose": home_pose, "move_duration_s": HOME_POSE_MOVE_DURATION_S},
                          home_tmp)
                home_tmp.close()
                via_json_path = home_tmp.name
        else:
            print(f"[via_home] home_pose_{side}.json 없음, 경유 스킵")

    async def _run():
        port, robot_id = _get_robot_port_id(side)
        python_bin = str(ROOT_DIR / ".venv" / "bin" / "python")
        if not Path(python_bin).exists():
            python_bin = "python3"

        pose_data = {"pose": target_pose, "move_duration_s": dur}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, dir="/tmp") as f:
            json.dump(pose_data, f)
            tmp = f.name

        env = {
            **os.environ,
            "ROBOT_PORT": port,
            "ROBOT_ID": robot_id,
            "HF_LEROBOT_CALIBRATION": str(ROOT_DIR / "calibration" / "lerobot" / "shared"),
        }

        cmd = [python_bin, str(GOTO_POSE_SCRIPT), "--pose", tmp, "--keep-torque-on-exit"]
        if via_json_path:
            cmd += ["--via", via_json_path, "--via-duration-s", str(HOME_POSE_MOVE_DURATION_S)]
            total = HOME_POSE_MOVE_DURATION_S + dur
            print(f"이동 중 (홈 {HOME_POSE_MOVE_DURATION_S}s + 목표 {dur}s = {total:.1f}s)...")
        else:
            print(f"이동 중 ({dur}s)...")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            timeout = MOVE_TIMEOUT_S + (HOME_POSE_MOVE_DURATION_S if via_json_path else 0)
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            if proc.returncode == 0:
                print("  → 이동 완료 ✅ (토크 유지)")
            else:
                print(f"  → 실패 (rc={proc.returncode}): {stdout.decode()[-300:]}")
        finally:
            Path(tmp).unlink(missing_ok=True)
            if via_json_path:
                Path(via_json_path).unlink(missing_ok=True)

    asyncio.run(_run())


def _cli_goto(side: str, label: str, duration_override: Optional[float] = None,
              lift_offset_deg: float = 0.0, via_home: bool = True) -> None:
    """레이블로 특정 포즈 직접 이동 (안전 체크 포함)."""
    import sys
    grid = ApproachPoseGrid.load(side)
    if grid.num_points == 0:
        print(f"[오류] 그리드 비어있음 (side={side})")
        sys.exit(1)

    matches = [p for p in grid._points if p.get("label", "") == label]
    if not matches:
        available = [p.get("label", "") for p in grid._points]
        print(f"[오류] '{label}' 레이블 없음. 사용 가능: {available}")
        sys.exit(1)

    _execute_goto(side, matches[0], duration_override, lift_offset_deg, via_home=via_home)


def _cli_release_torque(side: str) -> None:
    """팔 토크 해제 — 손으로 자유롭게 이동 가능."""
    from lerobot.motors import Motor, MotorNormMode
    from lerobot.motors.feetech import FeetechMotorsBus

    port, _ = _get_robot_port_id(side)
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
    bus.disable_torque()
    bus.disconnect()
    print(f"[{side}] 토크 해제 완료. 팔을 자유롭게 움직일 수 있습니다.")


def _cli_enable_torque(side: str) -> None:
    """현재 위치 그대로 토크 활성화 — 팔을 현재 자세로 고정."""
    from lerobot.motors import Motor, MotorNormMode
    from lerobot.motors.feetech import FeetechMotorsBus

    port, _ = _get_robot_port_id(side)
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
    bus.enable_torque()
    bus.disconnect(disable_torque=False)
    print(f"[{side}] 토크 활성화 완료. 팔이 현재 자세로 고정됩니다.")


def _scan_pick_pixel_via_click(image_bgr) -> Optional[tuple[int, int]]:
    """cv2 윈도우로 이미지 표시 → 마우스 클릭 → 원본 픽셀 (px,py) 반환.

    조작:
      좌클릭        — 그리퍼 위치 표시 (재클릭 가능)
      마우스 휠     — 확대/축소
      +/- 또는 =/_ — 확대/축소
      r            — 줌 리셋
      c            — 클릭 취소
      Enter        — 확정
      q / ESC      — 스킵
    """
    try:
        import cv2
    except ImportError:
        return None

    H, W = image_bgr.shape[:2]
    state = {"click": None, "scale": 1.0}

    def on_mouse(event, x, y, flags, param):
        s = state["scale"]
        if event == cv2.EVENT_LBUTTONDOWN:
            ox = max(0, min(int(x / s), W - 1))
            oy = max(0, min(int(y / s), H - 1))
            state["click"] = (ox, oy)
            print(f"  ◉ 클릭: ({ox}, {oy})  [Enter=확정, c=취소, 다시 클릭하면 재지정]")
        elif event == cv2.EVENT_MOUSEWHEEL:
            if flags > 0:
                state["scale"] = min(state["scale"] * 1.25, 6.0)
            else:
                state["scale"] = max(state["scale"] / 1.25, 0.3)

    WIN = "scan (좌클릭=픽셀, 휠=줌, Enter=확정, q=스킵)"
    cv2.namedWindow(WIN, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(WIN, on_mouse)

    print("  ▶ cv2 윈도우에서 그리퍼 위치 클릭 → Enter (또는 q로 스킵)")

    while True:
        s = state["scale"]
        disp = cv2.resize(image_bgr, (int(W * s), int(H * s)),
                          interpolation=cv2.INTER_LINEAR if s < 1 else cv2.INTER_NEAREST)
        if state["click"] is not None:
            cx, cy = state["click"]
            dx, dy = int(cx * s), int(cy * s)
            cv2.drawMarker(disp, (dx, dy), (0, 0, 255), cv2.MARKER_CROSS, 24, 2)
            cv2.circle(disp, (dx, dy), 4, (0, 0, 255), -1)
            cv2.putText(disp, f"({cx},{cy})", (dx + 12, dy - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
        cv2.putText(disp, f"scale {s:.2f}x  | click + Enter to confirm, q skip",
                    (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 0), 1)
        cv2.imshow(WIN, disp)
        key = cv2.waitKey(30) & 0xFF

        if key in (ord('+'), ord('=')):
            state["scale"] = min(state["scale"] * 1.25, 6.0)
        elif key in (ord('-'), ord('_')):
            state["scale"] = max(state["scale"] / 1.25, 0.3)
        elif key == ord('r'):
            state["scale"] = 1.0
        elif key == ord('c'):
            state["click"] = None
            print("  클릭 취소")
        elif key in (ord('q'), 27):  # q or ESC
            cv2.destroyWindow(WIN)
            return None
        elif key in (13, 10):  # Enter
            if state["click"] is not None:
                cv2.destroyWindow(WIN)
                return state["click"]
            print("  먼저 그리퍼 위치를 클릭하세요")


def _scan_get_robot_pos_from_camera(use_click: bool = True,
                                    side: Optional[str] = None) -> Optional[dict[str, float]]:
    """탑캠 스냅샷 → 사용자가 픽셀 지정 → depth + 캘리브레이션 → robot_pos.

    use_click=True: cv2 윈도우에서 클릭 (기본)
    use_click=False: 터미널에 "px py" 키보드 입력 (구식 fallback)
    side: 'left' or 'right' — side별 캘리브 파일 사용. None이면 옛 공용 파일.
    """
    import json as _json
    try:
        import cv2
        import numpy as np
        import pyrealsense2 as rs
        from vision.network_camera_client import NetworkCameraClient, NetworkDepthClient
        from robot.calibration import CameraRobotCalibration
    except ImportError as e:
        print(f"  [스킵] 카메라 모듈 없음: {e}")
        return None

    PREVIEW = Path("/tmp/scan_preview.png")

    def _take_snapshot():
        """스냅샷 + 오버레이 갱신. (color, depth_frame, intr_rs) 반환."""
        print("  탑캠 스냅샷 취득 중...")
        cc = NetworkCameraClient("top", host="localhost", port=8001)
        cc.start(); _color = cc.read_new(timeout_s=5.0); cc.stop()
        dc = NetworkDepthClient("top", host="localhost", port=8001)
        dc.start(); _depth = dc.read_new_depth(timeout_s=5.0); _intr = dc.rs_intrinsics; dc.stop()
        if _color is None or _depth is None or _intr is None:
            print("  [오류] 카메라 프레임 취득 실패")
            return None, None, None
        cv2.imwrite(str(PREVIEW), _color)
        try:
            _cal = CameraRobotCalibration.load(side=side)
            _Ro = np.array(_cal._R); _to = np.array(_cal._t)
            _grid = ApproachPoseGrid.load(side)
            _ov = _color.copy()
            for _p in _grid._points:
                _rv = np.array([_p["robot_pos"]["x"], _p["robot_pos"]["y"], _p["robot_pos"]["z"]])
                _cm = _Ro.T @ (_rv - _to)
                if _cm[2] > 0:
                    _px2 = int(_cm[0] * _intr.fx / _cm[2] + _intr.ppx)
                    _py2 = int(_cm[1] * _intr.fy / _cm[2] + _intr.ppy)
                    cv2.circle(_ov, (_px2, _py2), 5, (0, 0, 255), -1)
                    cv2.circle(_ov, (_px2, _py2), 6, (255, 255, 255), 1)
                    _num = _p.get("label", "").replace("scan_", "")
                    cv2.putText(_ov, _num, (_px2+7, _py2-4),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 255), 1)
            cv2.imwrite("/tmp/scan_preview_overlay.png", _ov)
            print(f"  → 오버레이 갱신 ({_grid.num_points}개 포인트)")
        except Exception:
            pass
        print(f"  → {PREVIEW} 저장")
        return _color, _depth, _intr

    # 스냅샷 루프: Enter=재촬영, s=스킵, px py=확정
    color, depth_frame, intr_rs = _take_snapshot()
    if color is None:
        return None

    if use_click:
        px_py = _scan_pick_pixel_via_click(color)
        if px_py is None:
            print("  [스킵] 사용자 취소")
            return None
        px, py = px_py
    else:
        while True:
            raw = input("  픽셀 좌표 (px py / Enter=재촬영 / s=스킵): ").strip()
            if raw.lower() == "s":
                return None
            if not raw:
                color, depth_frame, intr_rs = _take_snapshot()
                if color is None:
                    return None
                continue
            try:
                px, py = map(int, raw.split())
                # 입력 위치를 사진에 표시해서 확인
                check = color.copy()
                cv2.drawMarker(check, (px, py), (0, 255, 0), cv2.MARKER_CROSS, 20, 2)
                cv2.putText(check, f"({px},{py})", (px+12, py-8),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                cv2.imwrite("/tmp/scan_preview_check.png", check)
                print(f"  → /tmp/scan_preview_check.png 에 위치 표시 (확인하세요)")
                confirm = input("  맞으면 Enter, 다시 입력=r: ").strip().lower()
                if confirm == "r":
                    continue
                break
            except ValueError:
                print("  [오류] 숫자 2개 입력 (예: 320 240)")

    depth_arr = depth_frame._data
    # 엣지 픽셀 depth 누락 대비: 반경을 넓혀가며 탐색
    z = None
    for r in (2, 7, 15):
        patch = depth_arr[max(0, py-r):py+r+1, max(0, px-r):px+r+1].astype(float)
        valid = patch[patch > 0]
        if len(valid) > 0:
            z = float(valid.mean()) * depth_frame._scale
            if r > 2:
                print(f"  (depth: 반경 {r}px 패치로 탐색)")
            break
    if z is None:
        # 탑카메라 고정 높이 fallback (테이블까지 ~0.82m)
        z = 0.82
        print(f"  (depth 탐색 실패 → 고정 z={z}m 사용)")

    intr = rs.intrinsics()
    intr.fx, intr.fy = intr_rs.fx, intr_rs.fy
    intr.ppx, intr.ppy = intr_rs.ppx, intr_rs.ppy
    intr.model = rs.distortion.none
    intr.coeffs = [0] * 5
    cam_xyz = rs.rs2_deproject_pixel_to_point(intr, [float(px), float(py)], z)

    cal = CameraRobotCalibration.load(side=side)
    robot_xyz = cal.transform(list(cam_xyz))
    print(f"  cam: ({cam_xyz[0]:.3f}, {cam_xyz[1]:.3f}, {cam_xyz[2]:.3f})")
    print(f"  robot[{side or 'shared'}]: x={robot_xyz[0]:.3f}  y={robot_xyz[1]:.3f}  z={robot_xyz[2]:.3f}")
    return {
        "x": float(robot_xyz[0]), "y": float(robot_xyz[1]), "z": float(robot_xyz[2]),
        "_cam_xy": [round(float(cam_xyz[0]), 6), round(float(cam_xyz[1]), 6)],
    }


def _cli_scan(side: str, click_mode: bool = True) -> None:
    """대화형 그리드 수집 모드.

    click_mode=True   : 탑캠 스냅샷 → cv2 윈도우 클릭으로 픽셀 지정 (X11 GUI 필요)
    click_mode=False  : 키보드로 'px py' 입력 + 외부 image viewer 자동 띄움 (SSH 친화)
    레이블 빈칸이면 scan_N 자동 부여. q + Enter 로 종료.

    FK 자동 수집 모드는 좌표계 불일치 (캘리브 Kabsch 좌표계 ≠ FK 좌표계) 로
    런타임 IDW가 어긋나기 때문에 제거됨.
    """
    import subprocess
    import os as _os

    grid = ApproachPoseGrid.load(side)
    mode_str = "카메라 + 클릭" if click_mode else "카메라 + 키보드"
    print(f"\n[scan] {side} 팔 그리드 수집 모드 ({mode_str}) — 현재 {grid.num_points}개")
    print("  1) 팔을 원하는 위치에 놓기")
    if click_mode:
        print("  2) Enter → 탑캠 스냅샷 + cv2 윈도우 뜸 (좌클릭=픽셀, 휠=줌, Enter=확정)")
    else:
        print("  2) Enter → 탑캠 스냅샷 저장됨 (/tmp/scan_preview.png)")
        print("  3) 이미지 자동 뷰어에서 그리퍼 위치 마우스 갖다 대고 픽셀 확인")
        print("  4) 터미널에 'px py' 입력 (예: 480 250)")
    print("  q + Enter → 종료\n")

    # 키보드 모드: 자동으로 display 뷰어 백그라운드 띄움 (DISPLAY=:0)
    viewer_proc = None
    if not click_mode:
        # 첫 더미 이미지 생성 (display가 빈 파일 못 열어서)
        preview = Path("/tmp/scan_preview.png")
        if not preview.exists():
            try:
                import numpy as _np
                import cv2 as _cv2
                _cv2.imwrite(str(preview), _np.zeros((480, 640, 3), dtype=_np.uint8))
            except Exception:
                pass

        env = _os.environ.copy()
        env.setdefault("DISPLAY", ":0")
        try:
            viewer_proc = subprocess.Popen(
                ["display", "-update", "1", str(preview)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(f"  [auto] ImageMagick display 뷰어 시작 (PID={viewer_proc.pid}, "
                  f"DISPLAY={env.get('DISPLAY')}, 1초마다 자동 갱신)")
        except FileNotFoundError:
            print("  [warn] 'display' 명령 없음. 설치: sudo apt install imagemagick")
            print("        수동으로 뷰어 띄우려면: DISPLAY=:0 display -update 1 /tmp/scan_preview.png &")
            viewer_proc = None

    n = grid.num_points + 1  # 기존 포인트 수 이어서 번호 부여
    try:
        while True:
            inp = input(f"[{grid.num_points + 1}번째] 레이블 (빈칸=scan_{n}, q=종료): ").strip()
            if inp.lower() == "q":
                break
            label = inp if inp else f"scan_{n}"

            print("  현재 자세 읽는 중...")
            try:
                pose = _capture_current_pose(side)
            except Exception as e:
                print(f"  [오류] {e}")
                continue

            print(f"  관절: { {k: round(v,1) for k,v in pose.items()} }")

            rpos = _scan_get_robot_pos_from_camera(use_click=click_mode, side=side)
            if rpos is None:
                print("  robot_pos 취득 실패 — 이 포인트 스킵")
                continue

            grid.add_point(robot_pos=rpos, pose=pose, label=label)
            grid.save()
            print(f"  → '{label}' 저장 ✅  (총 {grid.num_points}개)\n")
            n += 1
    finally:
        if viewer_proc is not None:
            try:
                viewer_proc.terminate()
                viewer_proc.wait(timeout=2.0)
                print(f"  [auto] display 뷰어 종료 (PID={viewer_proc.pid})")
            except Exception:
                pass

    print(f"\n최종 그리드: {grid.num_points}개")
    grid.print_table()


def _cli_read_joints(side: str) -> None:
    """현재 팔로워 관절 각도 읽기 + FK 위치 자동 계산 출력."""
    from robot.calibration import fk_end_effector

    print(f"[read-joints] {side} 팔 관절 읽는 중...")
    pose = _capture_current_pose(side)

    print("\n현재 관절 각도:")
    for k, v in pose.items():
        print(f"  {k:20s}: {v:+8.3f}°")

    fk = fk_end_effector(pose)
    print(f"\nFK 결과 (근사, 로봇 베이스 프레임, 미터):")
    print(f"  x={fk[0]:.4f}  y={fk[1]:.4f}  z={fk[2]:.4f}")
    print(f"  --collect 입력값: {fk[0]:.4f} {fk[1]:.4f} {fk[2]:.4f}")


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Phase 1 팔 접근 자세 그리드 관리")
    parser.add_argument("--side", choices=["left", "right"], required=True)
    parser.add_argument("--record",      action="store_true", help="현재 자세를 그리드에 기록")
    parser.add_argument("--scan",        action="store_true", help="대화형 수집 모드 (팔 이동 후 Enter, cv2 클릭으로 픽셀 지정)")
    parser.add_argument("--type-pixel",  action="store_true", help="--scan 클릭 모드 끄고 키보드로 'px py' 입력 (fallback)")
    parser.add_argument("--release",        action="store_true", help="토크 해제 (팔 자유 이동)")
    parser.add_argument("--enable-torque",  action="store_true", help="현재 자세 그대로 토크 활성화 (팔 고정)")
    parser.add_argument("--home",           action="store_true", help="홈 포즈로 이동 (home_pose_{side}.json)")
    parser.add_argument("--list",        action="store_true", help="그리드 목록 출력")
    parser.add_argument("--test",        action="store_true", help="그리드 자세 순회 이동 테스트")
    parser.add_argument("--goto",        metavar="LABEL",     help="지정 레이블 자세로 이동 (안전 체크 포함)")
    parser.add_argument("--read-joints", action="store_true",
                        help="현재 관절 각도 + FK 위치 출력 (캘리브레이션 입력값 확인용)")
    parser.add_argument("--label", default="", help="자세 레이블 (예: center, left, near)")
    parser.add_argument("--pos", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="로봇 프레임 위치 (미터), --record 에서 수동 입력 대신 사용")
    parser.add_argument("--duration", type=float, default=None,
                        help="이동 시간(초) 오버라이드 (기본: 기록된 값)")
    parser.add_argument("--lift-offset", type=float, default=0.0,
                        help="shoulder_lift에 더할 각도(°). 바닥 긁힘 방지. 예: --lift-offset 15")
    parser.add_argument("--no-via-home", dest="via_home", action="store_false", default=True,
                        help="홈 포즈 경유 없이 목표 자세로 직접 이동 (기본: 경유 ON)")
    args = parser.parse_args()

    if args.release:
        _cli_release_torque(args.side)
    elif args.enable_torque:
        _cli_enable_torque(args.side)
    elif args.home:
        home_pose = _load_home_pose(args.side)
        if home_pose is None:
            print(f"[오류] home_pose_{args.side}.json 없음")
            sys.exit(1)
        dummy = {"label": f"home_{args.side}", "pose": home_pose,
                 "robot_pos": {"x": 0, "y": 0, "z": 0}, "move_duration_s": 3.0}
        _execute_goto(args.side, dummy, duration_override=args.duration,
                      lift_offset_deg=0.0, via_home=False)
    elif args.scan:
        _cli_scan(args.side, click_mode=not args.type_pixel)
    elif args.record:
        _cli_record(args.side, args.label, args.pos)
    elif args.list:
        ApproachPoseGrid.load(args.side).print_table()
    elif args.test:
        _cli_test(args.side)
    elif args.goto:
        _cli_goto(args.side, args.goto, args.duration, args.lift_offset, via_home=args.via_home)
    elif args.read_joints:
        _cli_read_joints(args.side)
    else:
        parser.print_help()
