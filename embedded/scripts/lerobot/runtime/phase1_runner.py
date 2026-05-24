from __future__ import annotations

import time
from typing import Any


def _run_phase1(
    robot,
    perception: list[dict],
    side: str,
    class_id: int = 64,
    conf: float = 0.25,
    lift_offset: float = 15.0,
    dry_run: bool = False,
    duration_s: float = 3.0,
) -> dict[str, Any]:
    """Phase 1: perception 캐시에서 감지 결과 → IDW 보간 → bus 직접 이동.

    YOLO 직접 실행 없음 — 1호기 top_yolo_runner 가 server.py 로 전송한
    latest_perception 스냅샷을 사용. 이동은 _goto_follower_rest 와 동일한
    bus.sync_write smoothstep 패턴 사용 (subprocess/포트 충돌 없음).
    """
    if side not in {"left", "right", "both"}:
        return {"status": "error", "msg": f"unsupported side: {side!r}"}

    import numpy as np
    from robot.calibration import CameraRobotCalibration
    from robot.hybrid_arm_controller import ApproachPoseGrid

    # ── perception 필터링 ────────────────────────────────────────────────
    candidates = [
        obj for obj in (perception or [])
        if obj.get("class_id") == class_id
        and obj.get("confidence", 0) >= conf
        and obj.get("position_3d") is not None
    ]
    if not candidates:
        return {"status": "not_found", "msg": f"class_id={class_id} conf>={conf} 감지 없음 (캐시 {len(perception or [])}개)"}

    # ── bus 헬퍼 ────────────────────────────────────────────────────────
    def _get_bus(target_side: str):
        if hasattr(robot, "left_arm") and hasattr(robot, "right_arm"):
            return robot.left_arm.bus if target_side == "left" else robot.right_arm.bus
        return robot.bus

    def _goto_pose(target_side: str, target_pose: dict) -> None:
        """smoothstep 보간으로 bus 직접 이동 (_goto_follower_rest 동일 패턴)."""
        bus = _get_bus(target_side)
        current = bus.sync_read("Present_Position")
        common = [k for k in target_pose if k in current]
        if not common:
            raise RuntimeError(f"target/present 공통 모터 없음 (side={target_side})")
        steps = max(30, int(duration_s * 30))
        for i in range(1, steps + 1):
            t = i / steps
            smooth = t * t * (3.0 - 2.0 * t)
            goal = {k: float(current[k]) + (target_pose[k] - float(current[k])) * smooth for k in common}
            bus.sync_write("Goal_Position", goal)
            time.sleep(duration_s / steps)

    # ── 단일 감지 → 접근 자세 계산 + 이동 ──────────────────────────────
    def _run_one(target_side: str, obj: dict) -> dict[str, Any]:
        p3d = obj["position_3d"]
        cam_xyz = [p3d["x"], p3d["y"], p3d["z"]]
        pixel = [obj.get("pixel", {}).get("cx", 0), obj.get("pixel", {}).get("cy", 0)]
        try:
            cal = CameraRobotCalibration.load(side=target_side)
            robot_xyz = cal.transform(list(cam_xyz))
            grid = ApproachPoseGrid.load(target_side)
            if grid.num_points == 0:
                return {"status": "error", "msg": f"approach grid empty (side={target_side})"}
            pos_dict = {"x": float(robot_xyz[0]), "y": float(robot_xyz[1]), "z": float(robot_xyz[2])}
            calib_R_t = (np.asarray(cal._R), np.asarray(cal._t))
            point = grid.interpolate_pose(
                pos_dict, k=4,
                cam_xy=(float(cam_xyz[0]), float(cam_xyz[1])),
                calib_R_t=calib_R_t,
            )
            if point is None:
                return {"status": "error", "msg": f"IDW 보간 실패 (side={target_side})"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}

        target_pose = {k: float(v) for k, v in point["pose"].items()}
        # shoulder_lift 음수 방향이 위 → lift_offset 만큼 빼야 올라감
        if lift_offset != 0.0 and "shoulder_lift" in target_pose:
            target_pose["shoulder_lift"] = round(target_pose["shoulder_lift"] - lift_offset, 3)

        if not dry_run:
            try:
                _goto_pose(target_side, target_pose)
            except Exception as exc:  # noqa: BLE001
                return {"status": "error", "msg": f"이동 실패: {exc}"}

        return {
            "status": "done",
            "side": target_side,
            "pixel": [int(pixel[0]), int(pixel[1])],
            "cam_xyz": [float(v) for v in cam_xyz],
            "pose": target_pose,
        }

    # ── side 분기 ────────────────────────────────────────────────────────
    if side == "both":
        results = []
        for obj in candidates:
            cam_x = float(obj["position_3d"]["x"])
            if cam_x > 0:
                target_side = "left"
            elif cam_x < 0:
                target_side = "right"
            else:
                continue
            results.append(_run_one(target_side, obj))
        if not results:
            return {"status": "not_found", "msg": "cam_x=0 인 감지만 있음"}
        errors = [r["msg"] for r in results if r.get("status") == "error"]
        if errors:
            return {"status": "error", "side": "both", "msg": "; ".join(errors), "results": results}
        return {"status": "done", "side": "both", "results": results}

    # 단일 side: conf 최고 후보 선택
    best = max(candidates, key=lambda o: o.get("confidence", 0))
    return _run_one(side, best)
