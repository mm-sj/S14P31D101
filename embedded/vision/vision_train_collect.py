"""YOLO 파인튜닝용 데이터 수집 스크립트.

D456 카메라로 클래스별 이미지를 수집합니다.
미리보기 화면에서 Enter로 캡처, q로 종료.

사용법:
    python -m vision.vision_collect --class stapler
    python -m vision.vision_collect --class stapler --count 50
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

DATASET_DIR = Path(__file__).parent / "dataset"


def collect(class_name: str, count: int = 50) -> None:
    import cv2
    import pyrealsense2 as rs

    # 저장 디렉토리
    images_dir = DATASET_DIR / "images" / class_name
    images_dir.mkdir(parents=True, exist_ok=True)

    # 기존 파일 수 확인 (이어서 수집 가능)
    existing = len(list(images_dir.glob("*.jpg")))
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
    print(f"\n[{class_name}] {count}장 수집 시작 (Enter: 캡처 | q: 종료)\n")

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
                f"[{class_name}] {saved - existing}/{count} | Enter: capture | q: quit",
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
                filename = f"{class_name}_{saved:04d}.jpg"
                cv2.imwrite(str(images_dir / filename), color_image)
                saved += 1
                print(f"  [{saved - existing}/{count}] {filename}")

    finally:
        pipeline.stop()
        cv2.destroyAllWindows()

    total = saved - existing
    print(f"\n완료: {class_name} {total}장 저장 → {images_dir}")
    print(f"  전체 누적: {saved}장")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="YOLO 파인튜닝용 데이터 수집")
    parser.add_argument("--class", dest="class_name", required=True, help="수집할 클래스명 (예: stapler)")
    parser.add_argument("--count", type=int, default=50, help="수집할 장수 (기본: 50)")
    args = parser.parse_args()
    collect(class_name=args.class_name, count=args.count)
