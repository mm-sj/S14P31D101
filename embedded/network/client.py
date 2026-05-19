import asyncio
import json
import logging
import os
import time
import threading
from datetime import datetime, timezone
import websockets
from websockets.exceptions import ConnectionClosed

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("Jabis1_Client")

# S14P31D101-307: BACKEND_HOST 환경변수로 override 가능 (default 192.168.100.230)
_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")
SERVER_URI = f"ws://{_BACKEND_HOST}:9000/ws"

class JabisClient:
    """Jabis 1호기 통신 클라이언트 (백그라운드 실행 지원)
    
    비전(YOLO)이나 음성(KWS) 모듈에서 이 클래스를 임포트하여
    동기적(일반 while 루프) 환경에서도 비동기적 웹소켓 통신을 사용할 수 있게 해주는 래퍼입니다.
    """
    def __init__(self, uri=SERVER_URI, on_mode_change=None):
        self.uri = uri
        self.loop = asyncio.new_event_loop()
        self.queue = asyncio.Queue()  # 비동기 통신 전용 우편함
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        # on_mode_change(mode: str) — 2호기/BE 가 mode_change 를 broadcast 했을 때 콜백.
        # 기본값(None)일 때는 로컬 mode.state.MODE_STATE 를 직접 갱신해 vision 프로세스의
        # focus 가드(MODE_STATE.get() == "focus") 가 통과되도록 보장.
        self._on_mode_change = on_mode_change
        
    def start(self):
        """무한 반복되는 카메라/음성 루프 밖에서 한 번만 호출하여 백그라운드 통신을 시작합니다."""
        logger.info("결합형 백그라운드 웹소켓 클라이언트를 시작합니다.")
        self.thread.start()
        
    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._run_client())
        
    def _send_data_threadsafe(self, message: dict):
        """어떤 스레드에서든 안전하게 비동기 환경 큐로 메시지를 넣는 내부 메서드"""
        if self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.queue.put(message), self.loop)
        else:
            logger.warning("Event loop is not running. Could not queue message.")

    # ------------------------------------------------------------------
    # 외부 모듈 편의용 전송 API
    # ------------------------------------------------------------------

    def send_perception(self, objects: list):
        """비전 담당자가 사용할 함수: 인식된 물체 리스트를 넘기면 2호기로 쏴줍니다."""
        msg = {
            "type": "perception",
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "objects": objects,
        }
        self._send_data_threadsafe(msg)

    def send_full_perception(self, objects: list, posture: dict | None = None):
        """objects + posture(선택)를 포함한 전체 perception 메시지를 2호기로 전송.

        posture 필드 예:
          {"forward_offset_m": 0.031, "neck_duration_min": 0, "status": "warning", "cva_deg": 54.3}
        """
        msg = {
            "type": "perception",
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "objects": objects,
        }
        if posture is not None:
            msg["posture"] = posture
        self._send_data_threadsafe(msg)

    def send_estop(self, reason: str = "Voice Command E-Stop"):
        """음성 담당자가 사용할 함수: '멈춰' 키워드 인식 시 호출합니다."""
        msg = {
            "type": "e_stop",
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "data": {"reason": reason},
        }
        self._send_data_threadsafe(msg)

    # ------------------------------------------------------------------
    # 클라이언트 코어 내부 동작
    # ------------------------------------------------------------------

    async def _heartbeat_task(self, websocket):
        try:
            while True:
                hb_msg = {"type": "heartbeat", "timestamp": str(time.time())}
                await websocket.send(json.dumps(hb_msg))
                logger.debug("Sent heartbeat to server")
                await asyncio.sleep(5.0)
        except ConnectionClosed:
            logger.warning("Heartbeat task stopped: Connection closed.")
            
    async def _message_receiver(self, websocket):
        try:
            async for message in websocket:
                try:
                    data = json.loads(message)
                    msg_type = data.get("type")
                    if msg_type == "heartbeat_ack":
                        logger.debug("Received heartbeat ACK")
                    elif msg_type == "mode_change":
                        # 2호기 server.py 의 mode_change broadcast → 로컬 MODE_STATE 동기화.
                        # vision_to_server.py 의 focus 가드 통과용. 콜백이 주입돼 있으면 그쪽 우선.
                        mode = (data.get("data") or {}).get("mode")
                        if mode:
                            if self._on_mode_change is not None:
                                try:
                                    self._on_mode_change(mode)
                                except Exception:
                                    logger.exception("on_mode_change callback error")
                            else:
                                try:
                                    from mode.state import MODE_STATE
                                    MODE_STATE.set(mode, source="ws")
                                    logger.info(f"MODE_STATE 동기화: {mode} (source=ws)")
                                except ValueError as e:
                                    logger.warning(f"mode_change 무시 (invalid): {e}")
                                except Exception:
                                    logger.exception("MODE_STATE set 실패")
                    else:
                        # 2호기 server.py 가 perception broadcast 를 모든 클라이언트에 echo —
                        # 1호기는 이 메시지를 소비하지 않으므로 DEBUG 로 낮춰 콘솔 도배 방지.
                        logger.debug(f"Received Server Response: {data}")
                except Exception:
                    logger.debug(f"Received raw message: {message}")
        except ConnectionClosed:
            logger.warning("Receiver task stopped: Connection closed.")
            
    async def _message_sender(self, websocket):
        """메시지 큐에 데이터가 쌓이면 즉각 빼내서 실제 웹소켓으로 발송합니다."""
        try:
            while True:
                message = await self.queue.get()
                await websocket.send(json.dumps(message, ensure_ascii=False))
                self.queue.task_done()
                logger.info(f"Sent {message['type']} signal successfully.")
        except ConnectionClosed:
            logger.warning("Sender task stopped: Connection closed.")

    async def _run_client(self):
        reconnect_delay = 1.0
        while True:
            logger.info(f"Attempting to connect to {self.uri}...")
            try:
                async with websockets.connect(self.uri) as websocket:
                    logger.info("Successfully connected to the server!")
                    reconnect_delay = 1.0 # 징크스 타이머 초기화
                    
                    # 3인방 코루틴 투입 (생존신고, 응답수신, 데이터발송)
                    hb_worker = asyncio.create_task(self._heartbeat_task(websocket))
                    recv_worker = asyncio.create_task(self._message_receiver(websocket))
                    send_worker = asyncio.create_task(self._message_sender(websocket))
                    
                    await asyncio.gather(hb_worker, recv_worker, send_worker)
            except (websockets.exceptions.ConnectionClosedError, ConnectionRefusedError) as e:
                logger.error(f"Connection lost or error: {e}")
            except Exception as e:
                logger.error(f"Unexpected WS Error: {e}")
                
            logger.info(f"Reconnecting in {reconnect_delay} seconds...")
            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, 30.0)

# 이 파일을 직접 실행할 때 돌아가는 테스트 코드 (비전 통신 데모용)
if __name__ == "__main__":
    logger.info("Jabis 통신 인프라 단독 테스트 모드")
    
    # 1. 클라이언트 켜고 백그라운드로 밀어넣기
    client = JabisClient()
    client.start()
    
    # 2. 메인 스레드는 자기 할 일 (비전 무한루프) 자유롭게 수행
    try:
        logger.info("더미 비전 루프 시작: 5초마다 Perception 데이터를 큐에 넣습니다...")
        while True:
            time.sleep(5)
            # 가상 비전 데이터 쏘기 
            dummy_objects = [{"name": "물병", "position_3d": {"x": 0.40, "y": 0.15, "z": 0.10}}]
            client.send_perception(dummy_objects)
    except KeyboardInterrupt:
        logger.info("사용자 인터럽트(Ctrl+C). 테스트를 종료합니다.")
