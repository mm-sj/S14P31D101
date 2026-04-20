import asyncio
import json
import logging
import websockets

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("DeskMate1_Client")

# 2호기 서버 주소 (로컬에서 테스트할 경우 localhost 사용)
SERVER_URI = "ws://localhost:9000/ws"

async def test_websocket_client():
    """2호기 서버로 연결을 맺고 메시지를 쏴보는 에코 테스트 클라이언트"""
    
    logger.info(f"Attempting to connect to {SERVER_URI}...")
    
    try:
        # 서버와 연결 맺기
        async with websockets.connect(SERVER_URI) as websocket:
            logger.info("Successfully connected to the server!")
            
            # 테스트용 JSON 데이터 2종류 준비
            test_messages = [
                {
                    "type": "perception",
                    "timestamp": "2026-04-20T10:00:00.000Z",
                    "objects": [{"name": "컵", "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05}}]
                },
                {
                    "type": "stt_command",
                    "text": "컵 치워줘"
                }
            ]
            
            for index, msg in enumerate(test_messages):
                # 1. 쏘기
                json_str = json.dumps(msg, ensure_ascii=False)
                logger.info(f"Sending message #{index + 1}: {json_str}")
                await websocket.send(json_str)
                
                # 2. 받기
                response = await websocket.recv()
                logger.info(f"Received response from Server: {response}")
                
                # 순차적으로 보내기 위해 약간 대기
                await asyncio.sleep(2)
                
            logger.info("Echo test finished perfectly.")
            
    except ConnectionRefusedError:
        logger.error("Connection Refused! Is the Jetson 2 Server (server.py) really running on port 9000?")
    except Exception as e:
        logger.error(f"Unexpected error occurred: {e}")

if __name__ == "__main__":
    asyncio.run(test_websocket_client())
