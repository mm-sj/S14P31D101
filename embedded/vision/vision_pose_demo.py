"""웹캠 기반 포즈·눈깜빡임 감지 데모.

실행:
    python -m vision.vision_pose_demo
    python -m vision.vision_pose_demo --cam 1 --fps 8

종료: q
"""

from __future__ import annotations

import argparse
import time

import cv2
import numpy as np

from vision.vision_pose import FaceAnalyzer, PoseDetector, PoseLandmarks
from vision.vision_utils import put_korean
from vision.vision_webcam import WebcamCamera


def draw_pose(image: np.ndarray, pose: PoseLandmarks) -> None:
    """어깨·귀·눈·코 keypoint와 보조선을 그립니다."""
    points = [
        pose.nose,
        pose.left_eye, pose.right_eye,
        pose.left_ear, pose.right_ear,
        pose.left_shoulder, pose.right_shoulder,
    ]
    for p in points:
        if p is None:
            continue
        cv2.circle(image, (int(p.x), int(p.y)), 4, (0, 255, 0), -1)

    # 어깨 라인
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if ls and rs:
        cv2.line(image, (int(ls.x), int(ls.y)), (int(rs.x), int(rs.y)), (0, 200, 255), 2)

    # 코-어깨중점 라인 (거북목 기준축 미리보기)
    if pose.nose and ls and rs:
        mid = (int((ls.x + rs.x) / 2), int((ls.y + rs.y) / 2))
        cv2.line(image, (int(pose.nose.x), int(pose.nose.y)), mid, (255, 200, 0), 2)


def main() -> None:
    parser = argparse.ArgumentParser(description="포즈·눈깜빡임 감지 데모 (웹캠)")
    parser.add_argument("--cam", type=int, default=0, help="웹캠 인덱스 (기본 0)")
    parser.add_argument("--fps", type=int, default=8, help="처리 fps (5~10 권장)")
    parser.add_argument("--model", default="yolov8n-pose.pt", help="YOLO pose 가중치")
    parser.add_argument("--ear", type=float, default=0.2, help="blink EAR 임계값")
    parser.add_argument(
        "--drop", type=int, default=4,
        help="프레임 skip 수 (stale frame 방지, 0이면 비활성)",
    )
    args = parser.parse_args()

    cam = WebcamCamera(index=args.cam, drop_frames=args.drop)
    pose = PoseDetector(model_path=args.model)
    face = FaceAnalyzer(ear_threshold=args.ear)

    cam.start()
    frame_interval = 1.0 / max(args.fps, 1)

    try:
        while True:
            t0 = time.monotonic()
            frame = cam.read()
            if frame is None:
                continue

            pose_lms = pose.detect(frame)
            face_metrics = face.analyze(frame)

            if pose_lms is not None:
                draw_pose(frame, pose_lms)

            if face_metrics is not None:
                ear_txt = f"EAR: {face_metrics.ear:.2f}   깜빡임: {face_metrics.blink_count}회"
                color = (0, 0, 255) if face_metrics.is_eyes_closed else (0, 255, 0)
                frame = put_korean(frame, ear_txt, (10, 8), color=color, size=20)
            else:
                frame = put_korean(frame, "얼굴 미검출", (10, 8), color=(0, 0, 255), size=20)

            frame = put_korean(
                frame,
                "q: 종료",
                (10, frame.shape[0] - 28),
                color=(220, 220, 220),
                size=16,
            )

            cv2.imshow("Pose Demo", frame)

            # fps 스로틀
            elapsed = time.monotonic() - t0
            wait_ms = max(int((frame_interval - elapsed) * 1000), 1)
            if (cv2.waitKey(wait_ms) & 0xFF) == ord("q"):
                break

    finally:
        cam.stop()
        face.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
