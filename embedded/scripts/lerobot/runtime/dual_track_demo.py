#!/usr/bin/env python3
"""양팔 동시 마우스 추적 — cam_x 기준으로 좌우 팔 자동 분배.

cam_x < threshold (기본 0.0) → 오른팔  (카메라 왼쪽 = 사용자 오른쪽)
cam_x >= threshold            → 왼팔   (카메라 오른쪽 = 사용자 왼쪽)

사용법:
    uv run python scripts/lerobot/runtime/dual_track_demo.py
    uv run python scripts/lerobot/runtime/dual_track_demo.py --duration 300 --interval 3.0
    uv run python scripts/lerobot/runtime/dual_track_demo.py --cam-x-threshold -0.05
"""
from __future__ import annotations

import argparse
import sys
import threading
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
    _detect_all_objects,
    MOUSE_CLASS_ID,
)


def main():
    parser = argparse.ArgumentParser(description="양팔 동시 마우스 추적")
    parser.add_argument("--duration", type=float, default=300.0,
                        help="추적 시간 (초, 기본 300)")
    parser.add_argument("--interval", type=float, default=3.0,
                        help="사이클 간격 (초, 기본 3.0)")
    parser.add_argument("--class-id", type=int, default=MOUSE_CLASS_ID,
                        help=f"감지 클래스 (기본 {MOUSE_CLASS_ID}=mouse)")
    parser.add_argument("--conf", type=float, default=0.25,
                        help="YOLO confidence (기본 0.25)")
    parser.add_argument("--lift-offset", type=float, default=15.0,
                        help="shoulder_lift 보정 (기본 15°)")
    parser.add_argument("--move-duration", type=float, default=1.8,
                        help="이동 시간 (초, 기본 1.8)")
    parser.add_argument("--min-move-mm", type=float, default=30.0,
                        help="최소 이동 거리 mm (기본 30)")
    parser.add_argument("--grid-max-dist-mm", type=float, default=200.0,
                        help="그리드 범위 기준 mm (기본 200)")
    parser.add_argument("--cam-x-threshold", type=float, default=0.0,
                        help="팔 분배 기준 cam_x (기본 0.0): 미만=오른팔, 이상=왼팔")
    parser.add_argument("--force", action="store_true",
                        help="위험 자세 강제 실행")
    parser.add_argument("--save-debug", action="store_true",
                        help="/tmp/detect_result.png 매 사이클 저장")
    args = parser.parse_args()

    # 캘리브 + 그리드 로드
    cals: dict = {}
    grids: dict = {}
    calib_R_ts: dict = {}
    for side in ("left", "right"):
        try:
            cals[side] = CameraRobotCalibration.load(side=side)
            grids[side] = ApproachPoseGrid.load(side)
            calib_R_ts[side] = (np.asarray(cals[side]._R), np.asarray(cals[side]._t))
            print(f"  [{side}] 캘리브 OK / 그리드 {grids[side].num_points}개")
        except Exception as e:
            print(f"  [{side}] 로드 실패: {e}")
            sys.exit(1)

    auto_skip = not args.force
    _detect_object._save_debug = args.save_debug
    _detect_all_objects._save_debug = args.save_debug

    print(f"\n{'='*60}")
    print(f"  양팔 추적 시작")
    print(f"  duration={args.duration:.0f}s  interval={args.interval}s")
    print(f"  cam_x < {args.cam_x_threshold:+.2f} → 오른팔 / 이상 → 왼팔")
    print(f"  Ctrl+C 로 중단")
    print(f"{'='*60}\n")

    last_robot_xyz: dict[str, list[float] | None] = {"left": None, "right": None}
    # 각 팔의 이동 스레드 (동시 이동 허용)
    move_lock: dict[str, threading.Lock] = {
        "left": threading.Lock(), "right": threading.Lock()
    }

    stats = {
        "cycle": 0,
        "detect_ok": 0,
        "moved": {"left": 0, "right": 0},
        "skipped_no_detect": 0,
        "skipped_no_move": 0,
        "skipped_out_of_grid": 0,
    }

    def _do_move(side: str, nearest: dict) -> None:
        if not move_lock[side].acquire(blocking=False):
            print(f"  [{side}] 이전 이동 진행 중 — 스킵")
            return
        try:
            _execute_goto(side, nearest,
                          duration_override=args.move_duration,
                          lift_offset_deg=args.lift_offset,
                          auto_skip_dangerous=auto_skip,
                          force_continue=args.force)
            stats["moved"][side] += 1
            print(f"  [{side}] ✅ 이동 완료 (누적 {stats['moved'][side]}회)")
        except Exception as e:
            print(f"  [{side}] 이동 오류: {e}")
        finally:
            move_lock[side].release()

    def _sleep_until_next(cycle_start: float) -> None:
        rest = max(0.0, args.interval - (time.time() - cycle_start))
        time.sleep(rest)

    t_start = time.time()
    try:
        while True:
            elapsed = time.time() - t_start
            if elapsed >= args.duration:
                print(f"\n=== 시간 종료 ({elapsed:.0f}s) ===")
                break

            stats["cycle"] += 1
            cycle_start = time.time()
            remain = args.duration - elapsed
            print(f"--- [cycle {stats['cycle']:3d}] elapsed={elapsed:5.1f}s  remain={remain:5.1f}s ---")

            # 1) 프레임 취득 (양팔 공유)
            frames = _grab_frames()
            if frames is None:
                print(f"  [skip] 프레임 취득 실패")
                _sleep_until_next(cycle_start)
                continue
            color, depth, intr = frames

            # 2) 전체 mouse 감지
            detections = _detect_all_objects(color, depth, intr, args.class_id, args.conf)
            if not detections:
                stats["skipped_no_detect"] += 1
                print(f"  [skip] 감지 실패 (누적 {stats['skipped_no_detect']})")
                _sleep_until_next(cycle_start)
                continue
            stats["detect_ok"] += 1
            print(f"  [감지] mouse {len(detections)}개")

            # 3) cam_x 기준 양팔 분배
            targets: dict[str, tuple] = {}  # side → (cam_xyz, pixel)
            for cam_xyz, pixel in detections:
                side = "right" if cam_xyz[0] < args.cam_x_threshold else "left"
                if side not in targets:
                    targets[side] = (cam_xyz, pixel)

            # 4) 각 팔별 보간 + 이동
            for side, (cam_xyz, pixel) in targets.items():
                print(f"  [{side}] cam_x={cam_xyz[0]:+.3f}  pixel=({pixel[0]},{pixel[1]})")

                robot_xyz = cals[side].transform(list(cam_xyz))

                # 위치 변화 체크
                if last_robot_xyz[side] is not None:
                    dxy = float(np.hypot(
                        robot_xyz[0] - last_robot_xyz[side][0],
                        robot_xyz[1] - last_robot_xyz[side][1],
                    ))
                    if dxy * 1000 < args.min_move_mm:
                        stats["skipped_no_move"] += 1
                        print(f"  [{side}] 위치 변화 {dxy*1000:.0f}mm — 스킵")
                        continue

                # 그리드 보간
                pos_dict = {"x": robot_xyz[0], "y": robot_xyz[1], "z": robot_xyz[2]}
                nearest = grids[side].interpolate_pose(
                    pos_dict, k=4,
                    cam_xy=(cam_xyz[0], cam_xyz[1]),
                    calib_R_t=calib_R_ts[side],
                )
                if nearest is None:
                    continue

                rp = nearest["robot_pos"]
                dist_mm = float(np.hypot(rp["x"] - robot_xyz[0], rp["y"] - robot_xyz[1])) * 1000
                if dist_mm > args.grid_max_dist_mm:
                    stats["skipped_out_of_grid"] += 1
                    print(f"  [{side}] 그리드 범위 밖 ({dist_mm:.0f}mm) — 스킵")
                    continue

                print(f"  [{side}] → 이동")
                th = threading.Thread(target=_do_move, args=(side, nearest), daemon=True)
                th.start()
                last_robot_xyz[side] = list(robot_xyz)

            _sleep_until_next(cycle_start)

    except KeyboardInterrupt:
        print(f"\n=== Ctrl+C 중단 ===")
    finally:
        # 이동 완료 대기
        for lk in move_lock.values():
            lk.acquire(timeout=args.move_duration + 1.0)
        elapsed = time.time() - t_start
        c = stats["cycle"]
        print(f"\n{'='*60}")
        print(f"  양팔 추적 종료")
        print(f"  총 시간: {elapsed:.1f}s  ({c} cycles)")
        print(f"  YOLO 감지:  {stats['detect_ok']:3d}/{c}")
        print(f"  오른팔 이동: {stats['moved']['right']:3d}회")
        print(f"  왼팔  이동: {stats['moved']['left']:3d}회")
        print(f"  감지 실패:  {stats['skipped_no_detect']:3d}회")
        print(f"  위치 변화 없음: {stats['skipped_no_move']:3d}회")
        print(f"  그리드 밖:  {stats['skipped_out_of_grid']:3d}회")
        print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
