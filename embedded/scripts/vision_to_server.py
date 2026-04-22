"""카메라 ↔ 1호기(클라이언트) ↔ 2호기(서버) 실시간 비전 파이프라인.

실제 카메라로 YOLO 객체 인식을 수행하고, 결과를 2호기 서버로 실시간 전송합니다.

실행:
    # SSH 환경 (디스플레이 없음, 젯슨 프로덕션)
    uv run python scripts/vision_to_server.py

    # 디스플레이 있는 환경 (화면 확인 가능할 때)
    uv run python scripts/vision_to_server.py --display

    # 서버 IP를 직접 지정할 때
    uv run python scripts/vision_to_server.py --server ws://192.168.100.230:9000/ws
"""

from __future__ import annotations

import sys
from pathlib import Path

# scripts/ 안에서 실행해도 embedded/ 루트를 항상 찾을 수 있도록
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import argparse
import logging
import cv2

from vision.vision_camera import RealsenseCamera, draw_detections, np
from vision.vision_detector import YoloDetector
from network.client import JabisClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("VisionPipeline")


def main():
    parser = argparse.ArgumentParser("Jabis Vision Pipeline")
    parser.add_argument("--server", default="ws://192.168.100.230:9000/ws", help="2호기 웹소켓 주소")
    parser.add_argument("--fps", type=int, default=5, help="네트워크 전송 초당 횟수 제한 (기본 5fps)")
    parser.add_argument("--display", action="store_true", help="카메라 화면 창 표시 (디스플레이 환경에서만 사용)")
    args = parser.parse_args()

    # 1. 네트워크 클라이언트 시작
    logger.info(f"서버({args.server}) 연결 준비 중...")
    client = JabisClient(uri=args.server)
    client.start()

    # 서버 연결 대기 (비동기 스레드가 붙을 수 있도록)
    time.sleep(2)

    # 2. 비전 카메라 및 디텍터 시작
    logger.info("카메라 및 YOLO 초기화 중...")
    try:
        camera = RealsenseCamera(fps=30)
        camera.start()
    except Exception as e:
        logger.error(f"카메라 시작 실패 (Realsense가 연결되어 있나요?): {e}")
        return

    detector = YoloDetector()

    # 3. 메인 루프: 촬영 -> 인식 -> 전송
    logger.info("비전 파이프라인 시작. 객체 인식 결과를 2호기로 전송합니다.")

    last_send_time = time.time()
    send_interval = 1.0 / args.fps

    if args.display:
        cv2.namedWindow("Jabis Vision Pipeline")

    try:
        while True:
            frame_data = camera.read()
            if frame_data is None:
                continue

            color_image, depth_colormap, depth_frame = frame_data

            # YOLO 감지
            detections = detector.detect(
                color_image,
                depth_frame=depth_frame,
                depth_intrinsics=camera.depth_intrinsics,
            )

            # 네트워크 전송 (fps 제한을 두어 대역폭 폭발 방지)
            current_time = time.time()
            if current_time - last_send_time >= send_interval:
                if detections:
                    objects_data = [det.to_dict() for det in detections]
                    client.send_perception(objects_data)
                    logger.info(f"전송 완료 (객체 수: {len(objects_data)})")
                last_send_time = current_time

            # 디스플레이 모드일 때만 화면 출력
            if args.display:
                draw_detections(color_image, detections, color=(0, 255, 0))

                cv2.putText(color_image, f"Server: {args.server}", (10, 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                tx_status = "SENDING" if detections else "NO DETECT"
                tx_color = (0, 255, 0) if detections else (0, 0, 255)
                cv2.putText(color_image, f"Status: {tx_status}", (10, 45),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, tx_color, 1)

                images = np.hstack((color_image, depth_colormap))
                cv2.imshow("Jabis Vision Pipeline", images)

                if cv2.waitKey(1) & 0xFF == ord("q"):
                    logger.info("종료 요청됨.")
                    break

    except KeyboardInterrupt:
        logger.info("종료 중... (Ctrl+C)")
    finally:
        camera.stop()
        if args.display:
            cv2.destroyAllWindows()
        logger.info("모든 자원이 해제되었습니다.")


if __name__ == "__main__":
    main()
