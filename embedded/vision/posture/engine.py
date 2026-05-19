"""PostureEngine — 한 프레임을 자세 판정까지 처리하는 런타임 엔진.

구성 요소를 캡슐화:
    - YOLOv8-pose 검출
    - MediaPipe FaceMesh + Pose
    - 기하 계산 (CVA / forward offset / shoulder)
    - BaselineCalibrator (상태 보유)
    - classifier (base_status + resolve_main_status)

사용 예
------
    engine = PostureEngine(cam)
    engine.start_calibration(time.monotonic())
    while True:
        frame = cam.read()
        result = engine.process(frame, time.monotonic())
        if result is None:  # pose 미검출
            continue
        # result.main_status, result.pitch_deg, result.cva_mp_mean_deg ...

verify 스크립트, WebSocket 송신자, offline replay 등이 공통으로 사용.
"""

from __future__ import annotations

from vision.posture.calibrator import BaselineCalibrator
from vision.posture.classifier import base_status, resolve_main_status
from vision.posture.geometry import (
    compute_cva_3d,
    compute_cva_mp,
    compute_forward_offset,
    compute_shoulder_geometry,
    compute_shoulder_yaw_deg,
)
from vision.posture.types import PostureResult
from vision.vision_D405_camera import D405Camera
from vision.vision_pose import FaceAnalyzer, MPPoseDetector, PoseDetector


class PostureEngine:
    """D405 프레임 → PostureResult. calibrator 상태 보유."""

    def __init__(
        self,
        cam: D405Camera,
        model_path: str = "yolov8n-pose.pt",
        pose_conf: float = 0.4,
    ) -> None:
        self.cam = cam
        self.pose_detector = PoseDetector(model_path=model_path, conf=pose_conf)
        self.face_analyzer: FaceAnalyzer | None = None
        self.mp_pose_detector: MPPoseDetector | None = None
        self.calibrator = BaselineCalibrator()

    def enable_mediapipe(self) -> None:
        """FaceAnalyzer + MPPoseDetector lazy init. 이미 활성화된 경우 no-op."""
        if self.face_analyzer is None:
            self.face_analyzer = FaceAnalyzer()
        if self.mp_pose_detector is None:
            self.mp_pose_detector = MPPoseDetector()

    def disable_mediapipe(self) -> None:
        """FaceAnalyzer + MPPoseDetector 리소스 해제."""
        if self.face_analyzer is not None:
            self.face_analyzer.close()
            self.face_analyzer = None
        if self.mp_pose_detector is not None:
            self.mp_pose_detector.close()
            self.mp_pose_detector = None

    def start_calibration(self, now: float) -> None:
        """바른 자세 샘플링 시작 (이전 baseline 리셋)."""
        self.calibrator.start(now)

    def close(self) -> None:
        """MediaPipe 리소스 정리."""
        self.disable_mediapipe()

    def process(self, frame, now: float) -> PostureResult | None:
        """프레임 한 장을 처리해 PostureResult 반환. pose 미검출 시 None."""
        pose = self.pose_detector.detect(frame.color)
        if pose is None:
            return None

        fo_metrics     = compute_forward_offset(self.cam, frame, pose)
        cva_d_metrics  = compute_cva_3d(self.cam, frame, pose)
        mp_pose        = self.mp_pose_detector.detect(frame.color) if self.mp_pose_detector else None
        cva_mp_metrics = compute_cva_mp(mp_pose)
        face_metrics   = self.face_analyzer.analyze(frame.color) if self.face_analyzer else None

        shoulder_3d_mm, shoulder_px, shoulder_dist_px = (
            compute_shoulder_geometry(self.cam, frame, pose)
        )
        shoulder_yaw = compute_shoulder_yaw_deg(self.cam, frame, pose)
        head_yaw     = face_metrics.head_yaw_deg   if face_metrics else None
        pitch_cur    = face_metrics.head_pitch_deg if face_metrics else None
        cva_mp_cur   = cva_mp_metrics["cva_mean_deg"]

        # baseline 샘플링 (완료 순간 True 반환)
        calib_done = self.calibrator.update(
            now, pitch_cur, cva_mp_cur,
            shoulder_3d_mm, shoulder_px, shoulder_dist_px,
            head_yaw, shoulder_yaw,
        )

        lean_deg = self.calibrator.lean_angle_deg(shoulder_3d_mm, shoulder_px)
        yaw_gated = self.calibrator.is_yaw_gated(
            head_yaw, shoulder_yaw, shoulder_dist_px
        )
        distance_invalid = self.calibrator.is_distance_invalid(shoulder_3d_mm)

        base, base_mode = base_status(
            self.calibrator, pitch_cur, cva_mp_cur, cva_mp_metrics["status"]
        )
        main_status, main_mode = resolve_main_status(
            base, base_mode, lean_deg, yaw_gated, distance_invalid
        )

        return PostureResult(
            main_status=main_status,
            main_mode=main_mode,
            pose=pose,
            face_metrics=face_metrics,
            mp_pose=mp_pose,
            forward_offset_metrics=fo_metrics,
            cva_depth_metrics=cva_d_metrics,
            cva_mp_metrics=cva_mp_metrics,
            shoulder_3d_mm=shoulder_3d_mm,
            shoulder_px=shoulder_px,
            shoulder_dist_px=shoulder_dist_px,
            shoulder_yaw_deg=shoulder_yaw,
            lean_deg=lean_deg,
            yaw_gated=yaw_gated,
            distance_invalid=distance_invalid,
            delta_pitch=self.calibrator.delta_pitch(pitch_cur),
            delta_cva=self.calibrator.delta_cva(cva_mp_cur),
            calibration_just_completed=calib_done,
        )
