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
from gpu.policy_runner import policy_preload_status, resolve_policy, run_policy

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("Jabis2_Server")

# embedded/ 루트 경로 (network/server.py 기준 두 단계 위)
EMBEDDED_ROOT = Path(__file__).parent.parent
POLICY_DAEMON_SOCKET = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))

# =============================================================
# 🦾 모드별 순차 Policy 정의
#
# ⬇️  ACT 모델을 바꾸거나 새 모드를 추가할 때는 여기만 수정하세요 ⬇️
#
# 구조: { "모드명": [ ("단계 이름", "eval profile"), ... ] }
#
# profile 이름은 config/lerobot/eval_<profile>.env 파일에서 "eval_" 을 뺀 값입니다.
# 해당 .env 파일의 POLICY_REPO_ID 가 실제 ACT 모델을 가리킵니다.
#   예) "buds_left"      → config/lerobot/eval_buds_left.env
#       "buds_left_clean"→ config/lerobot/eval_buds_left_clean.env  (버전 교체 시 이쪽으로 변경)
#       "keys_left_v2"   → config/lerobot/eval_keys_left_v2.env
#
MODE_STEPS: dict[str, list[tuple[str, str]]] = {
    # ── 외출 모드 ───────────────────────────────────────────────
    "outing": [
        ("버즈 트레이에 놓기", "buds_remove"),
        ("카드키 트레이에 놓기", "card_remove"),
    ],
    # ── 영화 모드 ───────────────────────────────────────────────
    "movie": [
        ("흰 마우스 치우기", "wm_remove"),
        ("코딩키보드 밀기", "kboard_create_bimanual"),
    ],
    # ── 게임 모드 ───────────────────────────────────────────────
    # 2026-05-21 D-Day: 양팔 통합 1 task 로 단일화 (이전 2-step 은 rollback safe net 으로
    # kboard_creat / bm_remove eval env 유지 — preload 에서만 제외).
    "game": [
        ("게임 세팅 통합", "game_mode_bimanual"),
    ],
    # ── 집중 모드 ───────────────────────────────────────────────
    # ML 모델 안 씀 — 항목 미정의 = MODE_STEPS.get("focus", []) → [] → 즉시 complete
}
# ⬆️  ACT 모델을 바꾸거나 새 모드를 추가할 때는 여기만 수정하세요 ⬆️
# =============================================================


async def _run_policy_step(profile: str, step_name: str, task_id: str) -> tuple[bool, str]:
    """policy daemon 으로 정책 1 step 실행. POLICY_DAEMON=on(기본) 일 때 bash fallback 없음.

    데몬 모드에서 bash fallback은 orphan 프로세스를 만들어 Ctrl+C 후에도 로봇이
    계속 움직이는 사고를 일으켰음. 데몬이 죽었으면 그냥 실패 반환 — 운영자가 데몬을
    살린 뒤 다시 시도해야 함. 명시적 POLICY_DAEMON=off 일 때만 legacy bash 경로 사용.
    """
    logger.info(f"🦾 [{step_name}] profile={profile} 시작")

    daemon_enabled = os.environ.get("POLICY_DAEMON", "on").strip().lower() not in {"0", "false", "no", "n", "off"}

    if daemon_enabled:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(str(POLICY_DAEMON_SOCKET)),
                timeout=1.0,
            )
            request = {
                "action": "run",
                "policy_name": profile,
                "step_name": step_name,
                "task_id": task_id,
            }
            writer.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
            raw = await asyncio.wait_for(reader.readline(), timeout=360.0)
            writer.close()
            await writer.wait_closed()

            response = json.loads(raw.decode())
            status = response.get("status")
            if status == "done":
                logger.info(f"✅ [{step_name}] daemon 완료")
                return True, "success"
            if status == "estop":
                logger.error(f"🛑 [{step_name}] daemon E-STOP 감지")
                return False, "estop"
            
            err_msg = response.get("msg") or f"daemon response error: {status}"
            logger.error("❌ [%s] daemon 응답 실패: %s (bash fallback 비활성화)", step_name, response)
            return False, err_msg
        except (FileNotFoundError, ConnectionRefusedError, TimeoutError, asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
            err_msg = f"daemon connection error: {exc}"
            logger.error("❌ [%s] daemon 사용 불가: %s (bash fallback 비활성화 — POLICY_DAEMON=off 로 강제 우회 가능)", step_name, exc)
            return False, err_msg

    try:
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(EMBEDDED_ROOT / "scripts" / "lerobot" / "32_run_policy.sh"),
            profile,
            cwd=str(EMBEDDED_ROOT),
            env={
                **os.environ,
                # 안전 확인 대화 없이 자동 시작 (서버가 비대화형이므로 필수)
                "EVAL_ASSUME_YES": "true",
            },
        )
        await proc.wait()
        if proc.returncode == 0:
            logger.info(f"✅ [{step_name}] 완료")
            return True, "success"
        else:
            logger.error(f"❌ [{step_name}] policy 실패 (returncode={proc.returncode})")
            return False, f"bash policy runner exited with code {proc.returncode}"
    except Exception as exc:
        logger.error(f"❌ [{step_name}] 예외 발생: {exc}")
        return False, f"bash policy runner exception: {exc}"


