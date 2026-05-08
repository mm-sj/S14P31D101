from __future__ import annotations

import os

import numpy as np
import cv2

from vision.vision_detector import YoloDetector, DetectedObject


class RealsenseCamera:
    """Intel RealSense D456 카메라 래퍼.

    RGB + Depth 스트림을 관리하고, YoloDetector와 연동하여
    기획서의 perception 데이터를 생성합니다.

    pyrealsense2는 Linux 전용이므로 import를 런타임에 수행합니다.
    """

    def __init__(
        self,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
    ) -> None:
        import pyrealsense2 as rs

        self._rs = rs
        self._width = width
        self._height = height

        self._pipeline = rs.pipeline()
        self._config = rs.config()
        # 같은 USB 버스에 D405 가 함께 붙어있으면 시리얼 미지정 시 D456 대신
        # D405 가 잡혀 'Device or resource busy' 가 나므로 명시 매핑.
        serial = os.getenv("D456_SERIAL", "248622302354")
        if serial:
            self._config.enable_device(serial)
        self._config.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)
        self._config.enable_stream(rs.stream.depth, width, height, rs.format.z16, fps)

        self._colorizer = rs.colorizer()
        self._align = rs.align(rs.stream.color)

        self._profile = None
        self._depth_intrinsics = None

    def start(self) -> None:
        self._profile = self._pipeline.start(self._config)
        depth_stream = self._profile.get_stream(self._rs.stream.depth)
        self._depth_intrinsics = depth_stream.as_video_stream_profile().get_intrinsics()

    def stop(self) -> None:
        try:
            self._pipeline.stop()
        except Exception:
            pass

    def read(self, timeout_ms: int = 3000) -> tuple[np.ndarray, np.ndarray, object] | None:
        """프레임 한 쌍을 읽어 (color_image, depth_colormap, depth_frame) 반환.

        프레임 드랍 또는 타임아웃 시 None 반환.
        """
        try:
            frames = self._pipeline.wait_for_frames(timeout_ms=timeout_ms)
        except Exception:
            return None
        aligned = self._align.process(frames)

        color_frame = aligned.get_color_frame()
        depth_frame = aligned.get_depth_frame()

        if not color_frame or not depth_frame:
            return None

        color_image = np.asanyarray(color_frame.get_data())
        depth_colormap = np.asanyarray(self._colorizer.colorize(depth_frame).get_data())

        return color_image, depth_colormap, depth_frame

    @property
    def depth_intrinsics(self):
        return self._depth_intrinsics

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height


def draw_detections(
    image: np.ndarray,
    detections: list[DetectedObject],
    color: tuple[int, int, int] = (0, 255, 0),
) -> np.ndarray:
    """감지 결과를 이미지 위에 그립니다."""
    for det in detections:
        x1, y1, x2, y2 = det.bbox
        cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)

        dist_text = ""
        if det.position_3d:
            dist_cm = det.position_3d["z"] * 100
            dist_text = f" {dist_cm:.1f}cm"

        text = f"{det.name} {det.confidence:.0%}{dist_text}"
        cv2.putText(image, text, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

    return image


def draw_masks(
    image: np.ndarray,
    masks: list[np.ndarray],
    overlay_color: np.ndarray = np.array([0, 255, 0]),
    alpha: float = 0.4,
) -> np.ndarray:
    """세그멘테이션 마스크를 반투명 오버레이."""
    h, w = image.shape[:2]
    for mask in masks:
        mask_resized = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        region = mask_resized > 0.5
        image[region] = (image[region] * (1 - alpha) + overlay_color * alpha).astype(np.uint8)
    return image


# ----------------------------------------------------------------------
# 단독 실행: 기존 camera.py와 동일한 동작 (디버그/데모용)
# ----------------------------------------------------------------------

def main() -> None:
    camera = RealsenseCamera()
    detector = YoloDetector(det_model="vision/best_seg.pt", seg_model="vision/best_seg.pt")

    camera.start()

    try:
        cv2.namedWindow("Jabis Vision")

        while True:
            frame_data = camera.read()
            if frame_data is None:
                continue

            color_image, depth_colormap, depth_frame = frame_data

            detections = detector.detect(
                color_image,
                depth_frame=depth_frame,
                depth_intrinsics=camera.depth_intrinsics,
            )

            if detector.mode == YoloDetector.JARVIS:
                for det in detections:
                    x1, y1 = det.bbox[0], det.bbox[1]
                    dist_text = f" {det.position_3d['z']*100:.1f}cm" if det.position_3d else ""
                    text = f"{det.name} {det.confidence:.0%}{dist_text}"
                    cv2.putText(color_image, text, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
            else:
                draw_detections(color_image, detections)

            if detector.mode == YoloDetector.JARVIS:
                masks = detector.get_masks(color_image)
                if masks:
                    draw_masks(color_image, masks)

            mode_text = "JARVIS MODE (seg)" if detector.mode == YoloDetector.JARVIS else "NORMAL MODE (det)"
            mode_color = (0, 0, 255) if detector.mode == YoloDetector.JARVIS else (0, 255, 0)
            cv2.putText(color_image, mode_text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, mode_color, 2)
            cv2.putText(color_image, "v: JARVIS | n: NORMAL | q: QUIT", (10, 465), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

            images = np.hstack((color_image, depth_colormap))
            cv2.imshow("Jabis Vision", images)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("v"):
                detector.set_mode(YoloDetector.JARVIS)
                print(">>> JARVIS MODE ON (segmentation)")
            elif key == ord("n"):
                detector.set_mode(YoloDetector.NORMAL)
                print(">>> NORMAL MODE (detection)")

    finally:
        camera.stop()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
