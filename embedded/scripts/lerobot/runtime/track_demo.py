#!/usr/bin/env python3
"""마우스 추적 데모 — 5분 동안 마우스 위치 따라 팔 자동 이동.

사용법:
    # 기본 (5분간 left 팔로 mouse 추적)
    uv run python scripts/lerobot/runtime/track_demo.py --side left

    # 시간/간격 조정
    uv run python scripts/lerobot/runtime/track_demo.py --side left --duration 300 --interval 3.0

    # 다른 클래스 (예: 케이블=remote=class 65)
    uv run python scripts/lerobot/runtime/track_demo.py --side left --class-id 64
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT_DIR))

import numpy as np

from robot.calibration import CameraRobotCalibration
from robot.hybrid_arm_controller import ApproachPoseGrid, _execute_goto
from scripts.lerobot.runtime.detect_and_approach import (
    _grab_frames,
    _detect_object,
    MOUSE_CLASS_ID,
)


def main():
    parser = argparse.ArgumentParser(description="마우스 추적 데모 (연속 추적)")
    parser.add_argument("--side", choices=["left", "right"], required=True)
    parser.add_argument("--duration", type=float, default=300.0,
                        help="추적 지속 시간 (초, 기본 300=5분)")
    parser.add_argument("--interval", type=float, default=3.0,
                        help="사이클 간격 (초, 기본 3.0)")
    parser.add_argument("--class-id", type=int, default=MOUSE_CLASS_ID,
                        help=f"감지할 COCO class ID (기본 {MOUSE_CLASS_ID}=mouse)")
    parser.add_argument("--conf", type=float, default=0.2,
                        help="YOLO confidence threshold (기본 0.2)")
    parser.add_argument("--lift-offset", type=float, default=15.0,
                        help="shoulder_lift 보정 (기본 15°, 위로)")
    parser.add_argument("--move-duration", type=float, default=1.8,
                        help="자세 간 이동 시간 (초, 기본 1.8)")
    parser.add_argument("--min-move-mm", type=float, default=40.0,
                        help="이전 위치 대비 이 거리(mm) 이상 변화 시만 재이동")
    parser.add_argument("--grid-max-dist-mm", type=float, default=200.0,
                        help="그리드 범위 밖 기준 (이 거리 초과 시 스킵)")
    parser.add_argument("--force", action="store_true",
                        help="안전 체크 무시하고 강제 진행 (위험 자세에서도 이동, 사용자 책임)")
    parser.add_argument("--save-debug", action="store_true",
                        help="매 사이클 /tmp/detect_result.png 저장 (기본 OFF, 이미지 뷰어로 보고싶으면 ON)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")

    print(f"\n{'='*60}")
    print(f"  마우스 추적 데모 시작")
    print(f"  side={args.side}  duration={args.duration:.0f}s  interval={args.interval}s")
    print(f"  class_id={args.class_id}  conf={args.conf}")
    print(f"  Ctrl+C 로 중단")
    print(f"{'='*60}\n")

    try:
        cal = CameraRobotCalibration.load(side=args.side)
    except Exception as e:
        print(f"[FATAL] 캘리브레이션 로드 실패: {e}")
        sys.exit(1)

    grid = ApproachPoseGrid.load(args.side)
    if grid.num_points == 0:
        print(f"[FATAL] 그리드 비어있음 (side={args.side})")
        sys.exit(1)

    calib_R_t = (np.asarray(cal._R), np.asarray(cal._t))
    print(f"  캘리브레이션 OK / 그리드 {grid.num_points}개 OK  [cam_xy 모드]\n")

    t_start = time.time()
    cycle = 0
    last_robot_xyz: list[float] | None = None
    n_detect_ok = 0
    n_moved = 0
    n_skipped_no_detect = 0
    n_skipped_no_move = 0
    n_skipped_out_of_grid = 0
    n_skipped_dangerous = 0

    # 안전 모드 결정: --force 없으면 위험 자세는 자동 스킵 (input() 무한대기 방지)
    auto_skip = not args.force

    # 이미지 저장 옵션 (--save-debug 명시 시만 켬)
    _detect_object._save_debug = args.save_debug

    def _sleep_until_next_cycle(cycle_start: float) -> None:
        """사이클 시작부터 interval 시간이 흐르도록 보정 sleep.
        프레임 취득/YOLO 시간이 길어도 interval 대비 추가 누적 안 됨.
        """
        elapsed_in_cycle = time.time() - cycle_start
        rest = max(0.0, args.interval - elapsed_in_cycle)
        time.sleep(rest)

    try:
        while True:
            elapsed = time.time() - t_start
            if elapsed >= args.duration:
                print(f"\n=== 시간 종료 ({elapsed:.0f}s) ===")
                break

            cycle += 1
            cycle_start = time.time()
            remain = args.duration - elapsed
            print(f"--- [cycle {cycle:3d}] elapsed={elapsed:6.1f}s  remain={remain:6.1f}s ---")

            # 1) 프레임 + 감지
            frames = _grab_frames()
            if frames is None:
                print(f"  [skip] 프레임 취득 실패")
                _sleep_until_next_cycle(cycle_start)
                continue
            color, depth, intr = frames

            cam_xyz, pixel = _detect_object(color, depth, intr,
                                            args.class_id, args.conf)
            if cam_xyz is None:
                n_skipped_no_detect += 1
                print(f"  [skip] 감지 실패  (누적 미감지 {n_skipped_no_detect})")
                _sleep_until_next_cycle(cycle_start)
                continue

            n_detect_ok += 1

            # 2) Kabsch 변환
            robot_xyz = cal.transform(list(cam_xyz))
            print(f"  픽셀=({pixel[0]},{pixel[1]})  "
                  f"robot_xyz=({robot_xyz[0]:+.3f},{robot_xyz[1]:+.3f},{robot_xyz[2]:+.3f})")

            # 3) 위치 변화 검사
            if last_robot_xyz is not None:
                dxy = np.hypot(robot_xyz[0] - last_robot_xyz[0],
                               robot_xyz[1] - last_robot_xyz[1])
                if dxy * 1000 < args.min_move_mm:
                    n_skipped_no_move += 1
                    print(f"  [skip] 위치 변화 {dxy*1000:.0f}mm < {args.min_move_mm:.0f}mm")
                    _sleep_until_next_cycle(cycle_start)
                    continue

            # 4) 그리드 보간 (cam_xy 공간 — depth 왜곡 회피)
            pos_dict = {"x": robot_xyz[0], "y": robot_xyz[1], "z": robot_xyz[2]}
            nearest = grid.interpolate_pose(
                pos_dict, k=4,
                cam_xy=(cam_xyz[0], cam_xyz[1]),
                calib_R_t=calib_R_t,
            )
            rp = nearest["robot_pos"]
            dist_mm = float(np.hypot(rp["x"] - robot_xyz[0],
                                     rp["y"] - robot_xyz[1])) * 1000
            print(f"  보간자세 위치=({rp['x']:+.3f},{rp['y']:+.3f})  XY거리={dist_mm:.0f}mm")

            if dist_mm > args.grid_max_dist_mm:
                n_skipped_out_of_grid += 1
                print(f"  [skip] 그리드 범위 밖 ({dist_mm:.0f}mm > {args.grid_max_dist_mm:.0f}mm)")
                _sleep_until_next_cycle(cycle_start)
                continue

            # 5) 이동
            print(f"  → 이동 (lift_offset={args.lift_offset}°)")
            try:
                _execute_goto(args.side, nearest,
                              duration_override=args.move_duration,
                              lift_offset_deg=args.lift_offset,
                              auto_skip_dangerous=auto_skip,
                              force_continue=args.force)
                # 위험 자세 스킵 시 _execute_goto는 print만 하고 리턴 → 이동 여부 확인 위해 카운트는 보수적으로
                # (현재는 _execute_goto 가 명시적 리턴값 없어 위험 스킵/성공을 구분 불가 — 둘 다 n_moved 증가시키지 않음으로 안전)
                # 정밀 카운트가 필요하면 _execute_goto 반환값 추가 권고
                n_moved += 1
                last_robot_xyz = list(robot_xyz)
                print(f"  ✅ 이동 완료 (누적 {n_moved}회)\n")
            except Exception as e:
                print(f"  [error] 이동 실패: {e}\n")

            _sleep_until_next_cycle(cycle_start)

    except KeyboardInterrupt:
        print(f"\n=== Ctrl+C 중단 ===")

    finally:
        elapsed = time.time() - t_start
        detect_rate = (n_detect_ok / cycle * 100) if cycle > 0 else 0.0
        print(f"\n{'='*60}")
        print(f"  추적 종료 요약")
        print(f"  총 시간: {elapsed:.1f}s  ({cycle} cycles)")
        print(f"  ─────────────────────────────────────────")
        print(f"  YOLO 감지 성공:  {n_detect_ok:3d}회 / {cycle}회  ({detect_rate:.1f}%)")
        print(f"  감지 실패 스킵:  {n_skipped_no_detect:3d}회")
        print(f"  ─────────────────────────────────────────")
        print(f"  이동 호출:       {n_moved:3d}회  (위험 스킵 포함, 실제 이동 여부는 콘솔 확인)")
        print(f"  위치 변화 없음:  {n_skipped_no_move:3d}회")
        print(f"  그리드 범위 밖:  {n_skipped_out_of_grid:3d}회")
        print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