async def run_mode_sequence(mode: str, task_id: str) -> None:
    """MODE_STEPS[mode] 에 정의된 policy 를 순서대로 실행.

    모드에 steps 가 없거나 정의되지 않은 경우 로봇은 움직이지 않고 즉시 complete 를 반환합니다.
    """
    steps = MODE_STEPS.get(mode, [])
    logger.info(f"🚀 [{mode}] task={task_id} 시퀀스 시작 (steps={len(steps)})")

    if not steps:
        # 해당 모드에 policy 가 없으면 즉시 완료 처리 (모드는 유지 — focus/movie/game 같은 모니터링 모드)
        logger.info(f"ℹ️  [{mode}] 정의된 steps 없음 → 로봇 동작 없이 complete (모드 유지)")
        await manager.broadcast(json.dumps({
            "type": "task_status",
            "data": {"task_id": task_id, "status": "complete", "target": f"{mode} 전환 완료"}
        }, ensure_ascii=False))
        return

    for step_name, profile in steps:
        # 각 단계 시작을 대시보드에 알림
        await manager.broadcast(json.dumps({
            "type": "task_status",
            "data": {"task_id": task_id, "status": "executing", "target": step_name}
        }, ensure_ascii=False))

        success, reason = await _run_policy_step(profile, step_name, task_id)
        if not success:
            # 한 단계라도 실패하면 즉시 중단
            await manager.broadcast(json.dumps({
                "type": "task_status",
                "data": {"task_id": task_id, "status": "failed", "target": step_name, "message": reason}
            }, ensure_ascii=False))
            logger.error(f"🛑 [{mode}] task={task_id} — [{step_name}] 실패로 시퀀스 중단 (사유: {reason})")
            return

    # 모든 단계 완료
    await manager.broadcast(json.dumps({
        "type": "task_status",
        "data": {"task_id": task_id, "status": "complete", "target": f"{mode} 정리 완료"}
    }, ensure_ascii=False))
    logger.info(f"✅ [{mode}] task={task_id} 전체 시퀀스 완료")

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
# 사용자 트리거(웹 버튼 / LCD 터치) 전용 e-stop 플래그.
# daemon _estop_seen() 은 이 파일과 ESTOP_FILE(watchdog) 양쪽을 검사하므로,
# e_stop_resume 시 둘 다 제거해야 arm 미동작 상태에서 벗어날 수 있음.
USER_ESTOP_FILE = Path("/tmp/.estop_user")

