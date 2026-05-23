#!/usr/bin/env python3
"""Step 1 검증: 탑캠 원본에서 YOLO + 동일 프레임 ROI crop 독립 동작 확인.

결과:
  /tmp/step1_original.png   - 원본 + YOLO bbox
  /tmp/step1_roi_center.png - ROI center crop 결과 (640x480)
  /tmp/step1_roi_right.png  - ROI half-right (오른팔용, 640x480)
  /tmp/step1_roi_left.png   - ROI half-left (왼팔용, 640x480)

사용:
    uv run python scripts/lerobot/runtime/step1_verify_yolo_roi.py
    uv run python scripts/lerobot/runtime/step1_verify_yolo_roi.py --class-id 64
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
RUNTIME_DIR = Path(__file__).resolve().parent
LIB_DIR = RUNTIME_DIR.parent / "lib"
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(LIB_DIR))

import cv2
import numpy as np


def _rss_mb() -> float:
    try:
        return int(Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0]) / 1024
    except Exception:
        return 0.0


def _grab_frame() -> np.ndarray | None:
    from vision.network_camera_client import NetworkCameraClient
    client = NetworkCameraClient("top", host="localhost", port=8001)
    client.start()
    frame = client.read_new(timeout_s=5.0)
    client.stop()
    return frame


def _run_yolo(frame: np.ndarray, class_id: int, conf: float, model_name: str):
    from ultralytics import YOLO
    model = YOLO(model_name)
    results = model(frame, conf=conf, verbose=False)
    vis = frame.copy()
    detections = []
    if results and results[0].boxes is not None:
        for box in results[0].boxes:
            cls = int(box.cls[0])
            c = float(box.conf[0])
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            is_target = (cls == class_id)
            color = (0, 255, 0) if is_target else (180, 180, 180)
            thick = 2 if is_target else 1
            cv2.rectangle(vis, (x1, y1), (x2, y2), color, thick)
            label = f"{model.names[cls]} {c:.2f}"
            cv2.putText(vis, label, (x1, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)
            if is_target:
                cv2.circle(vis, (cx, cy), 7, (0, 0, 255), -1)
                detections.append({"cls": cls, "conf": c, "cx": cx, "cy": cy,
                                   "bbox": (x1, y1, x2, y2)})
    return vis, detections


def _apply_roi_center(frame: np.ndarray) -> np.ndarray:
    from roi_preprocess import crop_resize_bgr_hwc_uint8
    return crop_resize_bgr_hwc_uint8(frame)


def _apply_roi_half(frame: np.ndarray, side: str) -> np.ndarray:
    # 계획서 HALF_ROI 그대로 (apply_roi_patch.py와 동일 값)
    from apply_roi_patch import _half_crop_rotate_letterbox
    return _half_crop_rotate_letterbox(frame, side)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--class-id", type=int, default=64, help="COCO class (64=mouse)")
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--model", default="yolov8n.pt")
    args = parser.parse_args()

    print("=== Step 1: YOLO + ROI 동시 동작 검증 ===\n")

    # ── 1. 탑캠 프레임 취득 ───────────────────────────────────────────────
    print("[1] 탑캠 프레임 취득 중...")
    t0 = time.perf_counter()
    frame = _grab_frame()
    if frame is None:
        print("  [FAIL] 프레임 수신 실패 — camera_daemon / NetworkCameraServer 확인 필요")
        sys.exit(1)
    print(f"  OK  shape={frame.shape} dtype={frame.dtype}  ({(time.perf_counter()-t0)*1000:.0f}ms)")

    # ── 2. YOLO — 원본 이미지 ─────────────────────────────────────────────
    print(f"\n[2] YOLO (원본 {frame.shape[1]}×{frame.shape[0]}, class={args.class_id}, conf={args.conf})")
    rss_before = _rss_mb()
    t0 = time.perf_counter()
    yolo_vis, detections = _run_yolo(frame, args.class_id, args.conf, args.model)
    yolo_ms = (time.perf_counter() - t0) * 1000
    rss_after = _rss_mb()
    cv2.imwrite("/tmp/step1_original.png", yolo_vis)
    print(f"  OK  감지={len(detections)}개  시간={yolo_ms:.0f}ms  "
          f"RSS {rss_before:.0f}→{rss_after:.0f} MB (+{rss_after-rss_before:.0f} MB)")
    print(f"  저장: /tmp/step1_original.png")
    for d in detections:
        print(f"    cls={d['cls']} conf={d['conf']:.2f} center=({d['cx']},{d['cy']})")

    # ── 3. ROI center crop (양팔 공용) ────────────────────────────────────
    print(f"\n[3] ROI center crop (80,80,480,360 → 640×480)")
    t0 = time.perf_counter()
    roi_center = _apply_roi_center(frame)
    roi_ms = (time.perf_counter() - t0) * 1000
    cv2.imwrite("/tmp/step1_roi_center.png", roi_center)
    print(f"  OK  출력={roi_center.shape}  {roi_ms:.1f}ms  저장: /tmp/step1_roi_center.png")

    # ── 4. ROI half-right (사용자 오른팔) ────────────────────────────────
    print(f"\n[4] ROI half-right (오른팔: x=80,w=240 + 90°CCW + letterbox → 640×480)")
    t0 = time.perf_counter()
    roi_right = _apply_roi_half(frame, "right")
    roi_ms = (time.perf_counter() - t0) * 1000
    cv2.imwrite("/tmp/step1_roi_right.png", roi_right)
    print(f"  OK  출력={roi_right.shape}  {roi_ms:.1f}ms  저장: /tmp/step1_roi_right.png")

    # ── 5. ROI half-left (사용자 왼팔) ───────────────────────────────────
    print(f"\n[5] ROI half-left (왼팔: x=320,w=240 + 90°CW + letterbox → 640×480)")
    t0 = time.perf_counter()
    roi_left = _apply_roi_half(frame, "left")
    roi_ms = (time.perf_counter() - t0) * 1000
    cv2.imwrite("/tmp/step1_roi_left.png", roi_left)
    print(f"  OK  출력={roi_left.shape}  {roi_ms:.1f}ms  저장: /tmp/step1_roi_left.png")

    # ── 6. 메모리 요약 ────────────────────────────────────────────────────
    rss_final = _rss_mb()
    print(f"\n=== 메모리 요약 ===")
    print(f"  시작 RSS:      {rss_before:.0f} MB")
    print(f"  YOLO 로드 후:  {rss_after:.0f} MB")
    print(f"  최종 RSS:      {rss_final:.0f} MB")

    # ── 7. 종합 판정 ─────────────────────────────────────────────────────
    print(f"\n=== 판정 ===")
    ok_shape_center = roi_center.shape == (480, 640, 3)
    ok_shape_right  = roi_right.shape  == (480, 640, 3)
    ok_shape_left   = roi_left.shape   == (480, 640, 3)
    print(f"  [{'PASS' if ok_shape_center else 'FAIL'}] roi_center shape {roi_center.shape}")
    print(f"  [{'PASS' if ok_shape_right  else 'FAIL'}] roi_half-right shape {roi_right.shape}")
    print(f"  [{'PASS' if ok_shape_left   else 'FAIL'}] roi_half-left  shape {roi_left.shape}")
    print(f"  [INFO] YOLO yolov8n RSS +{rss_after-rss_before:.0f} MB")
    print(f"  [INFO] 결과 이미지 4장 → /tmp/step1_*.png")

    if all([ok_shape_center, ok_shape_right, ok_shape_left]):
        print("\n✅ Step 1 PASS — YOLO+ROI 독립 동작 확인 완료")
    else:
        print("\n❌ Step 1 FAIL")
        sys.exit(1)


if __name__ == "__main__":
    main()
