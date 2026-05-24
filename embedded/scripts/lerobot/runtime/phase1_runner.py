from __future__ import annotations

import contextlib
import time
from typing import Any

# D456 top camera intrinsics @ 640×480 (approximate).
# Used when position_3d is null (depth unavailable from 1호기 depth client).
_TOP_CAM_FX: float = 605.0
_TOP_CAM_FY: float = 605.0
_TOP_CAM_PPX: float = 320.0
_TOP_CAM_PPY: float = 240.0
_TOP_CAM_Z: float = 0.55  # metres — matches --cam-h default in top_yolo_runner


def _parse_class_id(obj: dict) -> int | None:
    """object_id "unknown_64_0" → 64. Falls back to None on parse failure."""
    oid = obj.get("object_id", "")
    parts = oid.split("_")
    if len(parts) >= 2:
        with contextlib.suppress(ValueError):
            return int(parts[-2])
    return None


def _bbox_center(obj: dict) -> tuple[int, int]:
    bbox = obj.get("bbox") or [0, 0, 0, 0]
    return (bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2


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

    perception 메시지 구조 (vision_detector.Detection.to_dict() 기준):
      object_id: "unknown_64_0"  (class_id 는 object_id 에서 파싱)
      name: "mouse"
      confidence: 0.826
      bbox: [x1, y1, x2, y2]
      position_3d: {x, y, z} | null  (depth 없으면 null)
    """
    if side not in {"left", "right", "both"}:
        return {"status": "error", "msg": f"unsupported side: {side!r}"}

    import numpy as np
    from robot.calibration import CameraRobotCalibration
    from robot.hybrid_arm_controller import ApproachPoseGrid

    # ── perception 필터링 ────────────────────────────────────────────────
    candidates = [
        obj for obj in (perception or [])
        if _parse_class_id(obj) == class_id
        and obj.get("confidence", 0) >= conf
    ]
    if not candidates:
        return {
            "status": "not_found",
            "msg": f"class_id={class_id} conf>={conf} 감지 없음 (캐시 {len(perception or [])}개)",
        }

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
        cx, cy = _bbox_center(obj)
        pos3d = obj.get("position_3d")

        try:
            cal = CameraRobotCalibration.load(side=target_side)
            grid = ApproachPoseGrid.load(target_side)
            if grid.num_points == 0:
                return {"status": "error", "msg": f"approach grid empty (side={target_side})"}

            calib_R_t = (np.asarray(cal._R), np.asarray(cal._t))

            if pos3d is not None:
                # Branch A: depth 있음 → 3D 좌표 그대로 사용
                cam_xy = (float(pos3d["x"]), float(pos3d["y"]))
                robot_xyz = cal.transform([pos3d["x"], pos3d["y"], pos3d["z"]])
                robot_pos = {"x": float(robot_xyz[0]), "y": float(robot_xyz[1]), "z": float(robot_xyz[2])}
                cam_xyz_log = [float(pos3d["x"]), float(pos3d["y"]), float(pos3d["z"])]
            else:
                # Branch B: depth 없음 → bbox center + 고정 깊이로 cam_xy 추정
                # interpolate_pose()는 cam_xy 제공 시 cam_xy 기준 IDW 탐색
                # robot_pos는 시그니처 상 필수이나 cam_xy 탐색 시 무시됨
                cam_x = (cx - _TOP_CAM_PPX) / _TOP_CAM_FX * _TOP_CAM_Z
                cam_y = (cy - _TOP_CAM_PPY) / _TOP_CAM_FY * _TOP_CAM_Z
                cam_xy = (cam_x, cam_y)
                robot_pos = {"x": 0.0, "y": 0.0, "z": 0.0}
                cam_xyz_log = [cam_x, cam_y, _TOP_CAM_Z]

            point = grid.interpolate_pose(
                robot_pos, k=4,
                cam_xy=cam_xy,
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

        depth_src = "position_3d" if pos3d is not None else f"bbox+depth_assumed({_TOP_CAM_Z}m)"
        return {
            "status": "done",
            "side": target_side,
            "pixel": [cx, cy],
            "cam_xyz": cam_xyz_log,
            "pose": target_pose,
            "depth_src": depth_src,
        }

    # ── side 분기 ────────────────────────────────────────────────────────
    if side == "both":
        results = []
        for obj in candidates:
            # cam_x 부호 판단: position_3d 있으면 x 사용, 없으면 bbox center 기준 추정
            pos3d = obj.get("position_3d")
            if pos3d is not None:
                cam_x = float(pos3d["x"])
            else:
                cx, _ = _bbox_center(obj)
                cam_x = (cx - _TOP_CAM_PPX) / _TOP_CAM_FX * _TOP_CAM_Z
            # cam_x > 0 = 카메라 오른쪽 = 사용자 왼쪽 = 왼팔
            # cam_x < 0 = 카메라 왼쪽 = 사용자 오른쪽 = 오른팔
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


# ---------------------------------------------------------------------------
# Phase 1 자동 모드
# ---------------------------------------------------------------------------

_MOUSE_CLASS_ID: int = 64
_KEYBOARD_CLASS_ID: int = 66
_MOUSE_STABLE_CONF: float = 0.10
_KEYBOARD_CONF: float = 0.10
_STABLE_MIN_COUNT: int = 2   # 최근 5개 스냅샷 중 몇 개 이상이면 "안정"


def _make_corner_obj(class_id: int, px: int, py: int, conf: float = 1.0) -> dict:
    """특정 픽셀 위치를 단점 bbox 로 가진 가상 perception 객체."""
    return {
        "object_id": f"unknown_{class_id}_0",
        "confidence": conf,
        "bbox": [px, py, px, py],
        "position_3d": None,
    }


def _is_stable_mouse(history) -> bool:
    """최근 스냅샷 최대 5개 중 _STABLE_MIN_COUNT개 이상에서 마우스 감지."""
    recent = list(history)[-5:]
    if len(recent) < _STABLE_MIN_COUNT:
        return False
    count = sum(
        1 for snap in recent
        if any(
            _parse_class_id(o) == _MOUSE_CLASS_ID
            and o.get("confidence", 0) >= _MOUSE_STABLE_CONF
            for o in snap
        )
    )
    return count >= _STABLE_MIN_COUNT


def _run_phase1_auto(
    robot,
    perception: list[dict],
    perception_history,
    dry_run: bool = False,
    duration_s: float = 3.0,
) -> dict:
    """자동 감지 모드.

    우선순위:
      1. 흰마우스(class_id=64) 안정 감지 → 중앙 접근 → target_profile="wm_remove"
      2. 키보드(class_id=66) 감지 → 카메라 좌상단→우팔, 우상단→왼팔 → target_profile="kboard_create_bimanual"

    반환:
      {"status":"done", "target_profile": "...", "phase1": {...}}
      {"status":"not_found", "msg": "..."}
      {"status":"error", "msg": "..."}
    """
    # ── 1. 마우스 안정 감지 ─────────────────────────────────────────────
    stable = _is_stable_mouse(perception_history)
    if not stable:
        # history 부족 시 현재 캐시에서 직접 확인 (폴백)
        stable = any(
            _parse_class_id(o) == _MOUSE_CLASS_ID
            and o.get("confidence", 0) >= _MOUSE_STABLE_CONF
            for o in (perception or [])
        )

    if stable:
        result = _run_phase1(
            robot, perception, "both",
            class_id=_MOUSE_CLASS_ID,
            conf=_MOUSE_STABLE_CONF,
            dry_run=dry_run,
            duration_s=duration_s,
        )
        if result.get("status") == "not_found":
            # 캐시와 history 불일치(타이밍) — 키보드로 폴스루
            pass
        else:
            return {"status": result["status"], "target_profile": "wm_remove", "phase1": result}

    # ── 2. 키보드 감지 ──────────────────────────────────────────────────
    kboard_list = [
        o for o in (perception or [])
        if _parse_class_id(o) == _KEYBOARD_CLASS_ID
        and o.get("confidence", 0) >= _KEYBOARD_CONF
    ]
    if not kboard_list:
        return {"status": "not_found", "msg": "마우스(안정)/키보드 모두 미감지"}

    kboard = max(kboard_list, key=lambda o: o.get("confidence", 0))
    bbox = kboard.get("bbox") or [0, 0, 0, 0]
    x1, y1, x2, _y2 = bbox
    conf = float(kboard.get("confidence", 1.0))

    # 카메라 시점 좌상단(x1,y1) → 우팔, 카메라 시점 우상단(x2,y1) → 왼팔
    right_obj = _make_corner_obj(_KEYBOARD_CLASS_ID, x1, y1, conf)
    left_obj  = _make_corner_obj(_KEYBOARD_CLASS_ID, x2, y1, conf)

    import numpy as np
    from robot.calibration import CameraRobotCalibration
    from robot.hybrid_arm_controller import ApproachPoseGrid

    results = []
    for target_side, fake_obj in [("right", right_obj), ("left", left_obj)]:
        r = _run_phase1(
            robot, [fake_obj], target_side,
            class_id=_KEYBOARD_CLASS_ID,
            conf=0.0,  # 가상 객체이므로 conf 필터 불필요
            dry_run=dry_run,
            duration_s=duration_s,
        )
        results.append(r)

    errors = [r["msg"] for r in results if r.get("status") == "error"]
    if errors:
        return {"status": "error", "msg": "; ".join(errors), "phase1": {"results": results}}

    return {
        "status": "done",
        "target_profile": "kboard_create_bimanual",
        "phase1": {"status": "done", "side": "both", "results": results},
    }