async def watchdog_loop():
    """백그라운드에서 1초마다 실행되는 생명 감시견(Watchdog) 로직"""
    while True:
        await asyncio.sleep(1.0)
        current_time = time.time()
        
        # 딕셔너리 크기가 바뀌면 에러나므로 안전하게 list()로 복사해서 검사
        for ws, last_hb in list(manager.last_heartbeats.items()):
            # 1호기/BE 가 5s 간격으로 hb 송출 → 임계 20s = 3 회 연속 miss 허용.
            # 이전 10s 는 margin 5s (1 회 miss 분량) 라 swap pressure 시
            # asyncio 스케줄 지연만으로 즉시 발동 → 시연 중 임의 시점 토크 OFF.
            if current_time - last_hb > 20.0:
                logger.critical("🚨 [안전망 발동! E-STOP] 20초 타임아웃! 통신 단절 의심! 서보 모터 토크를 즉시 강제 OFF 합니다! 🚨")
                # 파일 기반 페일세이프 발동
                ESTOP_FILE.touch() 
                logger.warning(f"Failsafe file created: {ESTOP_FILE}")
                manager.last_heartbeats.pop(ws, None) # 경고창 도배 방지
                
                try:
                    await ws.close(code=1008, reason="Heartbeat timeout: E-STOP triggered")
                except Exception:
                    pass

