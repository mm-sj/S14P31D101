"""
jetson_bridge.py

BE가 2호기 WebSocket 서버에 클라이언트로 접속하여
실시간 데이터를 수신하고, FE로 릴레이하는 브릿지.

연결 구조:
    2호기 WS 서버 ──► jetson_bridge (클라이언트) ──► ws.py ──► FE

수신하는 type 목록:
    - joint_state       : 관절 각도 (20Hz)
    - task_status       : 태스크 진행률
    - task_queue_update : 전체 태스크 큐
    - action_pending    : 3초 유예 알림
    - perception        : YOLO 감지 결과 (1호기 → 2호기 경유)
    - e_stop            : 긴급 정지 이벤트 (1호기 KWS → 2호기 경유)
"""

import asyncio
import json
import logging

import websockets
from websockets.exceptions import ConnectionClosed
from app.core.state_manager import state_manager
from app.core.config import settings
from sqlmodel import Session
from app.core.database import engine
from app.core.brain import get_brain
from app.core.schemas import ReasonRequest, Command
from app.api.objects import execute_capture_logic

logger = logging.getLogger(__name__)

# FE에 브로드캐스트할 함수 — ws.py에서 주입
_broadcast_fn = None

# 2호기 WS 서버와의 연결 세션 (BE -> J2 명령용)
_ws_connection = None

# 최신 YOLO 인식 결과를 저장할 메모리 버퍼
LATEST_PERCEPTION = {}


def set_broadcast(fn):
    """ws.py가 시작될 때 broadcast 함수를 여기에 등록"""
    global _broadcast_fn
    _broadcast_fn = fn


async def _relay(message: str):
    """수신한 메시지를 FE로 릴레이"""
    if _broadcast_fn is None:
        return
    try:
        await _broadcast_fn(message)
    except Exception as e:
        logger.warning(f"[bridge] relay 실패: {e}")

async def broadcast_to_fe(message: dict):
    """백엔드의 특정 모듈에서 프론트엔드로 직접 메시지를 푸시할 때 사용"""
    if _broadcast_fn:
        await _broadcast_fn(json.dumps(message, ensure_ascii=False))


async def send_message(message: dict):
    """2호기 로봇 서버로 메시지 전송 (명령 등)"""
    global _ws_connection
    if _ws_connection is None:
        logger.warning("[bridge] 2호기와 연결되어 있지 않아 메시지를 보낼 수 없습니다.")
        return False
    try:
        msg_type = message.get("type", "unknown")
        logger.info(f"📤 [bridge] 2호기로 메시지 전송 중: {msg_type}")
        await _ws_connection.send(json.dumps(message, ensure_ascii=False))
        return True
    except Exception as e:
        logger.error(f"[bridge] 메시지 전송 실패: {e}")
        return False


async def run_bridge():
    """
    2호기 WS 서버에 접속하여 메시지를 수신하고 FE로 릴레이.
    연결이 끊기면 5초 후 자동 재접속.
    """
    global _ws_connection, LATEST_PERCEPTION
    
    url = settings.jetson_ws_url
    while True:
        try:
            logger.info(f"[bridge] 2호기 연결 시도: {url}")
            async with websockets.connect(url) as ws:
                logger.info("[bridge] 2호기 연결 성공 ✅")
                _ws_connection = ws
                state_manager.update_state({"connection": "connected", "real_connection": True})
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                        msg_type = msg.get("type", "unknown")
                        logger.debug(f"[bridge] 수신: {msg_type}")
                        
                        # perception 타입이면 최신 상태 메모리에 저장
                        if msg_type == "perception":
                            LATEST_PERCEPTION = msg
                            
                        # 음성(또는 다른 경로)으로 발생한 긴급 정지를 감지하여 알림 전송
                        elif msg_type == "e_stop":
                            reason = msg.get("data", {}).get("reason", "알 수 없는 원인")
                            # 웹 UI에서 누른 것은 API에서 이미 알림을 보냈으므로 중복 전송 방지
                            if reason != "Web UI Button":
                                state_manager.update_state({"e_stopped": True, "mode": "idle"})
                                noti = {"type": "notification", "message": f"🚨 [음성 감지] 긴급 정지 발동! ({reason}) 🚨"}
                                await _relay(json.dumps(noti))
                                
                        # stt_command 타입이면 자율 파이프라인 가동 (다이렉트 캡처)
                        elif msg_type == "stt_command":
                            # 1. 텍스트 추출 (형태는 {"type": "stt_command", "data": {"text": "..."}} 또는 msg["text"] 형태 가정)
                            text = msg.get("data", {}).get("text") or msg.get("text", "")
                            if text:
                                logger.info(f"[bridge] 🎙️ 자율 STT 처리 시작: {text}")
                                # 2. 자비스 두뇌 호출 (백그라운드 처리)
                                brain = get_brain()
                                req = ReasonRequest(context={}, command=Command(source="stt", text=text))
                                res = await brain.reason(req)
                                
                                # FE 시스템 로그로 AI 판단 결과 전송
                                ai_msg = f"🧠 AI 판단 결과: action='{res.action}'"
                                if res.destination:
                                    ai_msg += f", target='{res.destination}'"
                                await _relay(json.dumps({"type": "notification", "message": ai_msg}, ensure_ascii=False))
                                
                                # 3. 판단 결과가 save_mode이면 다이렉트 캡처 실행
                                if res.action == "save_mode" and res.destination:
                                    try:
                                        with Session(engine) as session:
                                            result_msg = execute_capture_logic(res.destination, session)
                                        # FE로 토스트 알림만 전송
                                        noti = {"type": "notification", "message": result_msg}
                                        await _relay(json.dumps(noti))
                                        logger.info(f"[bridge] ✅ 자율 캡처 완료: {result_msg}")
                                    except Exception as e:
                                        err_noti = {"type": "notification", "message": f"캡처 실패: {str(e)}"}
                                        await _relay(json.dumps(err_noti))
                                        logger.error(f"[bridge] ❌ 캡처 에러: {e}")
                                        
                        await _relay(raw)   # 원본 JSON 문자열 그대로 FE로 전달 (FE에서 로그용으로 사용 가능)
                    except json.JSONDecodeError:
                        logger.warning(f"[bridge] JSON 파싱 실패: {raw[:80]}")

        except ConnectionClosed:
            logger.warning("[bridge] 2호기 연결 종료, 재접속 대기...")
            _ws_connection = None
            state_manager.update_state({"connection": "disconnected", "real_connection": False})
        except Exception as e:
            logger.warning(f"[bridge] 연결 실패: {e}, 5초 후 재시도")
            _ws_connection = None
            state_manager.update_state({"connection": "disconnected", "real_connection": False})

        await asyncio.sleep(5)  # 재접속 대기
