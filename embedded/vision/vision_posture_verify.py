"""D405 + YOLOv8 pose 연결 — 거북목 수치 검증 스크립트.

자세 판정 파이프라인은 `vision.posture.engine.PostureEngine`에 캡슐화되어
있다. 이 스크립트는:
    - 키보드 조작 (b=캘리, 숫자=라벨, s=스냅, r=리셋, q=종료)
    - CSV로 프레임 수치 저장 (ground-truth 수집용)
    - 실시간 오버레이 표시

역할만 수행하는 얇은 CLI.

실행
----
    python -m vision.vision_posture_verify                 # 시각화만
    python -m vision.vision_posture_verify --save          # CSV 자동 저장
    python -m vision.vision_posture_verify --user alice --save
"""

from __future__ import annotations

import argparse
import csv
import time
from typing import Any

import cv2

from vision.posture.classifier import pitch_abs_status
from vision.posture.engine import PostureEngine
from vision.posture.overlay import COLOR_ALERT, COLOR_LABEL, draw_overlay
from vision.posture.thresholds import (
    BASELINE_DURATION_SEC,
    CVA_MP_DELTA_TURTLE,
    CVA_MP_DELTA_WARN,
    CVA_THRESHOLD_DEG,
    CVA_WARN_DEG,
    DISTANCE_INVALID_DELTA_Z_M,
    DISTANCE_INVALID_MAX_Z_M,
    LEAN_THRESHOLD_DEG,
    PITCH_DELTA_TURTLE,
    PITCH_DELTA_WARN,
    PITCH_THRESHOLD_DEG,
    PITCH_WARN_DEG,
    VIRTUAL_HIP_OFFSET_M,
    YAW_GATE_DEG,
    YAW_GATE_DIST_RATIO,
)
from vision.posture.types import PostureResult
from vision.vision_D405_camera import D405Camera


# 키 → 라벨 매핑
_LABEL_MAP = {
    ord("1"): "normal_1", ord("2"): "normal_2", ord("3"): "normal_3",
    ord("4"): "normal_4", ord("5"): "normal_5",
    ord("6"): "turtle_1", ord("7"): "turtle_2", ord("8"): "turtle_3",
    ord("9"): "turtle_4", ord("0"): "turtle_5",
}

_CSV_HEADER = [
    "timestamp", "user", "pose_label",
    "shoulder_z_m", "head_z_m",
    "forward_offset_m", "depth_valid",
    "hole_shoulder", "hole_head",
    "cva_left_deg", "cva_right_deg", "cva_mean_deg", "cva_status",
    "cva_mp_left_deg", "cva_mp_right_deg", "cva_mp_mean_deg", "cva_mp_status",
    "pitch_deg", "yaw_deg", "roll_deg",
    "baseline_pitch_deg", "baseline_cva_mp_deg",
    "delta_pitch_deg", "delta_cva_mp_deg",
    "shoulder_3d_x_mm", "shoulder_3d_y_mm", "shoulder_3d_z_mm",
    "lean_deg",
    "main_status",
    "ground_truth",
]


def _fmt(value: Any, spec: str = "") -> str:
    """None이면 "", 아니면 format 적용. `bool`이나 0.0 은 그대로 기록."""
    if value is None:
        return ""
    if spec:
        return format(value, spec)
    return str(value)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="yolov8n-pose.pt")
    parser.add_argument("--save", action="store_true",
                        help="CSV 저장 (기본: 팀원별 자동 파일명)")
    parser.add_argument("--user", default="unknown",
                        help="측정 대상자 이름 (alice, bob, ...)")
    parser.add_argument("--out", default=None,
                        help="CSV 출력 경로. 미지정 시 posture_<user>_<timestamp>.csv")
    args = parser.parse_args()
    if args.save and args.out is None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        args.out = f"posture_{args.user}_{stamp}.csv"
    return args