async def _goto_rest_via_daemon(duration_s: float = 3.0) -> None:
    """daemon socket 으로 goto_rest 명령 전송 (fire-and-forget, 오류 무시)."""
    if not POLICY_DAEMON_SOCKET.exists():
        logger.warning("goto_rest: daemon socket 없음 — 스킵")
        return
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(POLICY_DAEMON_SOCKET)),
            timeout=2.0,
        )
        writer.write(json.dumps({"action": "goto_rest", "duration_s": duration_s}, ensure_ascii=False).encode() + b"\n")
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout=30.0)
        writer.close()
        await writer.wait_closed()
        logger.info("goto_rest 응답: %s", raw.decode().strip())
    except Exception as exc:
        logger.warning("goto_rest daemon 호출 실패: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global gpu_monitor

    # 이전 세션 stale estop 파일 제거 — 재시작 후 daemon 이 계속 estop 로 인식하는 현상 방지
    for stale in [USER_ESTOP_FILE, ESTOP_FILE]:
        if stale.exists():
            stale.unlink()
            logger.warning("Startup: stale estop 파일 제거: %s", stale)

    logger.info("Starting Watchdog background task...")
    watchdog = asyncio.create_task(watchdog_loop())

    logger.info("Starting GPU monitor (136)...")
    gpu_monitor = GpuMonitor(gpu_arbiter)
    await gpu_monitor.start()

    preload = policy_preload_status()
    if not preload["feasible"]:
        # TODO(policy-preload): keep this disabled until gpu.policy_runner is an
        # in-process persistent ACT runtime. Starting 32_run_policy.sh here would
        # block startup, seize camera/motor devices, and still not warm the first
        # outing request because each request launches a new process.
        logger.info("Policy preload disabled: %s", preload["reason"])

    yield

    watchdog.cancel()
    if gpu_monitor:
        await gpu_monitor.stop()

app = FastAPI(title="Jabis Jetson 2 API", version="1.0.0", lifespan=lifespan)


async def _execute_policy(task_id: str, action: str, target: str, arm: Optional[str]) -> None:
    """command 수신 후 policy_daemon socket 으로 라우팅 (legacy bash flow 우회).

    2026-05-21 D-Day: drowsy tap → action=tap 흐름이 32_run_policy.sh subprocess 로
    빠지면 ROBOT_PORT/TELEOP_PORT 가 없어 rc=2 fail. mode 시퀀스와 동일하게 daemon
    socket 으로 swap_policy(miss=cold load) 시키면 production 흐름 재사용 가능.
    """
    mapping = resolve_policy(action, target)
    if mapping is None:
        msg = f"No policy mapping for action={action}, target={target}"
        logger.warning(msg)
        await manager.broadcast(json.dumps({
            "type": "task_status",
            "data": {"task_id": task_id, "status": "failed", "action": action,
                     "target": target, "message": msg},
        }, ensure_ascii=False))
        return

    policy_name, _default_arm = mapping

    await manager.broadcast(json.dumps({
        "type": "task_status",
        "data": {"task_id": task_id, "status": "executing", "action": action,
                 "target": target, "policy_name": policy_name},
    }, ensure_ascii=False))

    success, reason = await _run_policy_step(policy_name, action, task_id)
    status = "complete" if success else "failed"

    await manager.broadcast(json.dumps({
        "type": "task_status",
        "data": {
            "task_id": task_id,
            "status": status,
            "action": action,
            "target": target,
            "policy_name": policy_name,
            "message": reason,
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
                
                # 고빈도 메시지(heartbeat, perception, joint_state)는 콘솔 로그 생략
                if msg_type not in ("heartbeat", "perception", "joint_state"):
                    logger.info(f"Received message type: {msg_type} | raw: {data}")
                
                if msg_type == "heartbeat":
                    manager.update_heartbeat(websocket) # 생존(Ping) 갱신
                    response = {"type": "heartbeat_ack", "message": "Alive"}
                elif msg_type == "e_stop":
                    reason = json_data.get("data", {}).get("reason", "Unknown voice trigger")
                    logger.critical(f"🚨 [E-STOP 수신됨] 이유: {reason} 🚨")

                    # 사용자 트리거 전용 플래그 생성 (daemon 이 이 파일만 검사)
                    USER_ESTOP_FILE.touch()
                    logger.warning(f"User e-stop file created by command: {USER_ESTOP_FILE}")

                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted E-STOP"}
                elif msg_type == "e_stop_resume":
                    logger.info("E-Stop 해제 수신 → 전체 broadcast")

                    # 사용자 트리거 플래그 해제
                    if USER_ESTOP_FILE.exists():
                        USER_ESTOP_FILE.unlink()
                        logger.warning(f"User e-stop file removed: {USER_ESTOP_FILE}")

                    # 워치독이 생성한 파일도 함께 해제 (미제거 시 daemon 이 계속 estop 로 인식)
                    if ESTOP_FILE.exists():
                        ESTOP_FILE.unlink()
                        logger.warning(f"Watchdog e-stop file removed: {ESTOP_FILE}")

                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))

                    # rest pose 복귀 (백그라운드 — WS 응답은 즉시 반환)
                    asyncio.create_task(_goto_rest_via_daemon())

                    response = {"type": "ack", "message": "Successfully broadcasted e_stop_resume"}
                elif msg_type == "perception":
                    # 통신망(BE 포함)에 있는 모든 인원에게 정보를 브로드캐스트 (릴레이 역할)
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": f"Successfully got {msg_type} and broadcasted!"}
                elif msg_type == "joint_state":
                    # 로봇팔 joint 값 브로드캐스트
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted joint_state"}
                elif msg_type == "task_status":
                    # 로봇 태스크 상태(executing/complete/failed) → 모든 클라이언트에 broadcast
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "message": "Successfully broadcasted task_status"}
                elif msg_type == "command":
                    # 백엔드로부터 받은 실제 로봇 동작 명령
                    task_id = json_data.get("data", {}).get("task_id", "unknown")
                    action  = json_data.get("data", {}).get("action",  "unknown")
                    target  = json_data.get("data", {}).get("target",  "unknown")
                    arm     = json_data.get("data", {}).get("arm")

                    logger.info(f"🦾 [Robot Command] Task: {task_id} | Action: {action} | Target: {target} | Arm: {arm}")

                    # 명령 수신을 대시보드에 즉시 알림
                    await manager.broadcast(json.dumps(json_data, ensure_ascii=False))
                    response = {"type": "ack", "task_id": task_id, "message": "Command received and scheduled"}

                    # ── mode_switch: MODE_STEPS 딕셔너리에서 해당 모드 시퀀스 실행 ──
                    if action == "mode_switch":
                        # 1호기(JabisClient/WSPublisher) MODE_STATE 동기화용 mode_change 선행 broadcast.
                        # focus/movie/game 처럼 MODE_STEPS 가 비어있으면 run_mode_sequence 가
                        # mode_change 를 안 보내기 때문에, 여기서 target 모드로 한 번 명시 발행.
                        await manager.broadcast(json.dumps({
                            "type": "mode_change",
                            "data": {"mode": target},
                        }, ensure_ascii=False))

                        if target in MODE_STEPS:
                            asyncio.create_task(run_mode_sequence(target, task_id))
                        else:
                            logger.info(f"ℹ️  [{target}] MODE_STEPS 에 미정의 — 로봇 동작 없음")
                    else:
                        # 일반 액션 (tap, pick_and_place 등) → LeRobot policy 실행
                        asyncio.create_task(_execute_policy(task_id, action, target, arm))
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
