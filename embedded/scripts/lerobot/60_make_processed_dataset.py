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

기본 ROI (640x480, S14P31D101-368 Phase 2):
  - ROI = (x=120, y=80, w=400, h=320)  → 작업 영역만 잘라 480x640으로 resize
  - 검정 fill 영역 0, ImageNet 정규화 OOD 픽셀 0, ffmpeg crop+scale 단일 vf

사용 예:
  ./60_make_processed_dataset.py \\
      --src ssafy-d101/<dataset> \\
      --dst ssafy-d101/<dataset>_masked \\
      --mode mask

  ./60_make_processed_dataset.py \\
      --src ssafy-d101/<dataset> \\
      --dst ssafy-d101/<dataset>_cropped \\
      --mode crop

  ./60_make_processed_dataset.py \\
      --src ssafy-d101/<dataset> \\
      --dst ssafy-d101/<dataset>_roi \\
      --mode roi-crop-resize \\
      --roi 120 80 400 320 --target-shape 480 640

옵션:
  --codec av1|h264   기본 av1 (원본 codec 유지). h264는 인코딩 훨씬 빠름.
                     h264 선택 시 meta/info.json의 video.codec도 자동 수정.
  --crf <int>        기본 30 (av1) / 23 (h264)
  --roi X Y W H      roi-crop-resize 모드 ROI 좌표 (기본 120 80 400 320)
  --target-shape H W roi-crop-resize 모드 출력 해상도 (기본 480 640 = 원본 유지)
  --dry-run          실제 작업 없이 ffmpeg 명령만 출력