def _print_banner(user: str) -> None:
    print("=" * 60)
    print(f"거북목 검증/데이터 수집 — user={user}")
    print("  [MAIN]   baseline 캘리브레이션 후 delta 기반 판정")
    print(f"           delta 임계값: pitch +{PITCH_DELTA_WARN:.0f}/{PITCH_DELTA_TURTLE:.0f}°, "
          f"cva_mp +{CVA_MP_DELTA_WARN:.0f}/{CVA_MP_DELTA_TURTLE:.0f}°")
    print(f"  [fallback] 절대 임계값: pitch {PITCH_WARN_DEG:.0f}/{PITCH_THRESHOLD_DEG:.0f}°, "
          f"cva_mp {CVA_WARN_DEG:.0f}/{CVA_THRESHOLD_DEG:.0f}°")
    print(f"  [LEAN]   lean ≥ {LEAN_THRESHOLD_DEG:.0f}° 면 거북목 판정 보류 (POSTURE_LEAN). "
          f"가상 hip 어깨 −{VIRTUAL_HIP_OFFSET_M*100:.0f}cm")
    print(f"  [YAW]    head/shoulder yaw delta ≥ {YAW_GATE_DEG:.0f}° 또는 어깨 폭 < baseline×{YAW_GATE_DIST_RATIO:.2f} → "
          f"YAW_INVALID (lean·거북목 모두 보류)")
    print(f"  [DIST]   어깨 z > {DISTANCE_INVALID_MAX_Z_M:.2f}m 또는 baseline +{DISTANCE_INVALID_DELTA_Z_M*100:.0f}cm 멀어지면 "
          f"전체 invalid (DISTANCE_INVALID)")
    print("-" * 60)
    print("  [캘리브레이션]")
    print(f"    b : {BASELINE_DURATION_SEC:.0f}초간 바른 자세 샘플링 → 개인 baseline 설정")
    print("  [라벨 키 — 지정 후 프레임마다 자동 기록]")
    print("    1~5 : normal_1 ~ normal_5   (정상 자세 5종)")
    print("    6~9,0 : turtle_1 ~ turtle_5 (거북목 자세 5종)")
    print("    r   : 라벨 리셋 (unlabeled)")
    print("  [기타]")
    print("    s : 현재 수치 스냅샷")
    print("    q : 종료")
    print("=" * 60)


def _write_csv_row(
    writer,
    args: argparse.Namespace,
    pose_label: str,
    t_now: float,
    result: PostureResult,
    gt_bool: bool,
    calibrator,
) -> None:
    """한 프레임 → CSV 한 행 (30 컬럼). result의 엔진 판정 그대로 기록."""
    metrics = result.forward_offset_metrics
    cva_m   = result.cva_depth_metrics
    cva_mp  = result.cva_mp_metrics
    s3d     = result.shoulder_3d_mm
    sx, sy, sz = (s3d[0], s3d[1], s3d[2]) if s3d is not None else (None, None, None)

    writer.writerow([
        f"{t_now:.3f}",
        args.user,
        pose_label,
        _fmt(metrics["shoulder_z"], ".4f"),
        _fmt(metrics["head_z"], ".4f"),
        _fmt(metrics["forward_offset"], ".4f"),
        metrics["depth_valid"],
        metrics["hole_shoulder"],
        metrics["hole_head"],
        _fmt(cva_m["cva_left_deg"],  ".2f"),
        _fmt(cva_m["cva_right_deg"], ".2f"),
        _fmt(cva_m["cva_mean_deg"],  ".2f"),
        cva_m["status"],
        _fmt(cva_mp["cva_left_deg"],  ".2f"),
        _fmt(cva_mp["cva_right_deg"], ".2f"),
        _fmt(cva_mp["cva_mean_deg"],  ".2f"),
        cva_mp["status"],
        _fmt(result.pitch_deg,     ".2f"),
        _fmt(result.head_yaw_deg,  ".2f"),
        _fmt(result.head_roll_deg, ".2f"),
        _fmt(calibrator.baseline_pitch,  ".2f"),
        _fmt(calibrator.baseline_cva_mp, ".2f"),
        _fmt(result.delta_pitch, ".2f"),
        _fmt(result.delta_cva,   ".2f"),
        _fmt(sx, ".1f"),
        _fmt(sy, ".1f"),
        _fmt(sz, ".1f"),
        _fmt(result.lean_deg, ".2f"),
        result.main_status,
        "turtle" if gt_bool else "normal",
    ])


def _print_snapshot(
    args: argparse.Namespace,
    pose_label: str | None,
    result: PostureResult,
    calibrator,
) -> None:
    """'s' 키 스냅샷 — 현재 수치를 한 줄 요약 print."""
    metrics = result.forward_offset_metrics
    cva_m   = result.cva_depth_metrics
    cva_mp  = result.cva_mp_metrics

    p_cur = result.pitch_deg
    p_status = pitch_abs_status(p_cur)
    pitch_part = (
        f"pitch={p_cur:+.1f}° [{p_status}]" if p_cur is not None else "pitch=---"
    )
    cmp_mean = cva_mp["cva_mean_deg"]
    cva_mp_part = (
        f"cva_mp={cmp_mean:.1f}° [{cva_mp['status']}]" if cmp_mean is not None else "cva_mp=---"
    )
    cd_mean = cva_m["cva_mean_deg"]
    cva_depth_part = (
        f"cva_d={cd_mean:.1f}° [{cva_m['status']}]" if cd_mean is not None else "cva_d=---"
    )

    lean_part = (
        f"lean={result.lean_deg:.1f}°" if result.lean_deg is not None else "lean=---"
    )
    if result.yaw_gated:
        lean_part += " [YAW-GATED]"

    if calibrator.calibrated:
        base_part = (
            f"base(pitch={calibrator.baseline_pitch:.1f}°, "
            f"cva_mp={calibrator.baseline_cva_mp:.1f}°)"
        )
        d_p, d_c = result.delta_pitch, result.delta_cva
        delta_part = (
            f"delta(pitch={d_p:+.1f}°, cva_mp={d_c:+.1f}°)"
            if d_p is not None and d_c is not None else
            f"delta(pitch={d_p}, cva_mp={d_c})"
        )
    else:
        base_part = "base(미설정)"
        delta_part = ""

    offset_part = (
        f"offset={metrics['forward_offset']*100:+.2f}cm"
        if metrics["forward_offset"] is not None else "offset=---"
    )
    label_part = pose_label if pose_label else "unlabeled"

    print(
        f"[SNAP] user={args.user}  "
        f"MAIN={result.main_status.upper()} [{result.main_mode}]  "
        f"{base_part}  {delta_part}  | "
        f"{pitch_part}  {lean_part}  {cva_mp_part}  "
        f"[ref] {cva_depth_part}  {offset_part}  label={label_part}"
    )


