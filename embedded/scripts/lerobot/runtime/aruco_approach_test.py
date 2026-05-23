#!/usr/bin/env python3
"""ArUco 마커 ID로 오른팔 접근 테스트.

cam_xy 공간 IDW 보간(k=4)으로 depth 왜곡을 회피한다.

사용법:
    uv run python scripts/lerobot/runtime/aruco_approach_test.py --side right
    uv run python scripts/lerobot/runtime/aruco_approach_test.py --side right --dry-run
    uv run python scripts/lerobot/runtime/aruco_approach_test.py --side right --id 4 7 11
"""
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path
import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT_DIR))

from robot.calibration import CameraRobotCalibration
from robot.hybrid_arm_controller import ApproachPoseGrid, _execute_goto

ARUCO_OUT = Path("/tmp/aruco_markers.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=["left", "right"], default="right")
    parser.add_argument("--dry-run", action="store_true", help="이동 없이 좌표만 출력")
    parser.add_argument("--id", nargs="+", type=int, help="테스트할 마커 ID (미지정 시 전체)")
    parser.add_argument("--lift-offset", type=float, default=15.0)
    parser.add_argument("--move-duration", type=float, default=2.0)
    parser.add_argument("-k", type=int, default=4, help="IDW 보간 이웃 수 (기본 4)")
    args = parser.parse_args()

    if not ARUCO_OUT.exists():
        print(f"[오류] {ARUCO_OUT} 없음. 먼저 --detect-aruco 실행하세요.")
        sys.exit(1)

    data = json.loads(ARUCO_OUT.read_text())
    markers = data["markers"]
    if args.id:
        id_map = {m["id"]: m for m in markers}
        markers = [id_map[i] for i in args.id if i in id_map]
    if not markers:
        print("[오류] 해당 ID 마커 없음.")
        sys.exit(1)

    cal = CameraRobotCalibration.load(side=args.side)
    grid = ApproachPoseGrid.load(args.side)
    calib_R_t = (np.array(cal._R), np.array(cal._t))

    print(f"캘리브 오차: {cal.reprojection_error_m*1000:.1f}mm  그리드: {grid.num_points}개  보간: k={args.k}  [cam_xy 모드]")
    print(f"{'dry-run 모드' if args.dry_run else '실제 이동 모드'}\n")

    for m in markers:
        mid = m["id"]
        cam = m["cam_xyz"]

        robot_xyz = cal.transform(cam)
        rpos = {"x": robot_xyz[0], "y": robot_xyz[1], "z": robot_xyz[2]}

        print(f"--- 마커 ID {mid} ---")
        print(f"  cam_xyz  : ({cam[0]:+.4f}, {cam[1]:+.4f}, {cam[2]:.4f})")

        target = grid.interpolate_pose(
            rpos, k=args.k,
            cam_xy=(cam[0], cam[1]),
            calib_R_t=calib_R_t,
        )
        if target is None:
            print(f"  [스킵] 그리드 비어있음")
            continue

        tp = target["robot_pos"]
        print(f"  보간결과 : {target['label']}  pos=({tp['x']:+.4f}, {tp['y']:+.4f})")

        if args.dry_run:
            print(f"  → dry-run: 이동 생략\n")
            continue

        ans = input(f"  마커 ID {mid} 로 이동? [Enter=이동 / n=스킵]: ").strip().lower()
        if ans not in ("", "y"):
            print("  → 스킵\n")
            continue

        print(f"  → 이동 중... (duration={args.move_duration}s)")
        _execute_goto(args.side, target, args.move_duration, lift_offset_deg=args.lift_offset)
        time.sleep(args.move_duration + 0.5)
        print(f"  → 완료\n")


if __name__ == "__main__":
    main()
