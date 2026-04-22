import json
import logging
import time
import asyncio
from typing import List
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("Jabis2_Server")

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.last_heartbeats = {} # WebSocket -> float(시간) 기록

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.last_heartbeats[websocket] = time.time()
        logger.info(f"Client connected. Total active connections: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            self.last_heartbeats.pop(websocket, None)
            logger.info(f"Client disconnected. Total active connections: {len(self.active_connections)}")
            logger.critical("🚨 [E-STOP] 클라이언트 연결이 끊어졌습니다! 서보 모터 토크를 강제 OFF 합니다! 🚨")

    def update_heartbeat(self, websocket: WebSocket):
        # 하트비트가 수신될 때마다 생존 시간을 가장 최신 시간으로 갱신
        self.last_heartbeats[websocket] = time.time()

    async def send_personal_message(self, message: str, websocket: WebSocket):
        await websocket.send_text(message)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception as e:
                logger.error(f"Error broadcasting message: {e}")

manager = ConnectionManager()

async def watchdog_loop():
    """백그라운드에서 1초마다 실행되는 생명 감시견(Watchdog) 로직"""
    while True:
        await asyncio.sleep(1.0)
        current_time = time.time()
        
        # 딕셔너리 크기가 바뀌면 에러나므로 안전하게 list()로 복사해서 검사
        for ws, last_hb in list(manager.last_heartbeats.items()):
            # 1호기에게서 10초 이상 응답이 없다면 페일세이프(안전장치) 발동!
            if current_time - last_hb > 10.0:
                logger.critical("🚨 [안전망 발동! E-STOP] 10초 타임아웃! 통신 단절 의심! 서보 모터 토크를 즉시 강제 OFF 합니다! 🚨")
                # TODO: 추후 여기에 실제 로봇 모터 토크 차단(Hardware GPIO/Serial) 함수 삽입 
                
                manager.last_heartbeats.pop(ws, None) # 경고창 도배 방지
                
                try:
                    await ws.close(code=1008, reason="Heartbeat timeout: E-STOP triggered")
                except Exception:
                    pass

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 서버 켜질 때 실행 (Watchdog 태스크 생성)
    logger.info("Starting Watchdog background task...")
    watchdog = asyncio.create_task(watchdog_loop())
    yield
    # 서버 꺼질 때 좀비 태스크 정리
    watchdog.cancel()

app = FastAPI(title="Jabis Jetson 2 API", version="1.0.0", lifespan=lifespan)

@app.get("/health")
def health_check():
    return {"status": "ok", "message": "Jetson 2 Server is running"}

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """실시간 통신용 메인 라우터"""
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            
            try:
                json_data = json.loads(data)
                msg_type = json_data.get("type", "unknown")
                
                # 5초마다 날아오는 하트비트 로그는 지저분하므로 콘솔에서 숨김 처리 (단, update는 확실히 진행)
                if msg_type != "heartbeat":
                    logger.info(f"Received message type: {msg_type} | raw: {data}")
                
                if msg_type == "heartbeat":
                    manager.update_heartbeat(websocket) # 생존(Ping) 갱신
                    response = {"type": "heartbeat_ack", "message": "Alive"}
                elif msg_type == "e_stop":
                    reason = json_data.get("data", {}).get("reason", "Unknown voice trigger")
                    logger.critical(f"🚨 [E-STOP 수신됨] 이유: {reason} 🚨")
                    logger.critical("🚨 서보 모터 토크 강제 OFF 트리거 작동! (TODO: 여길 ROS2 발행부로 교체) 🚨")
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted E-STOP"}
                elif msg_type == "perception":
                    # 통신망(BE 포함)에 있는 모든 인원에게 정보를 브로드캐스트 (릴레이 역할)
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": f"Successfully got {msg_type} and broadcasted!"}
                elif msg_type == "stt_command":
                    response = {"type": "ack", "message": "Successfully got stt_command data!"}
                else:
                    response = {"type": "echo", "original": json_data}

            except json.JSONDecodeError:
                logger.warning(f"Failed to parse JSON: {data}")
                response = {"type": "error", "message": "Invalid JSON format"}

            # 에코 또는 Ack 응답 전송
            await manager.send_personal_message(json.dumps(response, ensure_ascii=False), websocket)
            
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        manager.disconnect(websocket)

if __name__ == "__main__":
    import uvicorn
    logger.info("Starting up Jetson 2 server on port 9000...")
    uvicorn.run("network.server:app", host="0.0.0.0", port=9000, reload=True)
