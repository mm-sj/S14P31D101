"""D456 캘리브레이션 데이터 캡처 스크립트.

카메라에서 intrinsics를 추출하고, 테스트용 샘플 프레임을 저장합니다.
저장된 데이터로 카메라 없이도 3D 좌표 변환 로직을 테스트할 수 있습니다.

사용법:
    python -m vision.capture_calibration          # 기본 10프레임
    python -m vision.capture_calibration --frames 20  # 20프레임
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

OUTPUT_DIR = Path(__file__).parent / "calibration_data"


def capture(num_frames: int = 10) -> None:
    import pyrealsense2 as rs

    pipeline = rs.pipeline()
    config = rs.config()
    config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
    config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)

    profile = pipeline.start(config)
    align = rs.align(rs.stream.color)

    # intrinsics 추출
    depth_stream = profile.get_stream(rs.stream.depth)
    color_stream = profile.get_stream(rs.stream.color)
    depth_intr = depth_stream.as_video_stream_profile().get_intrinsics()
    color_intr = color_stream.as_video_stream_profile().get_intrinsics()
    depth_sensor = profile.get_device().first_depth_sensor()
    depth_scale = depth_sensor.get_depth_scale()

    # 저장 디렉토리 생성
    frames_dir = OUTPUT_DIR / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    # intrinsics JSON 저장
    calibration = {
        "depth_intrinsics": {
            "width": depth_intr.width,
            "height": depth_intr.height,
            "fx": depth_intr.fx,
            "fy": depth_intr.fy,
            "ppx": depth_intr.ppx,
            "ppy": depth_intr.ppy,
            "coeffs": list(depth_intr.coeffs),
        },
        "color_intrinsics": {
            "width": color_intr.width,
            "height": color_intr.height,
            "fx": color_intr.fx,
            "fy": color_intr.fy,
            "ppx": color_intr.ppx,
            "ppy": color_intr.ppy,
            "coeffs": list(color_intr.coeffs),
        },
        "depth_scale": depth_scale,
        "frames": [],
    }

    print(f"depth intrinsics: fx={depth_intr.fx:.2f} fy={depth_intr.fy:.2f} "
          f"ppx={depth_intr.ppx:.2f} ppy={depth_intr.ppy:.2f}")
    print(f"depth scale: {depth_scale}")
    print(f"\n{num_frames}프레임 캡처 시작... (s: 저장, q: 종료)\n")

    import cv2

    saved = 0
    try:
        while saved < num_frames:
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
                cv2.convertScaleAbs(depth_array, alpha=0.03),
                cv2.COLORMAP_JET,
            )
            preview = np.hstack((color_image, depth_colormap))
            cv2.putText(preview, f"saved: {saved}/{num_frames} | s: save | q: quit",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            cv2.imshow("Calibration Capture", preview)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("s"):
                color_path = f"frames/color_{saved:03d}.png"
                depth_path = f"frames/depth_{saved:03d}.npy"

                cv2.imwrite(str(OUTPUT_DIR / color_path), color_image)
                np.save(str(OUTPUT_DIR / depth_path), depth_array)

                calibration["frames"].append({
                    "color": color_path,
                    "depth": depth_path,
                })
                saved += 1
                print(f"  [{saved}/{num_frames}] 저장 완료")

    finally:
        pipeline.stop()
        cv2.destroyAllWindows()

    # JSON 저장
    json_path = OUTPUT_DIR / "calibration.json"
    with open(json_path, "w") as f:
        json.dump(calibration, f, indent=2)

    print(f"\n완료: {saved}프레임 저장")
    print(f"  intrinsics + 프레임 목록 → {json_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="D456 캘리브레이션 데이터 캡처")
    parser.add_argument("--frames", type=int, default=10, help="캡처할 프레임 수 (기본: 10)")
    args = parser.parse_args()
    capture(num_frames=args.frames)
