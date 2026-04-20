"""YOLO 파인튜닝용 데이터 수집 스크립트.

D456 카메라로 클래스별 이미지를 수집합니다.
미리보기 화면에서 Enter로 캡처, q로 종료.

사용법:
    python -m vision.vision_collect --class stapler
    python -m vision.vision_collect --class stapler --count 50
"""

from __future__ import annotations

import argparse
import platform
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

DATASET_DIR = Path(__file__).parent / "dataset"
IMAGES_DIR = DATASET_DIR / "images" / "train"
LABELS_DIR = DATASET_DIR / "labels" / "train"

CLASSES = [
    "car_key",
    "cell_phone",
    "cup",
    "glasses",
    "keyboard",
    "laptop_stand",
    "magsafe_charger",
    "mouse",
    "power_bank",
    "smartwatch",
    "towel",
    "wallet",
    "wireless_earbuds",
]

STAGES = ["bg", "solo", "real"]

if platform.system() == "Windows":
    FONT_PATH = "C:/Windows/Fonts/malgun.ttf"
else:
    FONT_PATH = "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"


@lru_cache(maxsize=8)
def _get_font(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(FONT_PATH, size)


def put_korean(
    image: np.ndarray,
    text: str,
    pos: tuple[int, int],
    color: tuple[int, int, int] = (0, 255, 0),
    size: int = 20,
) -> np.ndarray:
    """한글 텍스트를 이미지에 그립니다. color는 OpenCV 규약(BGR)."""
    import cv2
    from PIL import Image, ImageDraw

    pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    ImageDraw.Draw(pil).text(
        pos, text, font=_get_font(size), fill=(color[2], color[1], color[0])
    )
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def build_filename(class_name: str, stage: str, idx: int, ext: str = ".jpg") -> str:
    """YOLO 수집용 파일명: {class}_{stage}_{idx:03d}_{YYYYMMDD_HHMMSS}{ext}"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{class_name}_{stage}_{idx:03d}_{ts}{ext}"


def count_existing(class_name: str, stage: str) -> int:
    """해당 class+stage의 기존 저장 수."""
    return len(list(IMAGES_DIR.glob(f"{class_name}_{stage}_*.jpg")))


def collect(class_name: str, stage: str = "solo", count: int = 50) -> None:
    import cv2
    import pyrealsense2 as rs

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    LABELS_DIR.mkdir(parents=True, exist_ok=True)

    existing = count_existing(class_name, stage)
    if existing > 0:
        print(f"기존 {existing}장 발견 → {existing}번부터 이어서 수집")

    # 카메라 설정
    pipeline = rs.pipeline()
    config = rs.config()
    config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
    config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)

    profile = pipeline.start(config)
    align = rs.align(rs.stream.color)

    saved = existing
    target = existing + count
    print(f"\n[{class_name}/{stage}] {count}장 수집 시작 (Enter: 캡처 | q: 종료)\n")

    try:
        while saved < target:
            frames = pipeline.wait_for_frames()
            aligned = align.process(frames)

            color_frame = aligned.get_color_frame()
            depth_frame = aligned.get_depth_frame()
            if not color_frame or not depth_frame:
                continue

            color_image = np.asanyarray(color_frame.get_data())
            depth_array = np.asanyarray(depth_frame.get_data())

            # 미리보기
            depth_colormap = cv2.applyColorMap(
                cv2.convertScaleAbs(depth_array, alpha=0.15),
                cv2.COLORMAP_JET,
            )
            preview = np.hstack((color_image, depth_colormap))
            cv2.putText(
                preview,
                f"[{class_name}/{stage}] {saved - existing}/{count} | Enter: capture | q: quit",
                (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 0),
                2,
            )
            cv2.imshow("Data Collection", preview)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == 13:  # Enter
                filename = build_filename(class_name, stage, saved)
                cv2.imwrite(str(IMAGES_DIR / filename), color_image)
                saved += 1
                print(f"  [{saved - existing}/{count}] {filename}")

    finally:
        pipeline.stop()
        cv2.destroyAllWindows()

    total = saved - existing
    print(f"\n완료: {class_name}/{stage} {total}장 저장 → {IMAGES_DIR}")
    print(f"  해당 class/stage 누적: {saved}장")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="YOLO 파인튜닝용 데이터 수집")
    parser.add_argument("--class", dest="class_name", required=True, choices=CLASSES, help="수집할 클래스명")
    parser.add_argument("--stage", default="solo", choices=STAGES, help="수집 단계 (기본: solo)")
    parser.add_argument("--count", type=int, default=50, help="수집할 장수 (기본: 50)")
    args = parser.parse_args()
    collect(class_name=args.class_name, stage=args.stage, count=args.count)
