"""D405 + YOLOv8 pose 연결 — 거북목 수치 검증 스크립트.

목적
----
- 실제로 앉아서 정자세 / 거북목 자세를 취하며
  `shoulder_z - head_z` 수치가 얼마나 나오는지 직접 확인
- 2.5cm(0.025m) 임계값이 현실적인지 물리치료 기준으로 검증
- depth hole 빈도 / 유효 범위 파악

실행
----
    python posture_verify.py
    python posture_verify.py --save  # CSV 자동 저장 (ground truth 수집용)

조작
----
    n : 누르는 동안 → "정상" 라벨
    t : 누르는 동안 → "거북목" 라벨
    r : 라벨 리셋 (unlabeled)
    s : 현재 수치 스냅샷 터미널 출력
    q : 종료
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import cv2
import numpy as np

from vision.vision_D405_camera import D405Camera
from vision.vision_pose import PoseDetector, PoseLandmarks


# ── 시각화 색상 ────────────────────────────────────────────────────────
COLOR_OK      = (0, 255, 0)    # 정상 (초록)
COLOR_WARN    = (0, 165, 255)  # 경계 (주황)
COLOR_ALERT   = (0, 0, 255)    # 거북목 (빨강)
COLOR_HOLE    = (128, 128, 128) # depth hole (회색)
COLOR_TEXT    = (255, 255, 255)
COLOR_LABEL   = (0, 200, 255)  # ground truth 라벨 (노랑)


# ── 임계값 (계획서 v2 기준) ────────────────────────────────────────────
THRESHOLD_M   = 0.025   # 2.5cm — 거북목 판정 기준
WARN_M        = 0.015   # 1.5cm — 경계 구간


def compute_forward_offset(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> dict:
    """어깨 중점 Z - 코 Z = forward_offset(m) 계산.

    Returns
    -------
    dict with keys:
        shoulder_z, head_z, forward_offset, depth_valid, hole_shoulder, hole_head
    """
    ls, rs, nose = pose.left_shoulder, pose.right_shoulder, pose.nose

    result = {
        "shoulder_z": None,
        "head_z": None,
        "forward_offset": None,
        "depth_valid": False,
        "hole_shoulder": False,
        "hole_head": False,
    }

    # 어깨 중점 depth 샘플링
    if ls and rs:
        mid_u = int((ls.x + rs.x) / 2)
        mid_v = int((ls.y + rs.y) / 2)
        s_depth = cam.sample_depth(frame, mid_u, mid_v, window=7)
        if s_depth is None:
            result["hole_shoulder"] = True
        else:
            result["shoulder_z"] = s_depth

    # 코 depth 샘플링
    if nose:
        h_depth = cam.sample_depth(frame, int(nose.x), int(nose.y), window=5)
        if h_depth is None:
            result["hole_head"] = True
        else:
            result["head_z"] = h_depth

    # forward_offset 계산
    if result["shoulder_z"] is not None and result["head_z"] is not None:
        offset = result["shoulder_z"] - result["head_z"]
        result["forward_offset"] = offset
        # 두 값 모두 유효 범위인지 체크
        result["depth_valid"] = (
            cam.is_depth_valid(result["shoulder_z"])
            and cam.is_depth_valid(result["head_z"])
        )

    return result


def draw_overlay(
    image: np.ndarray,
    pose: PoseLandmarks,
    metrics: dict,
    ground_truth: bool | None,
    fps: float,
) -> np.ndarray:
    """화면에 keypoint, 수치, 상태 오버레이."""
    vis = image.copy()
    h, w = vis.shape[:2]

    # ── keypoint 그리기 ──
    pts = [pose.nose, pose.left_ear, pose.right_ear,
           pose.left_shoulder, pose.right_shoulder]
    for p in pts:
        if p:
            cv2.circle(vis, (int(p.x), int(p.y)), 5, COLOR_OK, -1)

    # 어깨 라인
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if ls and rs:
        cv2.line(vis, (int(ls.x), int(ls.y)), (int(rs.x), int(rs.y)),
                 (0, 200, 255), 2)
        mid = (int((ls.x + rs.x) / 2), int((ls.y + rs.y) / 2))
        cv2.circle(vis, mid, 6, (0, 200, 255), -1)
        # 코-어깨중점 라인
        if pose.nose:
            cv2.line(vis, (int(pose.nose.x), int(pose.nose.y)), mid,
                     (255, 200, 0), 2)

    # ── 수치 패널 ──
    offset = metrics["forward_offset"]

    if offset is None:
        # depth hole 또는 keypoint 미검출
        if metrics["hole_shoulder"] or metrics["hole_head"]:
            status_text = "DEPTH HOLE"
            status_color = COLOR_HOLE
        else:
            status_text = "KEYPOINT MISSING"
            status_color = COLOR_HOLE
        offset_text = "offset = ---"
    elif not metrics["depth_valid"]:
        status_text = "RANGE OUT"
        status_color = COLOR_WARN
        offset_text = f"offset = {offset*100:+.1f} cm  [범위 밖]"
    elif offset >= THRESHOLD_M:
        status_text = "TURTLE NECK"
        status_color = COLOR_ALERT
        offset_text = f"offset = {offset*100:+.1f} cm  > {THRESHOLD_M*100:.1f}cm"
    elif offset >= WARN_M:
        status_text = "WARNING"
        status_color = COLOR_WARN
        offset_text = f"offset = {offset*100:+.1f} cm"
    else:
        status_text = "NORMAL"
        status_color = COLOR_OK
        offset_text = f"offset = {offset*100:+.1f} cm"

    # 상태 박스
    cv2.rectangle(vis, (0, 0), (w, 80), (0, 0, 0), -1)
    cv2.putText(vis, status_text, (10, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, status_color, 2)
    cv2.putText(vis, offset_text, (10, 68),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, COLOR_TEXT, 1)

    # depth 세부 수치
    sz = metrics["shoulder_z"]
    hz = metrics["head_z"]
    detail = (
        f"shoulder_z={sz*100:.1f}cm  head_z={hz*100:.1f}cm"
        if sz and hz else
        f"shoulder_z={'HOLE' if metrics['hole_shoulder'] else f'{sz*100:.1f}cm' if sz else '---'}"
        f"  head_z={'HOLE' if metrics['hole_head'] else f'{hz*100:.1f}cm' if hz else '---'}"
    )
    cv2.putText(vis, detail, (10, h - 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)

    # ground truth 라벨
    if ground_truth is not None:
        gt_text = "LABEL: 거북목" if ground_truth else "LABEL: 정상"
        cv2.putText(vis, gt_text, (10, h - 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, COLOR_LABEL, 2)

    # FPS + 조작 안내
    cv2.putText(vis, f"FPS:{fps:.1f}  n=정상누르는동안  t=거북목누르는동안  r=리셋  s=스냅샷  q=종료",
                (10, h - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (150, 150, 150), 1)

    # 임계값 기준선 표시 (수직 게이지)
    if offset is not None and metrics["depth_valid"]:
        _draw_gauge(vis, offset, x=w - 40, y_top=90, y_bot=h - 70)

    return vis


def _draw_gauge(
    image: np.ndarray,
    offset_m: float,
    x: int,
    y_top: int,
    y_bot: int,
) -> None:
    """오른쪽에 수직 게이지로 offset 시각화."""
    gauge_h = y_bot - y_top
    max_m = 0.08  # 8cm 기준 풀스케일

    # 배경
    cv2.rectangle(image, (x - 10, y_top), (x + 10, y_bot), (50, 50, 50), -1)

    # 현재값 바
    fill = min(abs(offset_m) / max_m, 1.0)
    fill_h = int(gauge_h * fill)
    color = COLOR_ALERT if offset_m >= THRESHOLD_M else (
        COLOR_WARN if offset_m >= WARN_M else COLOR_OK
    )
    cv2.rectangle(image,
                  (x - 8, y_bot - fill_h),
                  (x + 8, y_bot),
                  color, -1)

    # 임계값 선 (2.5cm)
    thresh_y = y_bot - int(gauge_h * THRESHOLD_M / max_m)
    cv2.line(image, (x - 12, thresh_y), (x + 12, thresh_y), COLOR_ALERT, 1)
    cv2.putText(image, "2.5", (x - 9, thresh_y - 3),
                cv2.FONT_HERSHEY_SIMPLEX, 0.35, COLOR_ALERT, 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="yolov8n-pose.pt")
    parser.add_argument("--save", action="store_true",
                        help="CSV 저장 (ground truth 수집용)")
    parser.add_argument("--out", default="posture_verify_log.csv")
    args = parser.parse_args()

    cam = D405Camera(width=1280, height=720, fps=30)
    detector = PoseDetector(model_path=args.model, conf=0.4)

    csv_file = None
    csv_writer = None
    if args.save:
        csv_file = open(args.out, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow([
            "timestamp", "shoulder_z_m", "head_z_m",
            "forward_offset_m", "depth_valid",
            "hole_shoulder", "hole_head", "ground_truth"
        ])
        print(f"CSV 저장 시작: {args.out}")

    cam.start()
    print("=" * 55)
    print("거북목 검증 스크립트 시작")
    print(f"  임계값: {THRESHOLD_M*100:.1f}cm (shoulder_z - head_z)")
    print("  n: 누르는 동안 → 정상 라벨")
    print("  t: 누르는 동안 → 거북목 라벨")
    print("  r: 라벨 리셋 (unlabeled)")
    print("  s: 현재 수치 터미널 스냅샷")
    print("  q: 종료")
    print("=" * 55)

    ground_truth: bool | None = None
    fps = 0.0
    t_prev = time.monotonic()

    try:
        while True:
            frame = cam.read()
            if frame is None:
                continue

            t_now = time.monotonic()
            fps = 0.9 * fps + 0.1 * (1.0 / max(t_now - t_prev, 1e-6))
            t_prev = t_now

            pose = detector.detect(frame.color)

            if pose is not None:
                metrics = compute_forward_offset(cam, frame, pose)
                vis = draw_overlay(frame.color, pose, metrics, ground_truth, fps)

                # CSV 기록
                if csv_writer:
                    csv_writer.writerow([
                        f"{t_now:.3f}",
                        f"{metrics['shoulder_z']:.4f}" if metrics["shoulder_z"] else "",
                        f"{metrics['head_z']:.4f}" if metrics["head_z"] else "",
                        f"{metrics['forward_offset']:.4f}" if metrics["forward_offset"] else "",
                        metrics["depth_valid"],
                        metrics["hole_shoulder"],
                        metrics["hole_head"],
                        "" if ground_truth is None else ("turtle" if ground_truth else "normal"),
                    ])
            else:
                # pose 미검출
                vis = frame.color.copy()
                cv2.putText(vis, "POSE NOT DETECTED", (20, 50),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, COLOR_ALERT, 2)

            # depth colormap 우측 소형 표시
            h, w = vis.shape[:2]
            depth_small = cv2.resize(frame.depth_colormap, (w // 4, h // 4))
            vis[h - h//4:h, w - w//4:w] = depth_small

            cv2.imshow("Posture Verify — D405", vis)

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break

            elif key == ord("n"):
                ground_truth = False
                print("[LABEL] → 정상")

            elif key == ord("t"):
                ground_truth = True
                print("[LABEL] → 거북목")

            elif key == ord("r"):
                ground_truth = None
                print("[LABEL] → 리셋 (unlabeled)")

            elif key == ord("s"):
                # 스냅샷 출력
                if pose and metrics["forward_offset"] is not None:
                    print(
                        f"[SNAP] "
                        f"shoulder_z={metrics['shoulder_z']*100:.1f}cm  "
                        f"head_z={metrics['head_z']*100:.1f}cm  "
                        f"offset={metrics['forward_offset']*100:+.2f}cm  "
                        f"valid={metrics['depth_valid']}  "
                        f"label={'거북목' if ground_truth else '정상' if ground_truth is not None else 'unlabeled'}"
                    )
                else:
                    print("[SNAP] 유효한 수치 없음 (hole or keypoint 미검출)")

    finally:
        cam.stop()
        if csv_file:
            csv_file.close()
            print(f"CSV 저장 완료: {args.out}")
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()