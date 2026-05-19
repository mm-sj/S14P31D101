"""포즈·얼굴 분석 모듈.

거북목·졸음 감지 프로토타입용.
- PoseDetector: YOLO-pose (ultralytics yolov8n-pose.pt) — 어깨·귀·눈 keypoint
- FaceAnalyzer: MediaPipe FaceMesh — EAR 기반 눈 깜빡임 카운트
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


# COCO 17 keypoint 중 사용할 인덱스
KP_NOSE = 0
KP_LEFT_EYE = 1
KP_RIGHT_EYE = 2
KP_LEFT_EAR = 3
KP_RIGHT_EAR = 4
KP_LEFT_SHOULDER = 5
KP_RIGHT_SHOULDER = 6


@dataclass
class Keypoint:
    x: float
    y: float
    confidence: float


@dataclass
class PoseLandmarks:
    """YOLO-pose 첫 번째 사람의 17 keypoint.

    raw: shape (17, 3) — (x, y, confidence)
    conf_threshold 미만은 named 접근 시 None 반환.
    """

    raw: np.ndarray
    conf_threshold: float = 0.3

    def _get(self, idx: int) -> Keypoint | None:
        x, y, c = self.raw[idx]
        if c < self.conf_threshold:
            return None
        return Keypoint(float(x), float(y), float(c))

    @property
    def nose(self) -> Keypoint | None:
        return self._get(KP_NOSE)

    @property
    def left_eye(self) -> Keypoint | None:
        return self._get(KP_LEFT_EYE)

    @property
    def right_eye(self) -> Keypoint | None:
        return self._get(KP_RIGHT_EYE)

    @property
    def left_ear(self) -> Keypoint | None:
        return self._get(KP_LEFT_EAR)

    @property
    def right_ear(self) -> Keypoint | None:
        return self._get(KP_RIGHT_EAR)

    @property
    def left_shoulder(self) -> Keypoint | None:
        return self._get(KP_LEFT_SHOULDER)

    @property
    def right_shoulder(self) -> Keypoint | None:
        return self._get(KP_RIGHT_SHOULDER)


class PoseDetector:
    def __init__(self, model_path: str = "yolov8n-pose.pt", conf: float = 0.5) -> None:
        import torch
        from ultralytics import YOLO

        self._model = YOLO(model_path)
        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        self._conf = conf

    def detect(self, image: np.ndarray) -> PoseLandmarks | None:
        results = self._model(image, conf=self._conf, verbose=False, device=self._device)
        if not results:
            return None
        result = results[0]
        if result.keypoints is None or result.keypoints.data is None:
            return None
        data = result.keypoints.data
        if len(data) == 0:
            return None
        kp = data[0].cpu().numpy()  # (17, 3)
        return PoseLandmarks(raw=kp)


# FaceMesh 468 landmark 중 눈 인덱스 (EAR 공식 p1~p6 순서)
LEFT_EYE_IDX = [33, 160, 158, 133, 153, 144]
RIGHT_EYE_IDX = [362, 385, 387, 263, 373, 380]

# MediaPipe Tasks API 모델 (face_landmarker). mp.solutions 제거된 0.10.x 대응.
FACE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
DEFAULT_FACE_MODEL_PATH = Path(__file__).parent / "face_landmarker.task"


def _ensure_face_model(path: Path) -> Path:
    if not path.exists():
        print(f"MediaPipe face_landmarker 모델 다운로드: {path}")
        urllib.request.urlretrieve(FACE_LANDMARKER_URL, path)
    return path


@dataclass
class FaceMetrics:
    ear: float
    is_eyes_closed: bool
    blink_count: int
    landmarks_px: np.ndarray | None = None  # (468, 2) float — (x, y) 픽셀 좌표
    head_pitch_deg: float | None = None     # 고개 앞뒤 기울기 (+면 숙임, -면 젖힘)
    head_yaw_deg: float | None = None       # 고개 좌우 회전
    head_roll_deg: float | None = None      # 고개 좌우 기울기


class FaceAnalyzer:
    """MediaPipe FaceLandmarker (Tasks API)로 EAR·blink 측정.

    blink 판정: EAR < threshold 상태가 min_closed_frames 이상 지속된 뒤
    다시 열릴 때 1회로 카운트 (상승 edge).
    """

    def __init__(
        self,
        ear_threshold: float = 0.2,
        min_closed_frames: int = 2,
        model_path: str | Path = DEFAULT_FACE_MODEL_PATH,
    ) -> None:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision as mp_vision

        model = _ensure_face_model(Path(model_path))
        options = mp_vision.FaceLandmarkerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(model)),
            num_faces=1,
            running_mode=mp_vision.RunningMode.IMAGE,
            # 거북목/고개 기울기 판정용 head pose 4x4 행렬 출력 켬
            output_facial_transformation_matrixes=True,
        )
        self._mp = mp
        self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)
        self._threshold = ear_threshold
        self._min_closed = min_closed_frames
        self._closed_frames = 0
        self._was_closed = False
        self._blink_count = 0

    def analyze(self, image: np.ndarray) -> FaceMetrics | None:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect(mp_image)
        if not result.face_landmarks:
            return None

        lm_list = result.face_landmarks[0]
        h, w = image.shape[:2]
        pts = np.array([(p.x * w, p.y * h) for p in lm_list])

        ear_l = self._ear(pts[LEFT_EYE_IDX])
        ear_r = self._ear(pts[RIGHT_EYE_IDX])
        ear = (ear_l + ear_r) / 2.0

        is_closed = ear < self._threshold
        if is_closed:
            self._closed_frames += 1
        else:
            if self._was_closed and self._closed_frames >= self._min_closed:
                self._blink_count += 1
            self._closed_frames = 0
        self._was_closed = is_closed

        # Head pose (pitch/yaw/roll) 추출
        pitch = yaw = roll = None
        matrices = getattr(result, "facial_transformation_matrixes", None)
        if matrices:
            m = np.asarray(matrices[0])  # 4x4
            pitch, yaw, roll = self._euler_from_matrix(m[:3, :3])

        return FaceMetrics(
            ear=ear,
            is_eyes_closed=is_closed,
            blink_count=self._blink_count,
            landmarks_px=pts,  # (468, 2) 전체 landmark 픽셀 좌표
            head_pitch_deg=pitch,
            head_yaw_deg=yaw,
            head_roll_deg=roll,
        )

    @staticmethod
    def _euler_from_matrix(R: np.ndarray) -> tuple[float, float, float]:
        """3x3 rotation matrix → (pitch, yaw, roll) in degrees.

        MediaPipe facial_transformation_matrix는 canonical face(정면 응시)를
        기준으로 검출된 얼굴로의 rigid transform. 이 회전을 XYZ Euler로 분해해
        pitch(앞뒤 끄덕임), yaw(좌우 회전), roll(좌우 기울기) 각도를 구한다.

        부호 규약은 MediaPipe 내부 좌표계를 따르므로, 절대값·대소 관계는
        실측으로 확인해 임계값을 정하는 것이 안전하다.
        """
        sy = float(np.sqrt(R[0, 0] ** 2 + R[1, 0] ** 2))
        if sy > 1e-6:
            pitch = float(np.degrees(np.arctan2(R[2, 1], R[2, 2])))
            yaw   = float(np.degrees(np.arctan2(-R[2, 0], sy)))
            roll  = float(np.degrees(np.arctan2(R[1, 0], R[0, 0])))
        else:
            pitch = float(np.degrees(np.arctan2(-R[1, 2], R[1, 1])))
            yaw   = float(np.degrees(np.arctan2(-R[2, 0], sy)))
            roll  = 0.0
        return pitch, yaw, roll

    def close(self) -> None:
        self._landmarker.close()

    @staticmethod
    def _ear(pts: np.ndarray) -> float:
        p1, p2, p3, p4, p5, p6 = pts
        vertical = np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)
        horizontal = 2.0 * np.linalg.norm(p1 - p4)
        if horizontal < 1e-6:
            return 0.0
        return float(vertical / horizontal)


# ══════════════════════════════════════════════════════════════════════
# MediaPipe Pose Landmarker (RGB만으로 3D world keypoints)
# ══════════════════════════════════════════════════════════════════════

POSE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
)
DEFAULT_POSE_MODEL_PATH = Path(__file__).parent / "pose_landmarker_lite.task"


def _ensure_pose_model(path: Path) -> Path:
    if not path.exists():
        print(f"MediaPipe pose_landmarker 모델 다운로드: {path}")
        urllib.request.urlretrieve(POSE_LANDMARKER_URL, path)
    return path


# MediaPipe Pose 33 landmark 중 자주 쓰는 인덱스
MP_NOSE = 0
MP_LEFT_EAR = 7
MP_RIGHT_EAR = 8
MP_LEFT_SHOULDER = 11
MP_RIGHT_SHOULDER = 12


@dataclass
class MPPose3D:
    """MediaPipe Pose 단일 landmark (3D)."""
    x: float
    y: float
    z: float
    visibility: float


@dataclass
class MPPoseLandmarks:
    """MediaPipe Pose 33 landmark 묶음.

    raw_world: hip 중앙 원점의 **미터 단위** 3D 좌표 (depth 카메라 없이 얻는 3D)
    raw_image: normalized image 좌표 (x, y ∈ [0,1])
    """

    raw_world: list[MPPose3D]
    raw_image: list[MPPose3D]
    vis_threshold: float = 0.5

    def _get_world(self, idx: int) -> MPPose3D | None:
        lm = self.raw_world[idx]
        if lm.visibility < self.vis_threshold:
            return None
        return lm

    @property
    def nose(self) -> MPPose3D | None:
        return self._get_world(MP_NOSE)

    @property
    def left_ear(self) -> MPPose3D | None:
        return self._get_world(MP_LEFT_EAR)

    @property
    def right_ear(self) -> MPPose3D | None:
        return self._get_world(MP_RIGHT_EAR)

    @property
    def left_shoulder(self) -> MPPose3D | None:
        return self._get_world(MP_LEFT_SHOULDER)

    @property
    def right_shoulder(self) -> MPPose3D | None:
        return self._get_world(MP_RIGHT_SHOULDER)


class MPPoseDetector:
    """MediaPipe Pose Landmarker (Tasks API).

    RGB만으로 33개 keypoint + 각각의 hip 원점 미터 단위 3D 좌표 추출.
    depth 카메라 없이 CVA 유사 각도 계산 가능.
    """

    def __init__(
        self,
        vis_threshold: float = 0.5,
        model_path: str | Path = DEFAULT_POSE_MODEL_PATH,
    ) -> None:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision as mp_vision

        model = _ensure_pose_model(Path(model_path))
        options = mp_vision.PoseLandmarkerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(model)),
            num_poses=1,
            running_mode=mp_vision.RunningMode.IMAGE,
        )
        self._mp = mp
        self._landmarker = mp_vision.PoseLandmarker.create_from_options(options)
        self._vis_threshold = vis_threshold

    def detect(self, image: np.ndarray) -> MPPoseLandmarks | None:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect(mp_image)
        if not result.pose_landmarks or not result.pose_world_landmarks:
            return None

        image_lm = result.pose_landmarks[0]
        world_lm = result.pose_world_landmarks[0]

        image_list = [MPPose3D(p.x, p.y, p.z, p.visibility) for p in image_lm]
        world_list = [MPPose3D(p.x, p.y, p.z, p.visibility) for p in world_lm]

        return MPPoseLandmarks(
            raw_world=world_list,
            raw_image=image_list,
            vis_threshold=self._vis_threshold,
        )

    def close(self) -> None:
        self._landmarker.close()
