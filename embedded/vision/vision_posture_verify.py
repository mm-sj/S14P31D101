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

import cv2

from vision.posture.classifier import (
    base_status,
    pitch_abs_status,
    resolve_main_status,
)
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
    LEAN_WARN_DEG,
    PITCH_DELTA_TURTLE,
    PITCH_DELTA_WARN,
    PITCH_THRESHOLD_DEG,
    PITCH_WARN_DEG,
    THRESHOLD_M,
    VIRTUAL_HIP_OFFSET_M,
    WARN_M,
    YAW_GATE_DEG,
    YAW_GATE_DIST_RATIO,
)
from vision.vision_D405_camera import D405Camera



def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="yolov8n-pose.pt")
    parser.add_argument("--save", action="store_true",
                        help="CSV 저장 (기본: 팀원별 자동 파일명)")
    parser.add_argument("--user", default="unknown",
                        help="측정 대상자 이름 (alice, bob, ...)")
    parser.add_argument("--out", default=None,
                        help="CSV 출력 경로. 미지정 시 posture_<user>_<timestamp>.csv")
    args = parser.parse_args()

    # 파일명 자동 생성: posture_<user>_YYYYMMDD_HHMMSS.csv
    if args.save and args.out is None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        args.out = f"posture_{args.user}_{stamp}.csv"

    cam = D405Camera(width=1280, height=720, fps=30)
    engine = PostureEngine(cam, model_path=args.model, pose_conf=0.4)
    calibrator = engine.calibrator  # 기존 코드 하위호환

    csv_file = None
    csv_writer = None
    if args.save:
        csv_file = open(args.out, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow([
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
        ])
        print(f"CSV 저장 시작: {args.out}")

    cam.start()
    print("=" * 60)
    print(f"거북목 검증/데이터 수집 — user={args.user}")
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

    # 키 → 라벨 매핑
    label_map = {
        ord("1"): "normal_1", ord("2"): "normal_2", ord("3"): "normal_3",
        ord("4"): "normal_4", ord("5"): "normal_5",
        ord("6"): "turtle_1", ord("7"): "turtle_2", ord("8"): "turtle_3",
        ord("9"): "turtle_4", ord("0"): "turtle_5",
    }

    pose_label: str | None = None   # 현재 라벨 (None이면 unlabeled)
    sample_counts: dict[str, int] = {}  # 라벨별 누적 프레임 수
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

            result = engine.process(frame, t_now)

            if result is not None:
                metrics = result.forward_offset_metrics
                cva_metrics = result.cva_depth_metrics
                cva_mp_metrics = result.cva_mp_metrics
                face_metrics = result.face_metrics
                shoulder_3d_mm = result.shoulder_3d_mm
                shoulder_dist_px = result.shoulder_dist_px
                shoulder_yaw = result.shoulder_yaw_deg
                head_yaw = result.head_yaw_deg
                lean_deg = result.lean_deg

                if result.calibration_just_completed:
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

                # bool ground_truth (draw_overlay 기존 시그니처 호환): "normal_*"면 False, "turtle_*"면 True
                gt_bool: bool | None = None
                if pose_label:
                    gt_bool = pose_label.startswith("turtle")

                vis = draw_overlay(frame.color, result, calibrator, gt_bool, fps)

                # ── 현재 라벨 / user / 샘플 수 표시 ──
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
                    pitch_v = face_metrics.head_pitch_deg if face_metrics else None
                    yaw_v   = face_metrics.head_yaw_deg   if face_metrics else None
                    roll_v  = face_metrics.head_roll_deg  if face_metrics else None

                    # baseline / delta / MAIN 계산 (기록용) — classifier 위임
                    b_pitch_v = calibrator.baseline_pitch
                    b_cva_v   = calibrator.baseline_cva_mp
                    d_pitch_v = calibrator.delta_pitch(pitch_v)
                    d_cva_v   = calibrator.delta_cva(cva_mp_metrics["cva_mean_deg"])
                    base_v, base_mode_v = base_status(
                        calibrator, pitch_v,
                        cva_mp_metrics["cva_mean_deg"], cva_mp_metrics["status"],
                    )
                    yaw_gated_v = calibrator.is_yaw_gated(
                        head_yaw, shoulder_yaw, shoulder_dist_px
                    )
                    main_v, _ = resolve_main_status(
                        base_v, base_mode_v,
                        lean_deg, yaw_gated_v,
                        calibrator.is_distance_invalid(shoulder_3d_mm),
                    )

                    sx, sy, sz = (
                        (shoulder_3d_mm[0], shoulder_3d_mm[1], shoulder_3d_mm[2])
                        if shoulder_3d_mm is not None else (None, None, None)
                    )

                    csv_writer.writerow([
                        f"{t_now:.3f}",
                        args.user,
                        pose_label,
                        f"{metrics['shoulder_z']:.4f}" if metrics["shoulder_z"] else "",
                        f"{metrics['head_z']:.4f}" if metrics["head_z"] else "",
                        f"{metrics['forward_offset']:.4f}" if metrics["forward_offset"] else "",
                        metrics["depth_valid"],
                        metrics["hole_shoulder"],
                        metrics["hole_head"],
                        f"{cva_metrics['cva_left_deg']:.2f}"  if cva_metrics["cva_left_deg"]  is not None else "",
                        f"{cva_metrics['cva_right_deg']:.2f}" if cva_metrics["cva_right_deg"] is not None else "",
                        f"{cva_metrics['cva_mean_deg']:.2f}"  if cva_metrics["cva_mean_deg"]  is not None else "",
                        cva_metrics["status"],
                        f"{cva_mp_metrics['cva_left_deg']:.2f}"  if cva_mp_metrics["cva_left_deg"]  is not None else "",
                        f"{cva_mp_metrics['cva_right_deg']:.2f}" if cva_mp_metrics["cva_right_deg"] is not None else "",
                        f"{cva_mp_metrics['cva_mean_deg']:.2f}"  if cva_mp_metrics["cva_mean_deg"]  is not None else "",
                        cva_mp_metrics["status"],
                        f"{pitch_v:.2f}" if pitch_v is not None else "",
                        f"{yaw_v:.2f}"   if yaw_v   is not None else "",
                        f"{roll_v:.2f}"  if roll_v  is not None else "",
                        f"{b_pitch_v:.2f}" if b_pitch_v is not None else "",
                        f"{b_cva_v:.2f}"   if b_cva_v   is not None else "",
                        f"{d_pitch_v:.2f}" if d_pitch_v is not None else "",
                        f"{d_cva_v:.2f}"   if d_cva_v   is not None else "",
                        f"{sx:.1f}" if sx is not None else "",
                        f"{sy:.1f}" if sy is not None else "",
                        f"{sz:.1f}" if sz is not None else "",
                        f"{lean_deg:.2f}" if lean_deg is not None else "",
                        main_v,
                        "turtle" if gt_bool else "normal",
                    ])
                    # 샘플 카운트 누적
                    key_ = f"{args.user}/{pose_label}"
                    sample_counts[key_] = sample_counts.get(key_, 0) + 1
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

            elif key == ord("b"):
                calibrator.start(time.monotonic())
                print(f"[CALIBRATION] 시작 — {BASELINE_DURATION_SEC:.0f}초간 바른 자세 유지")

            elif key in label_map:
                pose_label = label_map[key]
                print(f"[LABEL] → {pose_label}  (user={args.user})")

            elif key == ord("r"):
                pose_label = None
                print("[LABEL] → 리셋 (unlabeled)")

            elif key == ord("s"):
                # 스냅샷: MAIN(조합) + pitch + CVA(MP) | ref: CVA(depth), offset
                p_cur = face_metrics.head_pitch_deg if face_metrics else None
                p_status = pitch_abs_status(p_cur)
                pitch_part = (
                    f"pitch={p_cur:+.1f}° [{p_status}]"
                    if p_cur is not None else "pitch=---"
                )

                # CVA(MP) — 메인
                cmp_status = cva_mp_metrics["status"]
                cva_mp_part = (
                    f"cva_mp={cva_mp_metrics['cva_mean_deg']:.1f}° [{cmp_status}]"
                    if cva_mp_metrics["cva_mean_deg"] is not None else "cva_mp=---"
                )

                # CVA(depth) — 참고
                c_status = cva_metrics["status"]
                cva_depth_part = (
                    f"cva_d={cva_metrics['cva_mean_deg']:.1f}° [{c_status}]"
                    if cva_metrics["cva_mean_deg"] is not None else "cva_d=---"
                )

                # MAIN — classifier 위임
                d_p = calibrator.delta_pitch(p_cur)
                d_c = calibrator.delta_cva(cva_mp_metrics["cva_mean_deg"])
                base_s, base_mode_s = base_status(
                    calibrator, p_cur,
                    cva_mp_metrics["cva_mean_deg"], cmp_status,
                )
                yaw_gated_s = calibrator.is_yaw_gated(
                    head_yaw, shoulder_yaw, shoulder_dist_px
                )
                main, mode_part = resolve_main_status(
                    base_s, base_mode_s,
                    lean_deg, yaw_gated_s,
                    calibrator.is_distance_invalid(shoulder_3d_mm),
                )
                lean_part = (
                    f"lean={lean_deg:.1f}°" if lean_deg is not None else "lean=---"
                )
                if yaw_gated_s:
                    lean_part += " [YAW-GATED]"

                # baseline/delta 출력 파트
                if calibrator.calibrated:
                    base_part = (
                        f"base(pitch={calibrator.baseline_pitch:.1f}°, "
                        f"cva_mp={calibrator.baseline_cva_mp:.1f}°)"
                    )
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
                    f"[SNAP] user={args.user}  MAIN={main.upper()} [{mode_part}]  "
                    f"{base_part}  {delta_part}  | "
                    f"{pitch_part}  {lean_part}  {cva_mp_part}  "
                    f"[ref] {cva_depth_part}  {offset_part}  label={label_part}"
                )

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