"""

import argparse
import json
import os
import shutil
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

# S14P31D101-368 (Phase 2): front-camera 작업 영역만 살리고 원본 해상도로 resize.
# crop+resize는 검정 fill 영역 0, OOD 픽셀 0, latency 0.33ms.
# ROI 4:3 (480:360) → 출력 640x480 (4:3) 비율 일치 → stretch 0 (Codex 5.5 xhigh 권고).
DEFAULT_ROI = {"x": 80, "y": 80, "w": 480, "h": 360}
DEFAULT_TARGET_HW = (480, 640)

# S14P31D101-368 Phase E (사용자 결정 2026-05-18):
# 절반 ROI = roi-center 안에서 가로 절반. task별 분기 (사용자 기준 왼팔/오른팔).
# ⚠️ 명명 = "사용자 기준" (카메라 시점과 좌우 반대):
#   - 사용자 오른팔 task → 카메라 왼쪽 영역 (image x=80~320) + 90° CCW
#   - 사용자 왼팔 task  → 카메라 오른쪽 영역 (image x=320~560) + 90° CW
# letterbox padding = ImageNet mean BGR.
HALF_ROI_LEFT = {"x": 320, "y": 80, "w": 240, "h": 360}   # 사용자 왼팔 task = 카메라 오른쪽
HALF_ROI_RIGHT = {"x": 80, "y": 80, "w": 240, "h": 360}   # 사용자 오른팔 task = 카메라 왼쪽
IMAGENET_MEAN_BGR = "0x677a83"   # ffmpeg color string = (103, 116, 123) BGR


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--src", required=True, help="source repo_id (e.g., ssafy-d101/foo)")
    p.add_argument("--dst", required=True, help="destination repo_id (e.g., ssafy-d101/foo_masked)")
    p.add_argument("--mode", required=True,
                   choices=["mask", "crop", "roi-crop-resize",
                            "roi-half-left", "roi-half-right"])
    p.add_argument("--root", default=str(DEFAULT_ROOT),
                   help=f"dataset root dir (default: {DEFAULT_ROOT})")
    p.add_argument("--codec", default="av1_nvenc",
                   choices=["av1", "av1_nvenc", "libsvtav1", "h264", "h264_nvenc"],
                   help="output codec (default: av1_nvenc — NVIDIA HW AV1, 측정 결과 best balance). "
                        "av1=libaom-av1 (느림, 검증용만), libsvtav1=LeRobot record default, "
                        "h264_nvenc=NVIDIA HW H264. 측정: docs/yolo_lerobot/samples/codec_comparison_summary.json")
    p.add_argument("--ffmpeg-bin", default=None,
                   help="ffmpeg binary path. 미지정 시 env FFMPEG_BIN 또는 system ffmpeg. "
                        "av1_nvenc/libsvtav1 는 system ffmpeg(Ubuntu 22.04 4.4.2)에 없음 → BtbN static 필요: "
                        "~/.local/bin/ffmpeg-static/bin/ffmpeg")
    p.add_argument("--crf", type=int, default=None,
                   help="encoder CRF (default: 30 av1, 23 h264)")
    p.add_argument("--roi", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                   default=[DEFAULT_ROI["x"], DEFAULT_ROI["y"],
                            DEFAULT_ROI["w"], DEFAULT_ROI["h"]],
                   help=f"roi-crop-resize 모드 ROI (default: {DEFAULT_ROI['x']} {DEFAULT_ROI['y']} {DEFAULT_ROI['w']} {DEFAULT_ROI['h']})")
    p.add_argument("--target-shape", nargs=2, type=int, metavar=("H", "W"),
                   default=list(DEFAULT_TARGET_HW),
                   help=f"roi-crop-resize 모드 출력 해상도 (default: {DEFAULT_TARGET_HW[0]} {DEFAULT_TARGET_HW[1]})")
    p.add_argument("--front-key", default=FRONT_KEY,
                   help="(single-camera 용 alias) --mask-keys 와 동시 사용 불가. 미지정 시 observation.images.front.")
    p.add_argument("--mask-keys", nargs='+', default=None,
                   help="mask/crop 적용 카메라 키들 (예: observation.images.left_front observation.images.right_front). "
                        "지정 시 --front-key 무시. bimanual / multi-front 케이스용.")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def build_filter(mode: str, roi: list[int] | None = None,
                 target_hw: list[int] | None = None) -> str:
    if mode == "mask":
        return ",".join(
            f"drawbox=x={b['x']}:y={b['y']}:w={b['w']}:h={b['h']}:color=black:t=fill"
            for b in DEFAULT_MASK_BOXES
        )
    if mode == "crop":
        return f"crop={DEFAULT_CROP['w']}:{DEFAULT_CROP['h']}:{DEFAULT_CROP['x']}:{DEFAULT_CROP['y']}"
    if mode == "roi-crop-resize":
        # ROI crop → target shape으로 bilinear resize (4:3 → 4:3 stretch 0)
        rx, ry, rw, rh = roi
        th, tw = target_hw
        return f"crop={rw}:{rh}:{rx}:{ry},scale={tw}:{th}:flags=bilinear"
    if mode in ("roi-half-left", "roi-half-right"):
        # 절반 crop → 90° 회전 → letterbox (ImageNet mean padding).
        # ⚠️ 사용자 기준 명명:
        #   roi-half-left  = 사용자 왼팔 task = 카메라 오른쪽 영역 + CW (transpose=1)
        #   roi-half-right = 사용자 오른팔 task = 카메라 왼쪽 영역 + CCW (transpose=2)
        # ffmpeg transpose: 0=90°CCW, 1=90°CW, 2=90°CCW flip, 3=90°CW flip
        if mode == "roi-half-left":
            r = HALF_ROI_LEFT   # 사용자 왼팔 = image right
            transpose = 1       # CW
        else:  # roi-half-right
            r = HALF_ROI_RIGHT  # 사용자 오른팔 = image left
            transpose = 2       # CCW
        th, tw = target_hw
        # crop 240x360 → transpose → 360x240 → scale to fit target (640x480 aspect 4:3)
        # 360x240 aspect 3:2 vs target 4:3 → scale by min(640/360, 480/240) = 1.33
        # → 480x320 (오타: 360*1.33=480, 240*1.33=320). 잠깐, target은 640x480 가로.
        # 다시: target_w=640, target_h=480. min(640/360, 480/240) = min(1.78, 2.0) = 1.78
        # → 360*1.78=640, 240*1.78=427. 위아래 padding (480-427)/2 = 26.5 ≈ 27px
        # ffmpeg pad: pad=width:height:x:y:color (input image centered)
        return (
            f"crop={r['w']}:{r['h']}:{r['x']}:{r['y']},"
            f"transpose={transpose},"
            f"scale={tw}:-2:flags=bilinear,"   # 가로 640 맞추고 세로는 비율 유지 (-2 = 짝수)
            f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color={IMAGENET_MEAN_BGR}"
        )
    raise ValueError(f"unknown mode: {mode}")


def encoder_args(codec: str, crf: int | None) -> list[str]:
    # -g (keyframe interval) 명시 필수 — S14P31D101-368 Phase 2 사고:
    # libaom-av1은 -g 안 주면 GOP 10,000+ frame 됨 → random seek 비용 폭발.
    # 사용자 결정 2026-05-18: -g 2 (LeRobot record default 와 동일).
    # → keyframe 매 2 frame, random seek 평균 1 frame 디코딩 (정상 LeRobot 패턴).
    #
    # codec 측정 결과 (la1 file-000 = 713 frame, ratio = ResNet18 feat 분포 격차):
    #   libaom-av1   ratio 0.256 ★    285s/file  → 7시간/lab1to4 ❌
    #   libsvtav1    ratio 0.602      10.9s/file → 18분/lab1to4
    #   av1_nvenc    ratio 0.489 ⭐    2.9s/file  → 5분/lab1to4 (default)
    #   h264_nvenc   ratio 0.609      1.0s/file  → 1.5분/lab1to4
    # 자세한 자료: docs/yolo_lerobot/samples/codec_comparison_summary.json
    if codec == "av1":
        return ["-c:v", "libaom-av1", "-crf", str(crf if crf is not None else 30),
                "-b:v", "0", "-cpu-used", "8", "-pix_fmt", "yuv420p",
                "-g", "2"]
    if codec == "av1_nvenc":
        # NVIDIA HW AV1: BtbN static ffmpeg 필요 (system ffmpeg 4.4.2 에 없음).
        # -bf 0 (no B-frames): -g 2 와 호환 위해 필수.
        return ["-c:v", "av1_nvenc", "-preset", "p4",
                "-rc", "vbr", "-cq", str(crf if crf is not None else 30),
                "-b:v", "0", "-bf", "0", "-pix_fmt", "yuv420p", "-g", "2"]
    if codec == "libsvtav1":
        # LeRobot record default. BtbN static ffmpeg 필요.
        # preset 8 = 가장 빠름 (0=느림/고품질, 13=빠름/저품질).
        return ["-c:v", "libsvtav1", "-crf", str(crf if crf is not None else 30),
                "-preset", "8", "-pix_fmt", "yuv420p", "-g", "2"]
    if codec == "h264_nvenc":
        # NVIDIA HW H264: cq=23 ≈ libx264 crf=23. -bf 0 필수.
        return ["-c:v", "h264_nvenc", "-preset", "p4",
                "-rc", "vbr", "-cq", str(crf if crf is not None else 23),
                "-b:v", "0", "-bf", "0", "-pix_fmt", "yuv420p", "-g", "2"]
    return ["-c:v", "libx264", "-preset", "fast",
            "-crf", str(crf if crf is not None else 23), "-pix_fmt", "yuv420p",
            "-g", "2"]


def resolve_ffmpeg_bin(arg: str | None) -> str:
    """ffmpeg binary 경로 결정. arg > env FFMPEG_BIN > BtbN static (있으면) > system ffmpeg."""
    if arg:
        return arg
    env_bin = os.environ.get("FFMPEG_BIN")
    if env_bin:
        return env_bin
    btbn = Path.home() / ".local" / "bin" / "ffmpeg-static" / "bin" / "ffmpeg"
    if btbn.exists():
        return str(btbn)
    return "ffmpeg"


def run_ffmpeg(src: Path, dst: Path, vf: str, enc: list[str], dry_run: bool,
               ffmpeg_bin: str = "ffmpeg") -> None:
    cmd = [ffmpeg_bin, "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, *enc, str(dst)]
    if dry_run:
        print(f"[dry-run] {' '.join(cmd)}")
        return
    subprocess.run(cmd, check=True)


def symlink_abs(src: Path, dst: Path) -> None:
    """단일 파일 공유 (info.json 등). HF hub push 가 잘 따라감."""
    os.symlink(os.path.abspath(src), dst)


def share_item(src: Path, dst: Path) -> None:
    """디렉토리는 항상 copytree (hub push 가 디렉토리 symlink 안 따라감 — 사고 가이드라인 #2).
    파일은 symlink (디스크 절약). S14P31D101-368 Task #22 후속.
    """
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=False)
    else:
        symlink_abs(src, dst)


def main() -> None:
    args = parse_args()
    src_dir = Path(args.root) / args.src
    dst_dir = Path(args.root) / args.dst

    if not src_dir.is_dir():
        sys.exit(f"[error] src not found: {src_dir}")
    if dst_dir.exists():
        sys.exit(f"[error] dst already exists: {dst_dir}")

    vf = build_filter(args.mode, roi=args.roi, target_hw=args.target_shape)
    enc = encoder_args(args.codec, args.crf)
    ffmpeg_bin = resolve_ffmpeg_bin(args.ffmpeg_bin)

    if args.mode == "crop":
        new_h, new_w = DEFAULT_CROP["h"], DEFAULT_CROP["w"]
    elif args.mode == "roi-crop-resize":
        new_h, new_w = args.target_shape[0], args.target_shape[1]
    else:
        new_h, new_w = 480, 640

    # info.json shape은 출력 해상도가 원본과 다를 때만 갱신 (roi-crop-resize는 보통 동일).
    # LeRobot info.json 의 video.codec 은 codec name (av1/h264) 단위 — 인코더 변형 통합.
    codec_family = "av1" if args.codec in ("av1", "av1_nvenc", "libsvtav1") else "h264"
    shape_changed = (new_h, new_w) != (480, 640)
    modify_info = shape_changed or (codec_family != "av1")

    target_keys = list(args.mask_keys) if args.mask_keys else [args.front_key]

    print(f"[info] src           = {src_dir}")
    print(f"[info] dst           = {dst_dir}")
    print(f"[info] mode          = {args.mode}")
    print(f"[info] codec         = {args.codec}")
    print(f"[info] ffmpeg        = {ffmpeg_bin}")
    print(f"[info] target keys   = {target_keys}")
    print(f"[info] new shape     = {new_h}x{new_w}")
    print(f"[info] info.json     = {'rewritten' if modify_info else 'symlinked (unchanged)'}")
    print(f"[info] vf filter     = {vf}")

    if args.dry_run:
        print("[dry-run] no changes will be made")
        return

    dst_dir.mkdir(parents=True)
    share_item(src_dir / "data", dst_dir / "data")    # 디렉토리 → cp (hub push 안전)

    (dst_dir / "meta").mkdir()
    src_meta = src_dir / "meta"
    for item in src_meta.iterdir():
        if item.name == "info.json" and modify_info:
            continue
        share_item(item, dst_dir / "meta" / item.name)  # episodes 디렉토리 → cp, .json/.parquet 파일 → symlink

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
            if codec_family != "av1":
                feat["info"]["video.codec"] = codec_family
        with open(dst_dir / "meta" / "info.json", "w") as f:
            json.dump(info, f, indent=2)

    src_videos = src_dir / "videos"
    dst_videos = dst_dir / "videos"
    dst_videos.mkdir()

    target_set = set(target_keys)
    for cam_dir in sorted(src_videos.iterdir()):
        cam_name = cam_dir.name
        if cam_name not in target_set:
            share_item(cam_dir, dst_videos / cam_name)   # wrist 등 비-target 카메라 디렉토리 → cp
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
            run_ffmpeg(mp4, out, vf, enc, args.dry_run, ffmpeg_bin=ffmpeg_bin)

    print(f"[done] created {dst_dir}")


if __name__ == "__main__":
    main()
