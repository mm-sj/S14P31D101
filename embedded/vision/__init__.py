_POSE_NAMES = {"PoseDetector", "FaceAnalyzer", "PoseLandmarks", "FaceMetrics", "Keypoint"}


def __getattr__(name):
    if name == "YoloDetector" or name == "DetectedObject":
        from vision.vision_detector import YoloDetector, DetectedObject
        return YoloDetector if name == "YoloDetector" else DetectedObject
    if name == "RealsenseCamera":
        from vision.vision_camera import RealsenseCamera
        return RealsenseCamera
    if name == "WebcamCamera":
        from vision.vision_webcam import WebcamCamera
        return WebcamCamera
    if name in _POSE_NAMES:
        from vision import vision_pose
        return getattr(vision_pose, name)
    raise AttributeError(f"module 'vision' has no attribute {name!r}")


__all__ = [
    "YoloDetector",
    "DetectedObject",
    "RealsenseCamera",
    "WebcamCamera",
    "PoseDetector",
    "FaceAnalyzer",
    "PoseLandmarks",
    "FaceMetrics",
    "Keypoint",
]
