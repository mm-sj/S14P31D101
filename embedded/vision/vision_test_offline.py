"""카메라 없이 저장된 프레임 데이터로 3D 좌표 변환 테스트.

vision_capture.py로 캡처한 데이터를 사용합니다.

사용법:
    python -m vision.vision_test_offline
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from vision.vision_detector import YoloDetector, deproject_pixel_to_point

DATA_DIR = Path(__file__).parent / "calibration_data"


class OfflineDepthFrame:
    """저장된 depth numpy 배열을 depth_frame처럼 사용하는 래퍼."""

    def __init__(self, depth_array: np.ndarray, depth_scale: float) -> None:
        self._depth = depth_array
        self._scale = depth_scale

    def get_distance(self, x: int, y: int) -> float:
        h, w = self._depth.shape
        if 0 <= x < w and 0 <= y < h:
            return float(self._depth[y, x]) * self._scale
        return 0.0

    def get_width(self) -> int:
        return self._depth.shape[1]

    def get_height(self) -> int:
        return self._depth.shape[0]


class OfflineIntrinsics:
    """저장된 intrinsics JSON을 pyrealsense2 intrinsics처럼 사용하는 래퍼."""

    def __init__(self, data: dict) -> None:
        self.width = data["width"]
        self.height = data["height"]
        self.fx = data["fx"]
        self.fy = data["fy"]
        self.ppx = data["ppx"]
        self.ppy = data["ppy"]
        self.coeffs = data["coeffs"]


def main() -> None:
    cal_path = DATA_DIR / "calibration.json"
    if not cal_path.exists():
        print(f"캘리브레이션 데이터 없음: {cal_path}")
        print("먼저 Jetson에서 capture_calibration.py를 실행하세요.")
        return

    with open(cal_path) as f:
        cal = json.load(f)

    intrinsics = OfflineIntrinsics(cal["depth_intrinsics"])
    depth_scale = cal["depth_scale"]
    frames = cal["frames"]

    if not frames:
        print("저장된 프레임이 없습니다.")
        return

    detector = YoloDetector(confidence=0.25, deproject_fn=deproject_pixel_to_point)

    print(f"intrinsics: fx={intrinsics.fx:.2f} fy={intrinsics.fy:.2f} "
          f"ppx={intrinsics.ppx:.2f} ppy={intrinsics.ppy:.2f}")
    print(f"depth_scale: {depth_scale}")
    print(f"프레임 {len(frames)}장 로드\n")

    for i, frame_info in enumerate(frames):
        color_path = DATA_DIR / frame_info["color"]
        depth_path = DATA_DIR / frame_info["depth"]

        color_image = cv2.imread(str(color_path))
        depth_array = np.load(str(depth_path))

        if color_image is None:
            print(f"[{i}] color 이미지 로드 실패: {color_path}")
            continue

        depth_frame = OfflineDepthFrame(depth_array, depth_scale)

        detections = detector.detect(
            color_image,
            depth_frame=depth_frame,
            depth_intrinsics=intrinsics,
        )

        print(f"--- 프레임 {i} ---")
        if not detections:
            print("  감지된 물체 없음")
            continue

        for det in detections:
            pos = det.position_3d
            if pos:
                print(f"  {det.name} ({det.confidence:.0%}) → "
                      f"x={pos['x']:.3f}m y={pos['y']:.3f}m z={pos['z']:.3f}m")
            else:
                print(f"  {det.name} ({det.confidence:.0%}) → 3D 좌표 없음")

        # 시각화
        from vision.vision_camera import draw_detections
        draw_detections(color_image, detections)
        cv2.imshow(f"Frame {i}", color_image)
        print("  (아무 키나 누르면 다음 프레임)")
        cv2.waitKey(0)

    cv2.destroyAllWindows()
    print("\n테스트 완료")


if __name__ == "__main__":
    main()
