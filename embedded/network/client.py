import asyncio
import json
import logging
import time
import websockets
# 비전 모듈 임포트 (젯슨 + 카메라 연결 환경에서만 동작)
try:
    import pyrealsense2 as _rs  # 실제 라이브러리가 설치되어 있는지 확인
    from vision.vision_camera import RealsenseCamera
    from vision.vision_detector import YoloDetector, build_perception_json
    VISION_AVAILABLE = True
except ImportError:
    # 윈도우 개발 환경처럼 카메라/라이브러리가 없을 때는 더미 모드로 동작
    VISION_AVAILABLE = False

# Configure logging (하트비트는 5초마다 콘솔을 도배하므로 DEBUG 모드로 숨기고, 중요 이벤트만 INFO로 출력)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("DeskMate1_Client")

if not VISION_AVAILABLE:
    logger.warning("[DUMMY MODE] Vision 모듈 없음 (카메라 미연결). 더미 데이터로 동작합니다.")

SERVER_URI = "ws://localhost:9000/ws"

async def heartbeat_task(websocket):
    """백그라운드에서 5초마다 서버로 생존 신고(Ping)를 날리는 태스크"""
    try:
        # count = 0
        while True:
            # if count >= 2:
            #     logger.warning("[테스트] 하트비트를 딱 2번 보내고 멈춤")
            #     await asyncio.sleep(9999) # 10초 타임아웃을 유발하기 위해 영원히 잠듦

            hb_msg = {
                "type": "heartbeat",
                "timestamp": str(time.time())
            }
            await websocket.send(json.dumps(hb_msg))
            # 너무 잦은 하트비트 출력은 시야를 가리므로 debug로 처리 (보고 싶으면 level=logging.DEBUG로 변경)
            logger.debug("Sent heartbeat to server") 
            # count += 1
            await asyncio.sleep(5.0) # 5초 대기
    except ConnectionClosed:
        logger.warning("Heartbeat task stopped: Connection closed.")
    except Exception as e:
        logger.error(f"Heartbeat task error: {e}")

async def message_receiver(websocket):
    """서버로부터 오는 응답(Ack 등)을 비동기적으로 계속 받아내는 태스크"""
    try:
        async for message in websocket:
            try:
                data = json.loads(message)
                if data.get("type") == "heartbeat_ack":
                    logger.debug("Received heartbeat ACK")
                else:
                    logger.info(f"Received Server Response: {data}")
            except Exception:
                logger.info(f"Received raw message: {message}")
    except ConnectionClosed:
        logger.warning("Receiver task stopped: Connection closed.")

async def run_client():
    """서버와 끊기면 재연결(Backoff)을 수행하는 단단한 좀비 클라이언트 루프"""
    reconnect_delay = 1.0 # 초기 재접속 대기 시간 (1초)
    
    while True:
        logger.info(f"Attempting to connect to {SERVER_URI}...")
        
        try:
            async with websockets.connect(SERVER_URI) as websocket:
                logger.info("Successfully connected to the server!")
                reconnect_delay = 1.0 # 연결 무사히 성공하면 페널티 시간 초기화
                
                # 백그라운드 태스크(구인) 2마리 투입!
                # 1. 5초마다 하트비트를 보내는 태스크
                hb_worker = asyncio.create_task(heartbeat_task(websocket))
                # 2. 메세지를 받는 태스크
                recv_worker = asyncio.create_task(message_receiver(websocket))
                
                # --- 메인 파이프라인: 카메라 인식 → 2호기로 실시간 전송 ---
                if VISION_AVAILABLE:
                    # [진짜 모드] 젯슨 + RealSense 카메라 환경
                    logger.info("[VISION MODE] 카메라 및 YOLO 모델을 초기화합니다...")
                    camera = RealsenseCamera()
                    detector = YoloDetector()
                    camera.start()
                    logger.info("[VISION MODE] 카메라 스트리밍 시작! 2호기로 perception 데이터를 실시간 전송합니다.")
                    try:
                        while True:
                            frame_data = camera.read()
                            if frame_data is None:
                                await asyncio.sleep(0.01)
                                continue

                            color_image, _, depth_frame = frame_data
                            detections = detector.detect(
                                color_image,
                                depth_frame=depth_frame,
                                depth_intrinsics=camera.depth_intrinsics,
                            )

                            # build_perception_json이 server.py 라우터 포맷에 맞는 JSON을 자동 생성!
                            msg = build_perception_json(detections)
                            await websocket.send(json.dumps(msg, ensure_ascii=False))
                            logger.debug(f"Sent perception: {len(detections)} objects detected.")

                            # 카메라 30fps 기준 약 33ms 대기 (서버 과부하 방지)
                            await asyncio.sleep(0.033)
                    finally:
                        camera.stop()
                else:
                    # [더미 모드] 윈도우 개발 환경 (카메라 없음)
                    logger.info("[DUMMY MODE] 3초 후 가짜 perception 데이터 1회 전송...")
                    await asyncio.sleep(3)
                    dummy_msg = {
                        "type": "perception",
                        "timestamp": str(time.time()),
                        "objects": [{"name": "컵", "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05}}]
                    }
                    await websocket.send(json.dumps(dummy_msg, ensure_ascii=False))
                    logger.info("[DUMMY MODE] 더미 데이터 전송 완료. 하트비트 유지 중...")

                # 랜선이 뽑히면 아래 await가 에러를 뱉고 밖으로(except 블록으로) 튕겨 나감
                await asyncio.gather(hb_worker, recv_worker)
                
        except (websockets.exceptions.ConnectionClosedError, ConnectionRefusedError) as e:
            logger.error(f"Connection lost or refused: {e}")
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            
        # 연결이 끊겼을 경우 Exponential Backoff 재연결 (최대 30초까지만 대기)
        logger.info(f"Reconnecting in {reconnect_delay} seconds...")
        await asyncio.sleep(reconnect_delay)
        reconnect_delay = min(reconnect_delay * 2, 30.0)

if __name__ == "__main__":
    logger.info("Starting Jetson 1 Client Pipeline...")
    try:
        asyncio.run(run_client())
    except KeyboardInterrupt:
        logger.info("Client stopped by User (Ctrl+C).")
