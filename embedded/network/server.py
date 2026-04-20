import json
import logging
from typing import List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("DeskMate2_Server")

app = FastAPI(title="DeskMate Jetson 2 API", version="1.0.0")


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"Client connected. Total active connections: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"Client disconnected. Total active connections: {len(self.active_connections)}")

    async def send_personal_message(self, message: str, websocket: WebSocket):
        await websocket.send_text(message)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception as e:
                logger.error(f"Error broadcasting message: {e}")

manager = ConnectionManager()


@app.get("/health")
def health_check():
    """건강 상태 확인 (핑 테스트)"""
    return {"status": "ok", "message": "Jetson 2 Server is running"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """실시간 통신용 메인 라우터"""
    await manager.connect(websocket)
    try:
        while True:
            # 클라이언트로부터 문자열 수신
            data = await websocket.receive_text()
            
            try:
                # 받은 데이터를 JSON 객체로 파싱
                json_data = json.loads(data)
                msg_type = json_data.get("type", "unknown")
                logger.info(f"Received message type: {msg_type} | raw: {data}")
                
                # TODO: 추후 type 에 따른 실제 분기(라우팅) 로직 추가
                if msg_type == "perception":
                    response = {"type": "ack", "message": "Successfully got perception data!"}
                elif msg_type == "stt_command":
                    response = {"type": "ack", "message": "Successfully got stt_command data!"}
                else:
                    response = {"type": "echo", "original": json_data}

            except json.JSONDecodeError:
                logger.warning(f"Failed to parse JSON: {data}")
                response = {"type": "error", "message": "Invalid JSON format"}

            # 에코(Echo) 응답 전송
            await manager.send_personal_message(json.dumps(response, ensure_ascii=False), websocket)
            
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        manager.disconnect(websocket)

if __name__ == "__main__":
    import uvicorn
    # 9000 포트로 0.0.0.0 주소에 바인딩
    logger.info("Starting up Jetson 2 server on port 9000...")
    uvicorn.run("network.server:app", host="0.0.0.0", port=9000, reload=True)
