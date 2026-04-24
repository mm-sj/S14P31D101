"""PostureResult → OpenCV BGR 이미지 오버레이.

판정 로직은 포함하지 않는다 — 이미 engine.process()에서 계산된 값
(main_status, yaw_gated, lean_deg 등)을 PostureResult 에서 읽어 그릴 뿐.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from vision.posture.calibrator import BaselineCalibrator
from vision.posture.classifier import pitch_abs_status
from vision.posture.thresholds import (
    LEAN_THRESHOLD_DEG,
    LEAN_WARN_DEG,
    THRESHOLD_M,
    WARN_M,
)
from vision.posture.types import PostureResult
from vision.vision_utils import put_korean


# ── 시각화 색상 ────────────────────────────────────────────────────────
COLOR_OK      = (0, 255, 0)      # 정상 (초록)
COLOR_WARN    = (0, 165, 255)    # 경계 (주황)
COLOR_ALERT   = (0, 0, 255)      # 거북목 (빨강)
COLOR_HOLE    = (128, 128, 128)  # depth hole (회색)
COLOR_TEXT    = (255, 255, 255)
COLOR_LABEL   = (0, 200, 255)    # ground truth 라벨 (노랑)
COLOR_LEAN    = (255, 255, 0)    # 시안 — trunk lean (BGR)
COLOR_INVALID = (100, 100, 100)  # 회색 — 거리 한계 측정 보류 (BGR)
COLOR_YAW     = (200, 0, 200)    # 자홍 — 회전 게이팅 (BGR)

_MAIN_COLOR = {
    "normal":           COLOR_OK,
    "warning":          COLOR_WARN,
    "turtle_neck":      COLOR_ALERT,
    "posture_lean":     COLOR_LEAN,
    "yaw_invalid":      COLOR_YAW,
    "distance_invalid": COLOR_INVALID,
}


def draw_overlay(
    image: np.ndarray,
    result: PostureResult,
    calibrator: BaselineCalibrator,
    ground_truth: bool | None,
    fps: float,
) -> np.ndarray:
    """화면에 keypoint, 수치, 상태 오버레이. 판정 로직은 result를 신뢰."""
    vis = image.copy()
    h, w = vis.shape[:2]

    pose           = result.pose
    face_metrics   = result.face_metrics
    metrics        = result.forward_offset_metrics
    cva_metrics    = result.cva_depth_metrics
    cva_mp_metrics = result.cva_mp_metrics
    pitch          = result.pitch_deg
    pitch_status   = pitch_abs_status(pitch)
    main_color     = _MAIN_COLOR.get(result.main_status, COLOR_HOLE)

    # ── FaceMesh 468 landmark 점 (색상 = MAIN 상태) ─────────────────
    if face_metrics is not None and face_metrics.landmarks_px is not None:
        for (fx, fy) in face_metrics.landmarks_px:
            cv2.circle(vis, (int(fx), int(fy)), 1, main_color, -1)

    # ── pose keypoint ───────────────────────────────────────────────
    for p in (pose.nose, pose.left_ear, pose.right_ear,
              pose.left_shoulder, pose.right_shoulder):
        if p:
            cv2.circle(vis, (int(p.x), int(p.y)), 5, COLOR_OK, -1)

    ls, rs = pose.left_shoulder, pose.right_shoulder
    if ls and rs:
        cv2.line(vis, (int(ls.x), int(ls.y)), (int(rs.x), int(rs.y)),
                 (0, 200, 255), 2)
        mid = (int((ls.x + rs.x) / 2), int((ls.y + rs.y) / 2))
        cv2.circle(vis, mid, 6, (0, 200, 255), -1)
        if pose.nose:
            cv2.line(vis, (int(pose.nose.x), int(pose.nose.y)), mid,
                     (255, 200, 0), 2)

    # ── offset 참고 텍스트 (MAIN 판정엔 안 쓰지만 게이지 근거로 유지) ──
    offset = metrics["forward_offset"]
    if offset is None:
        offset_text = "offset = ---"
    elif not metrics["depth_valid"]:
        offset_text = f"offset = {offset*100:+.1f} cm  [범위 밖]"
    elif offset >= THRESHOLD_M:
        offset_text = f"offset = {offset*100:+.1f} cm  > {THRESHOLD_M*100:.1f}cm"
    else:
        offset_text = f"offset = {offset*100:+.1f} cm"

    # ── CVA 텍스트 ─────────────────────────────────────────────────
    cva_mp_mean = cva_mp_metrics["cva_mean_deg"]
    cva_mp_text = (
        f"CVA(mp) = {cva_mp_mean:.1f}° [{cva_mp_metrics['status']}]"
        if cva_mp_mean is not None else "CVA(mp) = ---"
    )
    cva_mean = cva_metrics["cva_mean_deg"]
    cva_text = (
        f"CVA(depth) = {cva_mean:.1f}° [{cva_metrics['status']}]"
        if cva_mean is not None else "CVA(depth) = ---"
    )

    # ── pitch / lean 텍스트 ─────────────────────────────────────────
    pitch_text = (
        f"pitch={pitch:+.1f}° [{pitch_status}]" if pitch is not None else "pitch=---"
    )
    lean_deg = result.lean_deg
    if lean_deg is None:
        lean_text = "lean=---"
    else:
        lean_tag = "LEAN" if lean_deg >= LEAN_THRESHOLD_DEG else (
            "warn" if lean_deg >= LEAN_WARN_DEG else "ok"
        )
        if result.yaw_gated:
            lean_tag += "/YAW-GATED"
        lean_text = f"lean={lean_deg:.1f}° [{lean_tag}]"

    # ── baseline / delta 텍스트 ─────────────────────────────────────
    d_pitch, d_cva = result.delta_pitch, result.delta_cva
    if calibrator.calibrated:
        b_pitch = calibrator.baseline_pitch
        b_cva   = calibrator.baseline_cva_mp
        base_text = (
            f"baseline: pitch={b_pitch:+.1f}°  cva_mp={b_cva:.1f}°"
            if b_pitch is not None and b_cva is not None else
            f"baseline: pitch={b_pitch if b_pitch is not None else '---'}  "
            f"cva_mp={b_cva if b_cva is not None else '---'}"
        )
        delta_text = (
            f"delta: pitch={d_pitch:+.1f}°  cva_mp={d_cva:+.1f}°"
            if d_pitch is not None and d_cva is not None else
            f"delta: pitch={d_pitch if d_pitch is not None else '---'}  "
            f"cva_mp={d_cva if d_cva is not None else '---'}"
        )
    else:
        base_text = "baseline: (미설정 — 'b' 눌러 캘리브레이션)"
        delta_text = ""

    # ── 상태 박스: MAIN + baseline/delta + 개별 지표 ─────────────────
    cv2.rectangle(vis, (0, 0), (w, 200), (0, 0, 0), -1)
    cv2.putText(vis, f"MAIN: {result.main_status.upper()}  [{result.main_mode}]",
                (10, 38), cv2.FONT_HERSHEY_SIMPLEX, 1.0, main_color, 2)
    vis = put_korean(vis, base_text, (10, 50), color=(0, 220, 220), size=14)
    if delta_text:
        cv2.putText(vis, delta_text, (10, 84),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 220), 1)
    cv2.putText(vis, f"{pitch_text}  {lean_text}", (10, 108),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_TEXT, 1)
    cv2.putText(vis, cva_mp_text, (10, 128),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, COLOR_TEXT, 1)
    cv2.putText(vis, f"[ref] {cva_text}", (10, 148),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
    cv2.putText(vis, f"[ref] {offset_text}", (10, 166),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)
    if face_metrics and face_metrics.head_yaw_deg is not None:
        yr_text = (
            f"yaw={face_metrics.head_yaw_deg:+.1f}° "
            f"roll={face_metrics.head_roll_deg:+.1f}°"
        )
        cv2.putText(vis, yr_text, (10, 188),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (150, 150, 150), 1)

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
        vis = put_korean(vis, gt_text, (10, h - 48), color=COLOR_LABEL, size=20)

    # FPS + 조작 안내
    vis = put_korean(
        vis,
        f"FPS:{fps:.1f}  b=캘리브레이션  1~5=normal  6~9,0=turtle  r=리셋  s=스냅샷  q=종료",
        (10, h - 21), color=(180, 180, 180), size=13,
    )

    # 임계값 기준선 표시 (수직 게이지)
    if offset is not None and metrics["depth_valid"]:
        _draw_gauge(vis, offset, x=w - 40, y_top=90, y_bot=h - 70)

    # 캘리브레이션 중 오버레이
    if calibrator.calibrating:
        vis = _draw_calibration_overlay(vis, calibrator)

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

    cv2.rectangle(image, (x - 10, y_top), (x + 10, y_bot), (50, 50, 50), -1)

    fill = min(abs(offset_m) / max_m, 1.0)
    fill_h = int(gauge_h * fill)
    color = COLOR_ALERT if offset_m >= THRESHOLD_M else (
        COLOR_WARN if offset_m >= WARN_M else COLOR_OK
    )
    cv2.rectangle(image,
                  (x - 8, y_bot - fill_h),
                  (x + 8, y_bot),
                  color, -1)

    thresh_y = y_bot - int(gauge_h * THRESHOLD_M / max_m)
    cv2.line(image, (x - 12, thresh_y), (x + 12, thresh_y), COLOR_ALERT, 1)
    cv2.putText(image, "2.5", (x - 9, thresh_y - 3),
                cv2.FONT_HERSHEY_SIMPLEX, 0.35, COLOR_ALERT, 1)


def _draw_calibration_overlay(
    vis: np.ndarray,
    calibrator: BaselineCalibrator,
) -> np.ndarray:
    """샘플링 중 진행률 + 안내 문구 + 반투명 배경."""
    h, w = vis.shape[:2]
    now = time.monotonic()
    ratio = calibrator.progress(now)
    remaining = max(calibrator.duration * (1.0 - ratio), 0.0)

    overlay = vis.copy()
    cx, cy = w // 2, h // 2
    cv2.rectangle(overlay, (cx - 280, cy - 80), (cx + 280, cy + 80),
                  (0, 0, 0), -1)
    vis = cv2.addWeighted(overlay, 0.75, vis, 0.25, 0)

    vis = put_korean(vis, "CALIBRATING — 바른 자세 유지",
                     (cx - 260, cy - 54), color=(0, 255, 255), size=24)
    vis = put_korean(vis, f"{remaining:.1f}s 남음",
                     (cx - 60, cy - 18), color=(255, 255, 255), size=26)
    bar_w = 500
    filled = int(bar_w * ratio)
    cv2.rectangle(vis, (cx - bar_w // 2, cy + 40),
                  (cx - bar_w // 2 + bar_w, cy + 60), (80, 80, 80), 2)
    cv2.rectangle(vis, (cx - bar_w // 2, cy + 40),
                  (cx - bar_w // 2 + filled, cy + 60), (0, 255, 255), -1)
    return vis
