import asyncio
import json
import logging
import time
import websockets
from websockets.exceptions import ConnectionClosed

# Configure logging (하트비트는 5초마다 콘솔을 도배하므로 DEBUG 모드로 숨기고, 중요 이벤트만 INFO로 출력)
logging.basicConfig(level=logging.DEBUG, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("DeskMate1_Client")

SERVER_URI = "ws://localhost:9000/ws"

async def heartbeat_task(websocket):
    """백그라운드에서 5초마다 서버로 생존 신고(Ping)를 날리는 태스크"""
    try:
        while True:
            hb_msg = {
                "type": "heartbeat",
                "timestamp": str(time.time())
            }
            await websocket.send(json.dumps(hb_msg))
            # 너무 잦은 하트비트 출력은 시야를 가리므로 debug로 처리 (보고 싶으면 level=logging.DEBUG로 변경)
            logger.debug("Sent heartbeat to server") 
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
                
                # --- 메인 코드는 맘 편하게 다른 할 일 수행 ---
                logger.info("동작 시나리오 대기: 3초 후 perception 메시지 1번 발송...")
                await asyncio.sleep(3)
                
                test_msg = {
                    "type": "perception",
                    "timestamp": "2026-04-20T10:00:00.000Z",
                    "objects": [{"name": "컵", "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05}}]
                }
                logger.info("Sending perception test message!")
                await websocket.send(json.dumps(test_msg, ensure_ascii=False))
                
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
