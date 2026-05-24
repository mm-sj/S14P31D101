#!/usr/bin/env python3
"""탑캠 YOLO 감지 → 캘리브레이션 변환 → 팔 접근 자세 이동.

사용법:
    # 드라이런 (이동 없이 어디로 갈지만 출력)
    uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --dry-run

    # 실제 이동
    uv run python scripts/lerobot/runtime/detect_and_approach.py --side left

    # 특정 클래스만 (기본: mouse=64)
    uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --class-id 64

    # lift 보정 포함
    uv run python scripts/lerobot/runtime/detect_and_approach.py --side left --lift-offset 15
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT_DIR))

LOG_PATH = Path("/tmp/detect_approach_last.log")

import cv2
import numpy as np

from vision.network_camera_client import NetworkCameraClient, NetworkDepthClient
from robot.calibration import CameraRobotCalibration
from robot.hybrid_arm_controller import ApproachPoseGrid, _execute_goto


MOUSE_CLASS_ID = 64  # COCO: mouse
WS_COLOR = "ws://localhost:8001/camera/top"
WS_DEPTH = "ws://localhost:8001/camera/top_depth"


def _deproject(intr: dict, px: int, py: int, depth_arr: np.ndarray) -> list[float] | None:
    """픽셀 + depth → 카메라 3D 좌표 (미터)."""
    try:
        import pyrealsense2 as rs
    except ImportError:
        return None

    patch = depth_arr[max(0, py-1):py+2, max(0, px-1):px+2].astype(float)
    valid = patch[patch > 0]
    if len(valid) == 0:
        return None
    z = float(valid.mean()) * intr["scale"]

    intr_rs = rs.intrinsics()
    intr_rs.fx, intr_rs.fy = intr["fx"], intr["fy"]
    intr_rs.ppx, intr_rs.ppy = intr["ppx"], intr["ppy"]
    intr_rs.model = rs.distortion.none
    intr_rs.coeffs = [0] * 5
    return rs.rs2_deproject_pixel_to_point(intr_rs, [float(px), float(py)], z)


def _grab_frames():
    """탑캠에서 color + depth + intrinsics 한 프레임 취득."""
    color_client = NetworkCameraClient("top", host="localhost", port=8001)
    color_client.start()
    color = color_client.read_new(timeout_s=5.0)
    color_client.stop()
    if color is None:
        print("[오류] color 프레임 수신 실패")
        return None

    depth_client = NetworkDepthClient("top", host="localhost", port=8001)
    depth_client.start()
    depth_frame = depth_client.read_new_depth(timeout_s=5.0)
    intr_rs = depth_client.rs_intrinsics
    depth_client.stop()

    if depth_frame is None or intr_rs is None:
        print("[오류] depth 프레임 수신 실패")
        return None

    intr = {
        "fx": intr_rs.fx, "fy": intr_rs.fy,
        "ppx": intr_rs.ppx, "ppy": intr_rs.ppy,
        "scale": depth_frame._scale,
    }
    return color, depth_frame._data, intr


_YOLO_MODEL_CACHE = {}

def _detect_object(color: np.ndarray, depth: np.ndarray, intr: dict,
                   class_id, conf: float = 0.3,
                   model_name: str = "yolov8n.pt",
                   roi: tuple[int, int, int, int] | None = None):
    """YOLO로 class_id 물체 감지 → 카메라 3D 좌표 반환.

    class_id: int (단일) 또는 list[int]/tuple[int] (여러 후보, conf 최고 우선)
    roi: (x, y, w, h) 책상 영역 ROI. None이면 전체 이미지 사용.
         ROI 적용 시 YOLO는 크롭 이미지에 동작하지만,
         depth/intrinsics는 원본 좌표계를 유지해 deproject 정확도 보존.
    """
    from ultralytics import YOLO

    if model_name not in _YOLO_MODEL_CACHE:
        _YOLO_MODEL_CACHE[model_name] = YOLO(model_name)
    model = _YOLO_MODEL_CACHE[model_name]

    # class_id를 항상 리스트로 정규화
    target_ids = set([class_id]) if isinstance(class_id, int) else set(class_id)

    # ROI 크롭 (depth는 절대 크롭 안 함)
    if roi is not None:
        rx, ry, rw, rh = roi
        H, W = color.shape[:2]
        rx = max(0, min(rx, W - 1))
        ry = max(0, min(ry, H - 1))
        rw = max(1, min(rw, W - rx))
        rh = max(1, min(rh, H - ry))
        yolo_input = color[ry:ry+rh, rx:rx+rw]
        ox, oy = rx, ry  # 크롭 → 원본 좌표 변환 오프셋
    else:
        yolo_input = color
        ox, oy = 0, 0

    results = model(yolo_input, conf=conf, verbose=False)

    save_debug = getattr(_detect_object, "_save_debug", False)
    vis = color.copy()
    if roi is not None:
        # ROI 영역을 시각화 (파란 박스)
        cv2.rectangle(vis, (ox, oy), (ox+rw, oy+rh), (255, 100, 0), 1)
        cv2.putText(vis, "ROI", (ox+5, oy+15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 100, 0), 1)

    # 모든 감지 박스 시각화 — 좌표는 원본 좌표계로 역변환
    all_boxes = []
    if results and results[0].boxes is not None:
        for box in results[0].boxes:
            cls = int(box.cls[0])
            c = float(box.conf[0])
            x1c, y1c, x2c, y2c = map(int, box.xyxy[0])
            # 크롭 좌표 → 원본 좌표
            x1, y1 = x1c + ox, y1c + oy
            x2, y2 = x2c + ox, y2c + oy
            all_boxes.append((cls, c, x1, y1, x2, y2, model.names[cls]))

    if not all_boxes:
        print(f"  [YOLO] 아무것도 감지 못함 (conf < {conf}, 책상 비어있거나 너무 작음)")
        if save_debug:
            cv2.putText(vis, "NO DETECTION", (20, 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)
            cv2.imwrite("/tmp/detect_result.png", vis)
            print(f"  [이미지] /tmp/detect_result.png 저장 (감지 실패 — 원본만)")
        return None, None

    # 모든 감지 출력 + 박스 그리기
    print(f"  [YOLO] 감지된 객체 {len(all_boxes)}개:")
    for cls, c, x1, y1, x2, y2, name in all_boxes:
        is_target = (cls in target_ids)
        color_box = (0, 255, 0) if is_target else (180, 180, 180)
        thick = 2 if is_target else 1
        cv2.rectangle(vis, (x1, y1), (x2, y2), color_box, thick)
        cv2.putText(vis, f"{name} {c:.2f}", (x1, y1-6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color_box, 1)
        marker = "  ← TARGET" if is_target else ""
        print(f"    cls={cls:3d} ({name}): conf={c:.2f}  bbox=({x1},{y1})-({x2},{y2}){marker}")

    # target class 중 conf 최고 선택
    target_boxes = [b for b in all_boxes if b[0] in target_ids]
    if not target_boxes:
        print(f"  [YOLO] class_id={sorted(target_ids)} 감지 못함")
        if save_debug:
            cv2.imwrite("/tmp/detect_result.png", vis)
            print(f"  [이미지] /tmp/detect_result.png 저장 (감지 박스만, target 없음)")
        return None, None

    target_boxes.sort(key=lambda b: b[1], reverse=True)
    cls, best_conf, x1, y1, x2, y2, label = target_boxes[0]
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2

    print(f"  [YOLO] {label} 선택 ✅  conf={best_conf:.2f}  center=({cx},{cy})")

    # depth는 원본 좌표계 — cx, cy는 이미 원본 좌표
    cam_xyz = _deproject(intr, cx, cy, depth)
    if cam_xyz is None:
        print(f"  [오류] 픽셀 ({cx},{cy}) depth 없음")
        if save_debug:
            cv2.imwrite("/tmp/detect_result.png", vis)
        return None, None

    print(f"  [3D]   카메라 프레임: x={cam_xyz[0]:.4f}  y={cam_xyz[1]:.4f}  z={cam_xyz[2]:.4f}")

    cv2.circle(vis, (cx, cy), 6, (0, 0, 255), -1)
    if save_debug:
        cv2.imwrite("/tmp/detect_result.png", vis)
        print(f"  [이미지] /tmp/detect_result.png 저장")

    return cam_xyz, (cx, cy)


def _detect_all_objects(color: np.ndarray, depth: np.ndarray, intr: dict,
                        class_id, conf: float = 0.3,
                        model_name: str = "yolov8n.pt"):
    """YOLO로 class_id 물체 전부 감지 → [(cam_xyz, pixel), ...] 반환."""
    from ultralytics import YOLO

    if model_name not in _YOLO_MODEL_CACHE:
        _YOLO_MODEL_CACHE[model_name] = YOLO(model_name)
    model = _YOLO_MODEL_CACHE[model_name]

    target_ids = set([class_id]) if isinstance(class_id, int) else set(class_id)
    results = model(color, conf=conf, verbose=False)

    save_debug = getattr(_detect_all_objects, "_save_debug", False)
    vis = color.copy() if save_debug else None

    detections: list[tuple[list[float], tuple[int, int]]] = []
    if not results or results[0].boxes is None:
        if save_debug:
            cv2.imwrite("/tmp/detect_result.png", color)
        return detections

    for box in results[0].boxes:
        cls = int(box.cls[0])
        c = float(box.conf[0])
        if cls not in target_ids:
            if save_debug:
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                cv2.rectangle(vis, (x1, y1), (x2, y2), (180, 180, 180), 1)
                cv2.putText(vis, f"{model.names[cls]} {c:.2f}", (x1, y1-6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1)
            continue

        x1, y1, x2, y2 = map(int, box.xyxy[0])
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        cam_xyz = _deproject(intr, cx, cy, depth)
        if cam_xyz is None:
            continue

        detections.append((list(cam_xyz), (cx, cy)))
        if save_debug:
            cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 2)
            cv2.circle(vis, (cx, cy), 6, (0, 0, 255), -1)
            cv2.putText(vis, f"mouse {c:.2f}", (x1, y1-6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

    if save_debug:
        cv2.putText(vis, f"{len(detections)} mice", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        cv2.imwrite("/tmp/detect_result.png", vis)

    return detections


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=["left", "right"], required=True)
    parser.add_argument("--class-id", type=int, default=MOUSE_CLASS_ID,
                        help=f"감지할 COCO class ID (기본: {MOUSE_CLASS_ID}=mouse)")
    parser.add_argument("--lift-offset", type=float, default=15.0,
                        help="shoulder_lift 보정 (기본 15°, 위로)")
    parser.add_argument("--dry-run", action="store_true",
                        help="이동 없이 어느 포즈로 갈지만 출력")
    parser.add_argument("--conf", type=float, default=0.3,
                        help="YOLO confidence threshold (기본 0.3)")
    parser.add_argument("--save-debug", action="store_true",
                        help="감지 결과 이미지를 /tmp/detect_result.png 에 저장")
    parser.add_argument("--log", action="store_true",
                        help=f"실행 결과를 {LOG_PATH} / .json 에 저장 (기본 OFF)")
    parser.add_argument("--duration", type=float, default=None,
                        help="이동 시간 (초, 기본: 그리드 저장값 사용)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    log = logging.getLogger("detect_approach")
    if args.log:
        fh = logging.FileHandler(str(LOG_PATH), mode="w", encoding="utf-8")
        log.addHandler(fh)

    run_info: dict = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "args": vars(args),
    }

    t_total = time.perf_counter()

    log.info("=== 탑캠 프레임 취득 ===")
    t0 = time.perf_counter()
    frames = _grab_frames()
    t_grab = time.perf_counter() - t0
    if frames is None:
        log.error("[오류] 프레임 취득 실패")
        sys.exit(1)
    color, depth, intr = frames
    log.info(f"  color: {color.shape}  depth: {depth.shape}  [{t_grab*1000:.0f}ms]")

    log.info(f"\n=== YOLO 감지 (class={args.class_id}) ===")
    _detect_object._save_debug = args.save_debug
    t0 = time.perf_counter()
    cam_xyz, pixel = _detect_object(color, depth, intr, args.class_id, args.conf)
    t_yolo = time.perf_counter() - t0
    if cam_xyz is None:
        log.error("[실패] 물체를 감지하지 못했습니다.")
        sys.exit(1)
    log.info(f"  [YOLO {t_yolo*1000:.0f}ms]")

    run_info["pixel"] = pixel
    run_info["cam_xyz"] = list(cam_xyz)

    log.info(f"\n=== 캘리브레이션 변환 ===")
    try:
        cal = CameraRobotCalibration.load(side=args.side)
    except Exception as e:
        log.error(f"[오류] 캘리브레이션 로드 실패: {e}")
        sys.exit(1)

    t0 = time.perf_counter()
    robot_xyz = cal.transform(list(cam_xyz))
    t_calib = time.perf_counter() - t0
    run_info["robot_xyz"] = list(robot_xyz)
    log.info(f"  로봇 프레임: x={robot_xyz[0]:.4f}  y={robot_xyz[1]:.4f}  z={robot_xyz[2]:.4f}  [{t_calib*1000:.2f}ms]")

    log.info(f"\n=== 접근 포즈 탐색 ===")
    grid = ApproachPoseGrid.load(args.side)
    if grid.num_points == 0:
        log.error(f"[오류] 그리드 비어있음 (side={args.side})")
        sys.exit(1)

    pos_dict = {"x": robot_xyz[0], "y": robot_xyz[1], "z": robot_xyz[2]}
    calib_R_t = (np.asarray(cal._R), np.asarray(cal._t))
    t0 = time.perf_counter()
    nearest = grid.interpolate_pose(
        pos_dict, k=4,
        cam_xy=(cam_xyz[0], cam_xyz[1]),
        calib_R_t=calib_R_t,
    )
    t_grid = time.perf_counter() - t0
    rp = nearest["robot_pos"]
    dist = float(np.linalg.norm(
        np.array([rp["x"], rp["y"]]) - np.array([robot_xyz[0], robot_xyz[1]])
    ))
    run_info["nearest_label"] = nearest["label"]
    run_info["interp_pos"] = rp
    run_info["interp_pose"] = nearest["pose"]
    run_info["xy_dist_mm"] = round(dist * 1000, 1)
    log.info(f"  → '{nearest['label']}'  interp_pos=({rp['x']:.3f},{rp['y']:.3f})  XY거리={dist*1000:.0f}mm  [{t_grid*1000:.1f}ms]")
    log.info(f"  보간 자세: {nearest['pose']}")

    t_pipeline = time.perf_counter() - t_total
    log.info(f"\n=== 타이밍 요약 ===")
    log.info(f"  프레임 취득:     {t_grab*1000:.0f}ms")
    log.info(f"  YOLO 추론:       {t_yolo*1000:.0f}ms")
    log.info(f"  캘리브레이션:    {t_calib*1000:.2f}ms")
    log.info(f"  그리드 탐색:     {t_grid*1000:.1f}ms")
    log.info(f"  합계 (명령 전):  {t_pipeline*1000:.0f}ms")

    # 그리드 범위 밖 경고 (가장 가까운 점이 150mm 이상 떨어져 있으면 정확도 보장 불가)
    GRID_MAX_DIST_MM = 150.0
    if dist * 1000 > GRID_MAX_DIST_MM:
        log.warning(
            f"\n  ⚠️  감지 위치가 그리드 범위 밖입니다! (XY거리={dist*1000:.0f}mm > {GRID_MAX_DIST_MM:.0f}mm)\n"
            f"     robot_xyz=({robot_xyz[0]:.3f}, {robot_xyz[1]:.3f})\n"
            f"     → 이 위치에 대한 접근 자세를 추가 수집해야 합니다.\n"
            f"     팔을 텔레오프로 이 위치 근처로 이동 후:\n"
            f"     uv run python -m robot.hybrid_arm_controller --side {args.side} --record --label new_point"
        )
        if not args.dry_run:
            ans = input("  그래도 이동? [y/N] ").strip().lower()
            if ans != "y":
                log.info("취소.")
                sys.exit(0)

    if args.log:
        Path("/tmp/detect_approach_last.json").write_text(
            json.dumps(run_info, indent=2, ensure_ascii=False)
        )
        log.info(f"  [로그] {LOG_PATH}  /tmp/detect_approach_last.json")

    if args.dry_run:
        log.info(f"\n[dry-run] 실제 이동 생략. --dry-run 제거하면 이동합니다.")
        return

    log.info(f"\n=== 팔 이동 (lift-offset={args.lift_offset}°) ===")
    t0 = time.perf_counter()
    _execute_goto(args.side, nearest,
                  duration_override=args.duration,
                  lift_offset_deg=args.lift_offset,
                  via_home=False)
    t_move = time.perf_counter() - t0
    t_total_all = time.perf_counter() - t_total
    log.info(f"\n=== 전체 타이밍 ===")
    log.info(f"  프레임 취득:     {t_grab*1000:.0f}ms")
    log.info(f"  YOLO 추론:       {t_yolo*1000:.0f}ms")
    log.info(f"  캘리브레이션:    {t_calib*1000:.2f}ms")
    log.info(f"  그리드 탐색:     {t_grid*1000:.1f}ms")
    log.info(f"  팔 이동:         {t_move*1000:.0f}ms")
    log.info(f"  총합:            {t_total_all*1000:.0f}ms")


if __name__ == "__main__":
    main()
