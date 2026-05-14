#!/usr/bin/env python3
"""Mask 또는 crop 적용한 새 LeRobot dataset 디렉토리를 생성.

front 카메라 비디오만 ffmpeg로 재인코딩하고, wrist 카메라/data/meta(나머지)는
원본을 symlink로 공유한다. 원본 dataset 디렉토리는 건드리지 않는다.

기본 mask 영역 (640x480, S14P31D101-335 결정):
  - A1     (x=0,   y=0,   w=80,  h=80)
  - C1~H1  (x=160, y=0,   w=480, h=80)
  - A6~H6  (x=0,   y=400, w=640, h=80)
  보존: B1(쓰레기통 영역) + 2~5행 전체 (그리퍼/책상/workspace)

기본 crop 영역:
  - 보존: y=80~400 (1행/6행 제거) → 새 shape 640x320
  - B1(쓰레기통)도 잘려나감

사용 예:
  ./60_make_processed_dataset.py \\
      --src ssafy-d101/<dataset> \\
      --dst ssafy-d101/<dataset>_masked \\
      --mode mask

  ./60_make_processed_dataset.py \\
      --src ssafy-d101/<dataset> \\
      --dst ssafy-d101/<dataset>_cropped \\
      --mode crop

옵션:
  --codec av1|h264   기본 av1 (원본 codec 유지). h264는 인코딩 훨씬 빠름.
                     h264 선택 시 meta/info.json의 video.codec도 자동 수정.
  --crf <int>        기본 30 (av1) / 23 (h264)
  --dry-run          실제 작업 없이 ffmpeg 명령만 출력
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"
FRONT_KEY = "observation.images.front"

DEFAULT_MASK_BOXES = [
    {"x": 0,   "y": 0,   "w": 80,  "h": 80,  "label": "A1"},
    {"x": 160, "y": 0,   "w": 480, "h": 80,  "label": "C1~H1"},
    {"x": 0,   "y": 400, "w": 640, "h": 80,  "label": "A6~H6"},
]
DEFAULT_CROP = {"x": 0, "y": 80, "w": 640, "h": 320}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--src", required=True, help="source repo_id (e.g., ssafy-d101/foo)")
    p.add_argument("--dst", required=True, help="destination repo_id (e.g., ssafy-d101/foo_masked)")
    p.add_argument("--mode", required=True, choices=["mask", "crop"])
    p.add_argument("--root", default=str(DEFAULT_ROOT),
                   help=f"dataset root dir (default: {DEFAULT_ROOT})")
    p.add_argument("--codec", default="av1", choices=["av1", "h264"],
                   help="output codec (default: av1)")
    p.add_argument("--crf", type=int, default=None,
                   help="encoder CRF (default: 30 av1, 23 h264)")
    p.add_argument("--front-key", default=FRONT_KEY,
                   help="(single-camera 용 alias) --mask-keys 와 동시 사용 불가. 미지정 시 observation.images.front.")
    p.add_argument("--mask-keys", nargs='+', default=None,
                   help="mask/crop 적용 카메라 키들 (예: observation.images.left_front observation.images.right_front). "
                        "지정 시 --front-key 무시. bimanual / multi-front 케이스용.")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def build_filter(mode: str) -> str:
    if mode == "mask":
        return ",".join(
            f"drawbox=x={b['x']}:y={b['y']}:w={b['w']}:h={b['h']}:color=black:t=fill"
            for b in DEFAULT_MASK_BOXES
        )
    return f"crop={DEFAULT_CROP['w']}:{DEFAULT_CROP['h']}:{DEFAULT_CROP['x']}:{DEFAULT_CROP['y']}"


def encoder_args(codec: str, crf: int | None) -> list[str]:
    if codec == "av1":
        return ["-c:v", "libaom-av1", "-crf", str(crf if crf is not None else 30),
                "-b:v", "0", "-cpu-used", "8", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "fast",
            "-crf", str(crf if crf is not None else 23), "-pix_fmt", "yuv420p"]


def run_ffmpeg(src: Path, dst: Path, vf: str, enc: list[str], dry_run: bool) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, *enc, str(dst)]
    if dry_run:
        print(f"[dry-run] {' '.join(cmd)}")
        return
    subprocess.run(cmd, check=True)


def symlink_abs(src: Path, dst: Path) -> None:
    os.symlink(os.path.abspath(src), dst)


def main() -> None:
    args = parse_args()
    src_dir = Path(args.root) / args.src
    dst_dir = Path(args.root) / args.dst

    if not src_dir.is_dir():
        sys.exit(f"[error] src not found: {src_dir}")
    if dst_dir.exists():
        sys.exit(f"[error] dst already exists: {dst_dir}")

    vf = build_filter(args.mode)
    enc = encoder_args(args.codec, args.crf)

    if args.mode == "crop":
        new_h, new_w = DEFAULT_CROP["h"], DEFAULT_CROP["w"]
    else:
        new_h, new_w = 480, 640

    modify_info = (args.mode == "crop") or (args.codec != "av1")

    target_keys = list(args.mask_keys) if args.mask_keys else [args.front_key]

    print(f"[info] src           = {src_dir}")
    print(f"[info] dst           = {dst_dir}")
    print(f"[info] mode          = {args.mode}")
    print(f"[info] codec         = {args.codec}")
    print(f"[info] target keys   = {target_keys}")
    print(f"[info] new shape     = {new_h}x{new_w}")
    print(f"[info] info.json     = {'rewritten' if modify_info else 'symlinked (unchanged)'}")
    print(f"[info] vf filter     = {vf}")

    if args.dry_run:
        print("[dry-run] no changes will be made")
        return

    dst_dir.mkdir(parents=True)
    symlink_abs(src_dir / "data", dst_dir / "data")

    (dst_dir / "meta").mkdir()
    src_meta = src_dir / "meta"
    for item in src_meta.iterdir():
        if item.name == "info.json" and modify_info:
            continue
        symlink_abs(item, dst_dir / "meta" / item.name)

    if modify_info:
        with open(src_meta / "info.json") as f:
            info = json.load(f)
        for key in target_keys:
            if key not in info["features"]:
                sys.exit(f"[error] key not in dataset features: {key}")
            feat = info["features"][key]
            feat["shape"] = [new_h, new_w, 3]
            feat["info"]["video.height"] = new_h
            feat["info"]["video.width"] = new_w
            if args.codec != "av1":
                feat["info"]["video.codec"] = args.codec
        with open(dst_dir / "meta" / "info.json", "w") as f:
            json.dump(info, f, indent=2)

    src_videos = src_dir / "videos"
    dst_videos = dst_dir / "videos"
    dst_videos.mkdir()

    target_set = set(target_keys)
    for cam_dir in sorted(src_videos.iterdir()):
        cam_name = cam_dir.name
        if cam_name not in target_set:
            symlink_abs(cam_dir, dst_videos / cam_name)
            continue
        dst_cam = dst_videos / cam_name
        dst_cam.mkdir()
        mp4_files = sorted(cam_dir.rglob("*.mp4"))
        print(f"[info] processing {len(mp4_files)} videos of {cam_name} with codec={args.codec}...")
        for i, mp4 in enumerate(mp4_files, 1):
            rel = mp4.relative_to(cam_dir)
            out = dst_cam / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            print(f"  [{i}/{len(mp4_files)}] {rel}")
            run_ffmpeg(mp4, out, vf, enc, args.dry_run)

    print(f"[done] created {dst_dir}")


if __name__ == "__main__":
    main()
