from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TypedDict

import numpy as np
from ultralytics import YOLO


def _rs_deproject(intrinsics, pixel: list, distance: float) -> list[float]:
    """pyrealsense2를 사용한 3D 변환 (카메라 연결 시 기본값)."""
    import pyrealsense2 as rs
    return rs.rs2_deproject_pixel_to_point(intrinsics, pixel, distance)


def deproject_pixel_to_point(intrinsics, pixel: list, distance: float) -> list[float]:
    """오프라인용 3D 변환 (카메라 없이 사용)."""
    x = (pixel[0] - intrinsics.ppx) / intrinsics.fx * distance
    y = (pixel[1] - intrinsics.ppy) / intrinsics.fy * distance
    z = distance
    return [x, y, z]


class RegisteredObject(TypedDict):
    name: str
    class_id: int
    home_position: dict[str, float]
    threshold: float


@dataclass
class DetectedObject:
    """기획서 perception.objects 한 건에 대응."""

    object_id: str
    name: str
    class_id: int
    confidence: float
    bbox: list[int]  # [x1, y1, x2, y2]
    position_3d: dict[str, float] | None = None  # {x, y, z} 미터
    size_3d: dict[str, float] | None = None       # {h} 미터 (cam_h - z)
    home_position: dict[str, float] | None = None
    is_displaced: bool = False

    def to_dict(self) -> dict:
        """인터페이스 명세서 v7 perception.objects 포맷으로 변환."""
        return {
            "object_id": self.object_id,
            "name": self.name,
            "confidence": self.confidence,
            "bbox": self.bbox,
            "position_3d": self.position_3d,
            "size_3d": self.size_3d,
            "is_displaced": self.is_displaced,
        }


def build_perception_json(detections: list[DetectedObject]) -> dict:
    """기획서 7절 perception JSON 통합 출력 포맷 생성."""
    return {
        "type": "perception",
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "objects": [det.to_dict() for det in detections],
    }


