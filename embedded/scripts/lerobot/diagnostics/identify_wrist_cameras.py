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
    # WIDTH/HEIGHT/FPS/FOURCC 는 robot.env 의 EVAL_WRIST_*_* 변수가 default 를 가지므로
    # 이 도구는 left/right 매핑만 갱신합니다. ROBOT_CAMERAS 는 10_run_teleop.sh /
    # 32_run_policy.sh 가 동적으로 빌드합니다.
    del width, height, fps, fourcc  # unused; kept for API compatibility
    return "\n".join(
        [
            "",
            ENV_BLOCK_START,
            "# UVC 손목카메라는 같은 serial(SN0001)로 잡힐 수 있어 record 전에 사람이 확인합니다.",
            f"WRIST_LEFT_DEVICE={left_device}",
            f"WRIST_RIGHT_DEVICE={right_device}",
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
        "WRIST_LEFT_DEVICE",
        "WRIST_RIGHT_DEVICE",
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


HOST_ENV_BLOCK_START = "# >>> WRIST CAMERA MAP (auto, from identify_wrist_cameras.py) >>>"
HOST_ENV_BLOCK_END = "# <<< WRIST CAMERA MAP <<<"


def render_host_env_block(left_device: str, right_device: str) -> str:
    """host.local.env 에 박을 HOST_WRIST_*_DEVICE 블록 생성.

    record.env / 32_run_policy.sh 가 ${HOST_WRIST_*_DEVICE} 를 읽으므로 이 값이
    teleop.env 의 WRIST_*_DEVICE 와 동기화되어야 record 가 올바른 카메라를 연다.
    """
    return "\n".join(
        [
            "",
            HOST_ENV_BLOCK_START,
            "# 00_check_hw.sh -> identify_wrist_cameras.py 가 자동으로 update.",
            "# 이 블록 손으로 수정하면 다음 00 실행 때 덮어써집니다.",
            f"HOST_WRIST_LEFT_DEVICE={left_device}",
            f"HOST_WRIST_RIGHT_DEVICE={right_device}",
            HOST_ENV_BLOCK_END,
            "",
        ]
    )


def update_host_local_env(host_env_file: Path, left_device: str, right_device: str) -> None:
    """host.local.env 에 HOST_WRIST_*_DEVICE 자동 update.

    기존 HOST_WRIST_LEFT_DEVICE / HOST_WRIST_RIGHT_DEVICE 라인을 제거하고
    파일 끝에 WRIST CAMERA MAP 블록을 추가/갱신. 다른 host-local 설정은 보존.
    파일이 없으면 새로 생성.
    """
    original = host_env_file.read_text() if host_env_file.exists() else ""
    lines = original.splitlines()
    output: list[str] = []
    skipping = False
    keys_to_strip = {"HOST_WRIST_LEFT_DEVICE", "HOST_WRIST_RIGHT_DEVICE"}

    for line in lines:
        if line == HOST_ENV_BLOCK_START:
            skipping = True
            continue
        if line == HOST_ENV_BLOCK_END:
            skipping = False
            continue
        if skipping:
            continue
        key = line.split("=", 1)[0].strip()
        if key in keys_to_strip:
            # 블록 밖에 손으로 박혀있던 옛 줄도 제거 (블록이 진실의 원천)
            continue
        output.append(line)

    block = render_host_env_block(left_device, right_device)
    host_env_file.parent.mkdir(parents=True, exist_ok=True)
    host_env_file.write_text("\n".join(output).rstrip() + block)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", default="config/lerobot/teleop.env")
    parser.add_argument(
        "--host-env-file",
        default="config/lerobot/host.local.env",
        help="HOST_WRIST_*_DEVICE 를 같이 update 할 host-local env (record.env 가 읽음).",
    )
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

        # record.env 가 HOST_WRIST_*_DEVICE 를 읽으므로 host.local.env 도 같이 sync.
        host_env_file = Path(args.host_env_file)
        update_host_local_env(host_env_file, assignments["left"], assignments["right"])
        print(f"[done] {host_env_file} 업데이트 완료 (HOST_WRIST_*_DEVICE)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
