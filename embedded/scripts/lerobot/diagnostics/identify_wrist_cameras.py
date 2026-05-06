#!/usr/bin/env python
"""Interactively identify left/right UVC wrist cameras and update teleop.env."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2


ENV_BLOCK_START = "# >>> WRIST CAMERA MAP >>>"
ENV_BLOCK_END = "# <<< WRIST CAMERA MAP <<<"


@dataclass(frozen=True)
class CameraCandidate:
    name: str
    video_device: str
    stable_device: str


def run_text(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, check=False, text=True, capture_output=True).stdout
    except FileNotFoundError:
        return ""


def by_path_index0_links() -> dict[str, str]:
    mapping: dict[str, str] = {}
    base = Path("/dev/v4l/by-path")
    if not base.exists():
        return mapping

    for link in sorted(base.glob("*video-index0")):
        try:
            target = str(link.resolve(strict=True))
        except FileNotFoundError:
            continue
        mapping[target] = str(link)
    return mapping


def discover_candidates() -> list[CameraCandidate]:
    output = run_text(["v4l2-ctl", "--list-devices"])
    stable_by_video = by_path_index0_links()
    candidates: list[CameraCandidate] = []

    current_name: str | None = None
    current_devices: list[str] = []

    def flush_group() -> None:
        nonlocal current_name, current_devices
        if not current_name or not current_devices:
            current_name = None
            current_devices = []
            return

        # RealSense is handled by serial through pyrealsense2/LeRobot, not OpenCV UVC mapping.
        if "realsense" in current_name.lower():
            current_name = None
            current_devices = []
            return

        first_video = next((dev for dev in current_devices if re.fullmatch(r"/dev/video\d+", dev)), None)
        if first_video:
            stable = stable_by_video.get(str(Path(first_video).resolve()), first_video)
            candidates.append(CameraCandidate(current_name, first_video, stable))

        current_name = None
        current_devices = []

    for raw_line in output.splitlines():
        line = raw_line.rstrip()
        if not line:
            flush_group()
            continue
        if not raw_line.startswith(("\t", " ")):
            flush_group()
            current_name = line.rstrip(":")
            current_devices = []
            continue
        dev = line.strip()
        if dev.startswith("/dev/video"):
            current_devices.append(dev)
    flush_group()

    # Fallback for minimal systems without v4l2-ctl output.
    if not candidates:
        for target, stable in sorted(stable_by_video.items()):
            candidates.append(CameraCandidate("UVC camera", target, stable))

    return candidates


def preview_camera(candidate: CameraCandidate, width: int, height: int, fps: int, fourcc: str) -> None:
    cap = cv2.VideoCapture(candidate.stable_device, cv2.CAP_V4L2)
    if not cap.isOpened():
        print(f"[warn] 카메라를 열 수 없습니다: {candidate.stable_device}", file=sys.stderr)
        return

    if fourcc:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)

    window_name = f"Identify wrist camera: {candidate.stable_device}"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, 960, 540)

    print()
    print(f"[preview] {candidate.name}")
    print(f"  device: {candidate.stable_device}")
    print("  창에서 q 또는 ESC 를 누른 뒤 터미널에서 left/right 를 입력하세요.")

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                continue
            cv2.putText(
                frame,
                candidate.stable_device,
                (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 255),
                2,
                cv2.LINE_AA,
            )
            cv2.imshow(window_name, frame)
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        cv2.destroyWindow(window_name)


def read_choice(prompt: str) -> str:
    while True:
        choice = input(prompt).strip().lower()
        if choice in {"l", "left", "r", "right", "s", "skip", "q", "quit"}:
            return choice
        print("left/l, right/r, skip/s, quit/q 중 하나를 입력하세요.")


def render_env_block(left_device: str, right_device: str, width: int, height: int, fps: int, fourcc: str) -> str:
    return "\n".join(
        [
            "",
            ENV_BLOCK_START,
            "# UVC 손목카메라는 같은 serial(SN0001)로 잡힐 수 있어 record 전에 사람이 확인합니다.",
            'ZMQ_CAMERA_KEYS="front wrist_left wrist_right"',
            "ZMQ_WRIST_LEFT_KIND=opencv",
            "ZMQ_WRIST_LEFT_CAMERA_NAME=wrist_left",
            "ZMQ_WRIST_LEFT_PORT=5556",
            f"ZMQ_WRIST_LEFT_DEVICE={left_device}",
            f"ZMQ_WRIST_LEFT_WIDTH={width}",
            f"ZMQ_WRIST_LEFT_HEIGHT={height}",
            f"ZMQ_WRIST_LEFT_FPS={fps}",
            "ZMQ_WRIST_LEFT_JPEG_QUALITY=80",
            "ZMQ_WRIST_LEFT_BACKEND=200",
            f"ZMQ_WRIST_LEFT_FOURCC={fourcc}",
            "ZMQ_WRIST_RIGHT_KIND=opencv",
            "ZMQ_WRIST_RIGHT_CAMERA_NAME=wrist_right",
            "ZMQ_WRIST_RIGHT_PORT=5557",
            f"ZMQ_WRIST_RIGHT_DEVICE={right_device}",
            f"ZMQ_WRIST_RIGHT_WIDTH={width}",
            f"ZMQ_WRIST_RIGHT_HEIGHT={height}",
            f"ZMQ_WRIST_RIGHT_FPS={fps}",
            "ZMQ_WRIST_RIGHT_JPEG_QUALITY=80",
            "ZMQ_WRIST_RIGHT_BACKEND=200",
            f"ZMQ_WRIST_RIGHT_FOURCC={fourcc}",
            "ROBOT_CAMERAS='{ front: {type: zmq, server_address: \"127.0.0.1\", port: 5555, camera_name: \"front\", width: 640, height: 480, fps: 15, warmup_s: 5, timeout_ms: 5000}, wrist_left: {type: zmq, server_address: \"127.0.0.1\", port: 5556, camera_name: \"wrist_left\", width: 640, height: 480, fps: 30, warmup_s: 3, timeout_ms: 5000}, wrist_right: {type: zmq, server_address: \"127.0.0.1\", port: 5557, camera_name: \"wrist_right\", width: 640, height: 480, fps: 30, warmup_s: 3, timeout_ms: 5000}}'",
            ENV_BLOCK_END,
            "",
        ]
    )


def update_env(env_file: Path, block: str) -> None:
    original = env_file.read_text() if env_file.exists() else ""
    lines = original.splitlines()
    output: list[str] = []
    skipping = False
    keys = {
        "ZMQ_CAMERA_KEYS",
        "ZMQ_WRIST_LEFT_KIND",
        "ZMQ_WRIST_LEFT_CAMERA_NAME",
        "ZMQ_WRIST_LEFT_PORT",
        "ZMQ_WRIST_LEFT_DEVICE",
        "ZMQ_WRIST_LEFT_WIDTH",
        "ZMQ_WRIST_LEFT_HEIGHT",
        "ZMQ_WRIST_LEFT_FPS",
        "ZMQ_WRIST_LEFT_JPEG_QUALITY",
        "ZMQ_WRIST_LEFT_BACKEND",
        "ZMQ_WRIST_LEFT_FOURCC",
        "ZMQ_WRIST_RIGHT_KIND",
        "ZMQ_WRIST_RIGHT_CAMERA_NAME",
        "ZMQ_WRIST_RIGHT_PORT",
        "ZMQ_WRIST_RIGHT_DEVICE",
        "ZMQ_WRIST_RIGHT_WIDTH",
        "ZMQ_WRIST_RIGHT_HEIGHT",
        "ZMQ_WRIST_RIGHT_FPS",
        "ZMQ_WRIST_RIGHT_JPEG_QUALITY",
        "ZMQ_WRIST_RIGHT_BACKEND",
        "ZMQ_WRIST_RIGHT_FOURCC",
        "ROBOT_CAMERAS",
    }

    for line in lines:
        if line == ENV_BLOCK_START:
            skipping = True
            continue
        if line == ENV_BLOCK_END:
            skipping = False
            continue
        if skipping:
            continue
        key = line.split("=", 1)[0].strip()
        if key in keys:
            continue
        output.append(line)

    env_file.write_text("\n".join(output).rstrip() + block)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", default="config/lerobot/teleop.env")
    parser.add_argument("--write-env", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--fourcc", default="MJPG")
    args = parser.parse_args()

    if not args.no_preview and not os.environ.get("DISPLAY"):
        print("[warn] DISPLAY 환경변수가 없습니다 — SSH 환경이므로 프리뷰 없이 진행합니다.")
        args.no_preview = True

    candidates = discover_candidates()
    if len(candidates) < 2:
        print("[error] UVC 손목카메라 후보가 2대 미만입니다.")
        for candidate in candidates:
            print(f"  - {candidate.name}: {candidate.stable_device}")
        return 1

    print("[candidates]")
    for idx, candidate in enumerate(candidates, start=1):
        print(f"  {idx}. {candidate.name}")
        print(f"     video : {candidate.video_device}")
        print(f"     stable: {candidate.stable_device}")

    assignments: dict[str, str] = {}
    for candidate in candidates:
        if not args.no_preview:
            preview_camera(candidate, args.width, args.height, args.fps, args.fourcc)
        choice = read_choice("이 카메라는 어느 손목입니까? [left/right/skip/quit]: ")
        if choice in {"q", "quit"}:
            break
        if choice in {"s", "skip"}:
            continue
        side = "left" if choice in {"l", "left"} else "right"
        assignments[side] = candidate.stable_device

    if "left" not in assignments or "right" not in assignments:
        print("[error] left/right 손목카메라가 모두 지정되지 않았습니다.")
        print(f"  current: {assignments}")
        return 1

    if assignments["left"] == assignments["right"]:
        print("[error] left/right 가 같은 장치로 지정되었습니다.")
        return 1

    print()
    print("[result]")
    print(f"  wrist_left : {assignments['left']}")
    print(f"  wrist_right: {assignments['right']}")

    if args.write_env:
        env_file = Path(args.env_file)
        block = render_env_block(assignments["left"], assignments["right"], args.width, args.height, args.fps, args.fourcc)
        update_env(env_file, block)
        print(f"[done] {env_file} 업데이트 완료")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