class YoloDetector:
    """YOLO 기반 물체 감지기.

    - NORMAL 모드: yolov8n.pt (detection)
    - JARVIS 모드: yolov8n-seg.pt (segmentation)
    """

    NORMAL = "normal"
    JARVIS = "jarvis"

    def __init__(
        self,
        det_model: str = "yolov8n.pt",
        seg_model: str = "yolov8n-seg.pt",
        confidence: float = 0.5,
        displacement_threshold: float = 0.10,
        deproject_fn: Callable | None = None,
        cam_h: float = 0.55,
    ) -> None:
        self._det_model_path = det_model
        self._seg_model_path = seg_model
        self._confidence = confidence
        self._displacement_threshold = displacement_threshold
        self._deproject_fn = deproject_fn or _rs_deproject
        self._cam_h = cam_h  # 카메라 마운트 높이 (m), size_3d.h = cam_h - z 계산에 사용

        self._models: dict[str, YOLO] = {}
        self._mode = self.NORMAL
        self._model: YOLO = self._load_model(self.NORMAL)
        self._last_results = None

        # object_id → home_position 매핑 (등록된 물체)
        self._registry: dict[str, RegisteredObject] = {}

    # ------------------------------------------------------------------
    # 모델 관리
    # ------------------------------------------------------------------

    def _load_model(self, mode: str) -> YOLO:
        if mode not in self._models:
            path = self._seg_model_path if mode == self.JARVIS else self._det_model_path
            import os
            if not os.path.exists(path):
                raise FileNotFoundError(f"YOLO 모델 파일 없음: {path} (mode={mode})")
            self._models[mode] = YOLO(path)
        return self._models[mode]

    def set_mode(self, mode: str) -> None:
        if mode not in (self.NORMAL, self.JARVIS):
            raise ValueError(f"Unknown mode: {mode}")
        old_mode = self._mode
        try:
            self._model = self._load_model(mode)
            self._mode = mode
        except Exception:
            # 모델 로딩 실패 시 이전 모드 유지
            self._mode = old_mode
            raise

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def model_names(self) -> dict[int, str]:
        return self._model.names

    # ------------------------------------------------------------------
    # 물체 등록 (home_position 관리)
    # ------------------------------------------------------------------

    def register_object(
        self,
        object_id: str,
        name: str,
        class_id: int,
        home_position: dict[str, float],
        displacement_threshold: float | None = None,
    ) -> None:
        self._registry[object_id] = {
            "name": name,
            "class_id": class_id,
            "home_position": home_position,
            "threshold": displacement_threshold if displacement_threshold is not None else self._displacement_threshold,
        }

    def unregister_object(self, object_id: str) -> None:
        self._registry.pop(object_id, None)

    # ------------------------------------------------------------------
    # 감지
    # ------------------------------------------------------------------

    def detect(
        self,
        color_image: np.ndarray,
        depth_frame=None,
        depth_intrinsics=None,
    ) -> list[DetectedObject]:
        """프레임에서 물체를 감지하고 DetectedObject 리스트를 반환.

        Args:
            color_image: BGR numpy 배열 (H, W, 3)
            depth_frame: pyrealsense2 depth frame (있으면 3D 좌표 계산)
            depth_intrinsics: rs2 intrinsics (depth_frame과 함께 사용)
        """
        results = self._model(color_image, conf=self._confidence, verbose=False, device=0)
        self._last_results = results
        detections: list[DetectedObject] = []
        matched_ids: set[str] = set()

        if not results or not results[0].boxes:
            return detections

        for box in results[0].boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            cls_id = int(box.cls[0])
            label = self._model.names[cls_id]
            conf = float(box.conf[0])

            # 3D 좌표 계산
            position_3d = None
            size_3d = None
            if depth_frame is not None:
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                distance = self._get_stable_distance(depth_frame, cx, cy)
                if distance > 0 and depth_intrinsics is not None:
                    point = self._deproject_fn(
                        depth_intrinsics, [cx, cy], distance
                    )
                    position_3d = {
                        "x": round(point[0], 4),
                        "y": round(point[1], 4),
                        "z": round(point[2], 4),
                    }
                elif distance > 0:
                    position_3d = {"x": 0.0, "y": 0.0, "z": round(distance, 4)}

                # 물체 높이: 카메라 마운트 높이 - depth(z)
                if position_3d is not None:
                    h = round(max(0.0, self._cam_h - position_3d["z"]), 4)
                    size_3d = {"h": h}

            # 등록된 물체 매칭 + 변위 판정
            matched_id, home_pos, displaced = self._match_registered(
                cls_id, position_3d, exclude=matched_ids
            )
            if matched_id:
                matched_ids.add(matched_id)

            detections.append(
                DetectedObject(
                    object_id=matched_id or f"unknown_{cls_id}_{len(detections)}",
                    name=label,
                    class_id=cls_id,
                    confidence=round(conf, 4),
                    bbox=[x1, y1, x2, y2],
                    position_3d=position_3d,
                    size_3d=size_3d,
                    home_position=home_pos,
                    is_displaced=displaced,
                )
            )

        return detections

    def get_masks(self, color_image: np.ndarray) -> list[np.ndarray] | None:
        """JARVIS 모드에서 세그멘테이션 마스크 반환. detect() 결과를 재사용."""
        if self._mode != self.JARVIS:
            return None
        results = self._last_results
        if results is None:
            results = self._model(color_image, conf=self._confidence, verbose=False, device=0)
        if results and results[0].masks is not None:
            return [mask.cpu().numpy() for mask in results[0].masks.data]
        return None

    # ------------------------------------------------------------------
    # 내부 헬퍼
    # ------------------------------------------------------------------

    @staticmethod
    def _get_stable_distance(depth_frame, cx: int, cy: int, radius: int = 3) -> float:
        """중심 주변 픽셀의 중앙값으로 안정적인 거리 반환."""
        w = depth_frame.get_width()
        h = depth_frame.get_height()
        distances = []
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < w and 0 <= ny < h:
                    d = depth_frame.get_distance(nx, ny)
                    if d > 0:
                        distances.append(d)
        if not distances:
            return 0.0
        distances.sort()
        return distances[len(distances) // 2]

    def _match_registered(
        self, cls_id: int, position_3d: dict[str, float] | None,
        exclude: set[str] | None = None,
    ) -> tuple[str | None, dict[str, float] | None, bool]:
        """등록된 물체 중 class_id가 같고 가장 가까운 것을 매칭."""
        best_id = None
        best_home = None
        best_dist = float("inf")
        exclude = exclude or set()

        for obj_id, info in self._registry.items():
            if obj_id in exclude:
                continue
            if info["class_id"] != cls_id:
                continue

            if position_3d is None or info["home_position"] is None:
                if best_id is None:
                    best_id = obj_id
                    best_home = info["home_position"]
                continue

            hp = info["home_position"]
            dist = (
                (position_3d["x"] - hp["x"]) ** 2
                + (position_3d["y"] - hp["y"]) ** 2
                + (position_3d["z"] - hp["z"]) ** 2
            ) ** 0.5

            if dist < best_dist:
                best_dist = dist
                best_id = obj_id
                best_home = hp

        displaced = False
        if best_id is not None and best_dist != float("inf"):
            threshold = self._registry[best_id]["threshold"]
            displaced = best_dist > threshold

        return best_id, best_home, displaced