def _log_calibration_done(calibrator) -> None:
    """baseline 샘플링 완료 순간에 한 번 찍는 로그."""
    anchor_str = (
        f"shoulder=({calibrator.baseline_shoulder_3d_mm[0]/1000:+.2f},"
        f"{calibrator.baseline_shoulder_3d_mm[1]/1000:+.2f},"
        f"{calibrator.baseline_shoulder_3d_mm[2]/1000:+.2f})m"
        if calibrator.baseline_shoulder_3d_mm is not None
        else f"shoulder_px={calibrator.baseline_shoulder_px}"
    )
    print(
        f"[CALIBRATION] baseline 설정 완료 — "
        f"pitch={calibrator.baseline_pitch:.1f}°  "
        f"cva_mp={calibrator.baseline_cva_mp:.1f}°  "
        f"{anchor_str}"
    )


def main() -> None:
    args = _parse_args()

    cam = D405Camera(width=1280, height=720, fps=30)
    engine = PostureEngine(cam, model_path=args.model, pose_conf=0.4)
    calibrator = engine.calibrator

    csv_file = None
    csv_writer = None
    if args.save:
        csv_file = open(args.out, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow(_CSV_HEADER)
        print(f"CSV 저장 시작: {args.out}")

    cam.start()
    _print_banner(args.user)

    pose_label: str | None = None
    sample_counts: dict[str, int] = {}
    fps = 0.0
    t_prev = time.monotonic()
    last_result: PostureResult | None = None

    try:
        while True:
            frame = cam.read()
            if frame is None:
                continue

            t_now = time.monotonic()
            fps = 0.9 * fps + 0.1 * (1.0 / max(t_now - t_prev, 1e-6))
            t_prev = t_now

            result = engine.process(frame, t_now)

            if result is not None:
                last_result = result
                if result.calibration_just_completed:
                    _log_calibration_done(calibrator)

                gt_bool: bool | None = None
                if pose_label:
                    gt_bool = pose_label.startswith("turtle")

                vis = draw_overlay(frame.color, result, calibrator, gt_bool, fps)

                # 라벨 / user / 샘플 수 표시
                h_vis = vis.shape[0]
                label_disp = pose_label if pose_label else "unlabeled"
                count = sample_counts.get(f"{args.user}/{label_disp}", 0) if pose_label else 0
                cv2.putText(
                    vis,
                    f"user={args.user}  label={label_disp}  n={count}",
                    (10, h_vis - 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, COLOR_LABEL, 2,
                )

                # CSV 기록 (라벨 있을 때만)
                if csv_writer and pose_label is not None:
                    _write_csv_row(
                        csv_writer, args, pose_label, t_now, result,
                        bool(gt_bool), calibrator,
                    )
                    key_ = f"{args.user}/{pose_label}"
                    sample_counts[key_] = sample_counts.get(key_, 0) + 1
            else:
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
            elif key == ord("b"):
                engine.start_calibration(time.monotonic())
                print(f"[CALIBRATION] 시작 — {BASELINE_DURATION_SEC:.0f}초간 바른 자세 유지")
            elif key in _LABEL_MAP:
                pose_label = _LABEL_MAP[key]
                print(f"[LABEL] → {pose_label}  (user={args.user})")
            elif key == ord("r"):
                pose_label = None
                print("[LABEL] → 리셋 (unlabeled)")
            elif key == ord("s") and last_result is not None:
                _print_snapshot(args, pose_label, last_result, calibrator)

    finally:
        cam.stop()
        engine.close()
        if csv_file:
            csv_file.close()
            print(f"CSV 저장 완료: {args.out}")
            print("라벨별 수집 샘플 수:")
            for k, v in sorted(sample_counts.items()):
                print(f"  {k}: {v}")
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
