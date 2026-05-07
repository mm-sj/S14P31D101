import json
import logging
import time
import asyncio
import os
from pathlib import Path
from typing import List, Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from pydantic import BaseModel

from gpu.arbiter import GpuArbiter
from gpu.monitor import GpuMonitor
from gpu.policy_runner import run_policy

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("Jabis2_Server")

# S14P31D101-136: GPU 시분할 싱글턴 (lifespan에서 start/stop).
# 실 ACT 브링업 후 `gpu_arbiter.set_act_runtime(act)` 로 주입하면 acquire("ollama")
# 시점에 자동으로 ACT pause/resume. 그 전까지는 Ollama 단독 중재만 수행.
gpu_arbiter = GpuArbiter()
gpu_monitor: Optional[GpuMonitor] = None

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
            logger.warning("⚠️ 클라이언트 연결 해제 감지. 실제 E-STOP은 watchdog 타임아웃 시 발동.")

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
ESTOP_FILE = Path(__file__).parent.parent.parent / ".estop"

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
                # 파일 기반 페일세이프 발동
                ESTOP_FILE.touch() 
                logger.warning(f"Failsafe file created: {ESTOP_FILE}")
                manager.last_heartbeats.pop(ws, None) # 경고창 도배 방지
                
                try:
                    await ws.close(code=1008, reason="Heartbeat timeout: E-STOP triggered")
                except Exception:
                    pass

@asynccontextmanager
async def lifespan(app: FastAPI):
    global gpu_monitor
    logger.info("Starting Watchdog background task...")
    watchdog = asyncio.create_task(watchdog_loop())

    logger.info("Starting GPU monitor (136)...")
    gpu_monitor = GpuMonitor(gpu_arbiter)
    await gpu_monitor.start()

    yield

    watchdog.cancel()
    if gpu_monitor:
        await gpu_monitor.stop()

app = FastAPI(title="Jabis Jetson 2 API", version="1.0.0", lifespan=lifespan)


async def _execute_policy(task_id: str, action: str, target: str, arm: Optional[str]) -> None:
    """command 수신 후 LeRobot policy를 백그라운드 실행하고 결과를 broadcast."""
    # 실행 시작 알림
    await manager.broadcast(json.dumps({
        "type": "task_status",
        "data": {"task_id": task_id, "status": "executing", "action": action},
    }, ensure_ascii=False))

    result = await run_policy(action=action, target=target, arm=arm, task_id=task_id)

    # 완료/실패 알림
    status = "complete" if result["success"] else "failed"
    await manager.broadcast(json.dumps({
        "type": "task_status",
        "data": {
            "task_id": task_id,
            "status": status,
            "action": action,
            "policy_name": result["policy_name"],
            "message": result["message"],
        },
    }, ensure_ascii=False))

@app.get("/health")
def health_check():
    return {"status": "ok", "message": "Jetson 2 Server is running"}


# ─────────────────────────── S14P31D101-136 GPU 시분할 API ───────────────────────────

class AcquireReq(BaseModel):
    who: str  # "ollama" | "act"
    timeout_s: float = 3.0


class ReleaseReq(BaseModel):
    who: str


@app.post("/gpu/acquire")
async def gpu_acquire(req: AcquireReq):
    if req.who not in ("ollama", "act"):
        raise HTTPException(status_code=400, detail=f"invalid who: {req.who!r}")
    result = await gpu_arbiter.acquire(req.who, timeout_s=req.timeout_s)
    return {
        "granted": result.granted,
        "state": result.state.value,
        "holder": result.holder,
        "waited_ms": result.waited_ms,
        "ts": time.time(),
    }


@app.post("/gpu/release")
async def gpu_release(req: ReleaseReq):
    if req.who not in ("ollama", "act"):
        raise HTTPException(status_code=400, detail=f"invalid who: {req.who!r}")
    try:
        state = await gpu_arbiter.release(req.who)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"released": True, "state": state.value, "ts": time.time()}


@app.get("/gpu/status")
async def gpu_status():
    snap = await gpu_monitor.snapshot() if gpu_monitor else {}
    return {
        "state": gpu_arbiter.state.value,
        "holder": gpu_arbiter.holder,
        **snap,
        "ts": time.time(),
    }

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
                
                # 고빈도 메시지(heartbeat, perception)는 콘솔 로그 생략
                if msg_type not in ("heartbeat", "perception"):
                    logger.info(f"Received message type: {msg_type} | raw: {data}")
                
                if msg_type == "heartbeat":
                    manager.update_heartbeat(websocket) # 생존(Ping) 갱신
                    response = {"type": "heartbeat_ack", "message": "Alive"}
                elif msg_type == "e_stop":
                    reason = json_data.get("data", {}).get("reason", "Unknown voice trigger")
                    logger.critical(f"🚨 [E-STOP 수신됨] 이유: {reason} 🚨")
                    
                    # 파일 기반 페일세이프 발동
                    ESTOP_FILE.touch()
                    logger.warning(f"Failsafe file created by command: {ESTOP_FILE}")
                    
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted E-STOP"}
                elif msg_type == "e_stop_resume":
                    logger.info("E-Stop 해제 수신 → 전체 broadcast")
                    
                    # 파일 기반 페일세이프 해제
                    if ESTOP_FILE.exists():
                        ESTOP_FILE.unlink()
                        logger.warning(f"Failsafe file removed: {ESTOP_FILE}")
                        
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted e_stop_resume"}
                elif msg_type == "perception":
                    # 통신망(BE 포함)에 있는 모든 인원에게 정보를 브로드캐스트 (릴레이 역할)
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": f"Successfully got {msg_type} and broadcasted!"}
                elif msg_type == "task_status":
                    # 로봇 태스크 상태(executing/complete/failed) → 모든 클라이언트에 broadcast
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted task_status"}
                elif msg_type == "command":
                    # 백엔드로부터 받은 실제 로봇 동작 명령
                    task_id = json_data.get("data", {}).get("task_id", "unknown")
                    action = json_data.get("data", {}).get("action", "unknown")
                    target = json_data.get("data", {}).get("target", "unknown")
                    
                    arm = json_data.get("data", {}).get("arm")
                    logger.info(f"🦾 [Robot Command] Task: {task_id} | Action: {action} | Target: {target} | Arm: {arm}")

                    # 명령 수신 확인을 위해 전체 broadcast (웹 대시보드 상태 갱신용)
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "task_id": task_id, "message": "Command received and scheduled"}

                    # LeRobot policy 비동기 실행
                    asyncio.create_task(_execute_policy(task_id, action, target, arm))
                elif msg_type == "status":
                    # 1호기 모드 변경 → 모든 클라이언트(jetson_bridge 포함)에 broadcast
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted status"}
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
    uvicorn.run(app, host="0.0.0.0", port=9000)
