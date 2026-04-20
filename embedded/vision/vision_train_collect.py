"""YOLO 파인튜닝용 데이터 수집 스크립트.

D456 카메라로 클래스별 이미지를 수집합니다. YOLO 표준 포맷으로 저장:
  dataset/images/train/{class}_{stage}_{idx}_{timestamp}.jpg
  dataset/labels/train/*.txt   (bg 단계는 빈 파일 자동 생성)
  dataset/data.yaml            (종료 시 자동 갱신)

조작키:
  Enter  캡처
  n      다음 stage (solo → real → bg → solo ...)
  c      다음 class
  q      종료

사용법:
    python -m vision.vision_train_collect
    python -m vision.vision_train_collect --class cup --stage solo
    python -m vision.vision_train_collect --count 100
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

STAGE_GUIDE = {
    "bg": "배경만 (물체 없이 빈 책상)",
    "solo": "물체 단독 (간단한 배경)",
    "real": "실전 배치 (책상 위 여러 물체와 함께)",
}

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


def write_data_yaml() -> Path:
    """dataset/data.yaml 생성. 상대경로라 폴더 이동해도 안전."""
    yaml_path = DATASET_DIR / "data.yaml"
    lines = [
        "path: .",
        "train: images/train",
        "val: images/val",
        "",
        "names:",
    ]
    for i, name in enumerate(CLASSES):
        lines.append(f"  {i}: {name}")
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return yaml_path


def collect(class_name: str, stage: str = "solo", count: int = 50) -> None:
    import cv2
    import pyrealsense2 as rs

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    LABELS_DIR.mkdir(parents=True, exist_ok=True)

    # 카메라 설정
    pipeline = rs.pipeline()
    config = rs.config()
    config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
    config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)

    pipeline.start(config)
    align = rs.align(rs.stream.color)

    cls_idx = CLASSES.index(class_name)
    stg_idx = STAGES.index(stage)
    current_class = CLASSES[cls_idx]
    current_stage = STAGES[stg_idx]
    saved = count_existing(current_class, current_stage)
    session_captured = 0

    print(
        f"\n수집 시작 | Enter: 캡처 | n: 다음 stage | c: 다음 class | q: 종료\n"
        f"시작: [{current_class}/{current_stage}] 누적 {saved}장 (권장 {count}장)\n"
    )

    try:
        while True:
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
            status = f"클래스: {current_class}    단계: {current_stage}    저장: {saved}  (권장 {count})"
            preview = put_korean(preview, status, (10, 8), color=(0, 255, 0), size=20)
            preview = put_korean(
                preview, STAGE_GUIDE[current_stage], (10, 38), color=(0, 255, 255), size=18
            )
            preview = put_korean(
                preview,
                "Enter=캡처   n=다음 stage   c=다음 class   q=종료",
                (10, preview.shape[0] - 28),
                color=(220, 220, 220),
                size=18,
            )
            cv2.imshow("Data Collection", preview)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("n"):
                stg_idx = (stg_idx + 1) % len(STAGES)
                current_stage = STAGES[stg_idx]
                saved = count_existing(current_class, current_stage)
                print(f"→ stage: {current_stage} (누적 {saved}장)")
            elif key == ord("c"):
                cls_idx = (cls_idx + 1) % len(CLASSES)
                current_class = CLASSES[cls_idx]
                saved = count_existing(current_class, current_stage)
                print(f"→ class: {current_class} (누적 {saved}장)")
            elif key == 13:  # Enter
                filename = build_filename(current_class, current_stage, saved)
                cv2.imwrite(str(IMAGES_DIR / filename), color_image)
                if current_stage == "bg":
                    # 배경 이미지는 YOLO에서 빈 라벨을 negative sample로 해석
                    label_path = LABELS_DIR / f"{Path(filename).stem}.txt"
                    label_path.touch()
                saved += 1
                session_captured += 1
                print(f"  [{current_class}/{current_stage} #{saved}] {filename}")

    finally:
        pipeline.stop()
        cv2.destroyAllWindows()

    yaml_path = write_data_yaml()
    print(f"\n종료: 이번 세션에서 {session_captured}장 저장 → {IMAGES_DIR}")
    print(f"data.yaml 갱신: {yaml_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="YOLO 파인튜닝용 데이터 수집")
    parser.add_argument(
        "--class", dest="class_name", default=CLASSES[0], choices=CLASSES,
        help=f"시작 클래스 (기본: {CLASSES[0]}). 실행 중 c로 다음 클래스 전환",
    )
    parser.add_argument(
        "--stage", default="solo", choices=STAGES,
        help="시작 단계 (기본: solo). 실행 중 n으로 다음 단계 전환",
    )
    parser.add_argument("--count", type=int, default=50, help="권장 수집 장수 (기본: 50)")
    args = parser.parse_args()
    collect(class_name=args.class_name, stage=args.stage, count=args.count)
