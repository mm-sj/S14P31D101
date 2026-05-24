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
    - status            : 모드 변경 이벤트 (1호기 MODE_STATE → 2호기 경유)
"""

import asyncio
import json
import logging

import websockets
from websockets.exceptions import ConnectionClosed
from app.core.state_manager import state_manager
from app.core.config import settings

logger = logging.getLogger(__name__)

# FE에 브로드캐스트할 함수 — ws.py에서 주입
_broadcast_fn = None

# 2호기 WS 서버와의 연결 세션 (BE -> J2 명령용)
_ws_connection = None

# 최신 YOLO 인식 결과를 저장할 메모리 버퍼
LATEST_PERCEPTION = {}

# joint_state 첫 도달 시 1회만 알림 (재접속 시 reset)
_seen_first_joint = False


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


async def _heartbeat_sender(ws, interval_s: float = 5.0):
    """server.py 의 watchdog (10초 timeout) 회피용 heartbeat 송신.

    BE 가 5초마다 {"type":"heartbeat"} 보냄 → server.py 가 manager.update_heartbeat
    호출 → last_heartbeats 갱신 → watchdog 이 .estop 자동 생성 안 함.
    connection 끊기면 task 자동 종료.
    """
    import datetime as _dt
    while True:
        await asyncio.sleep(interval_s)
        try:
            await ws.send(json.dumps({
                "type": "heartbeat",
                "timestamp": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }))
        except Exception:
            return  # connection closed — task 종료


async def run_bridge():
    """
    2호기 WS 서버에 접속하여 메시지를 수신하고 FE로 릴레이.
    연결이 끊기면 5초 후 자동 재접속.
    """
    global _ws_connection, LATEST_PERCEPTION, _seen_first_joint

    url = settings.jetson_ws_url
    while True:
        hb_task = None
        try:
            logger.info(f"[bridge] 2호기 연결 시도: {url}")
            async with websockets.connect(url) as ws:
                logger.info("[bridge] 2호기 연결 성공 ✅")
                _ws_connection = ws
                state_manager.update_state({"connection": "connected", "real_connection": True})
                await broadcast_to_fe({
                    "type": "log",
                    "data": {"level": "info", "message": "🔌 2호기 perception bridge 연결됨"}
                })
                # heartbeat 송신 task 시작 (server.py watchdog 회피)
                hb_task = asyncio.create_task(_heartbeat_sender(ws))
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                        msg_type = msg.get("type", "unknown")
                        logger.debug(f"[bridge] 수신: {msg_type}")

                        # joint_state 첫 도달 시 1회만 알림
                        if msg_type == "joint_state" and not _seen_first_joint:
                            _seen_first_joint = True
                            await broadcast_to_fe({
                                "type": "log",
                                "data": {"level": "info", "message": "🦾 로봇팔 관절 상태 수신 시작"}
                            })

                        # perception 타입이면 최신 상태 메모리에 저장
                        if msg_type == "perception":
                            LATEST_PERCEPTION = msg
                            
                        # 모드 변경 → state_manager 업데이트 + FE에 mode_change 브로드캐스트
                        # raw를 그대로 relay하지 않음 — FE는 "status" 타입을 처리하지 않으므로 변환 메시지만 전송
                        elif msg_type == "status":
                            new_mode = msg.get("mode")
                            if new_mode:
                                state_manager.update_state({"mode": new_mode})
                                await _relay(json.dumps({
                                    "type": "mode_change",
                                    "data": {"mode": new_mode}
                                }))
                            continue

                        # 2호기에서 오는 mode_change 처리 (음성/터치 등으로 발생한 사용자 트리거 모드 전환).
                        # ACT 시퀀스 종료/실패/per-action 모두 더 이상 자동 idle 복귀시키지 않음
                        # (server.py:run_mode_sequence 가 idle broadcast 송출 안 함). 사용자가 명시적으로
                        # 모드 전환할 때까지 현재 모드 유지. state_manager 동기화 후 아래 _relay(raw) 로 FE 전달.
                        elif msg_type == "mode_change":
                            new_mode = msg.get("data", {}).get("mode")
                            if new_mode:
                                state_manager.update_state({"mode": new_mode})

                        # 음성/LCD 터치 등으로 발생한 긴급 정지를 감지하여 알림 + LCD 갱신
                        elif msg_type == "e_stop":
                            reason = msg.get("data", {}).get("reason", "알 수 없는 원인")
                            # 웹 UI에서 누른 것은 API에서 이미 알림과 e_stop broadcast를 보냈으므로
                            # 2호기 echo를 FE에 relay하면 중복이 됨 → continue로 skip
                            if reason == "Web UI Button":
                                continue
                            state_manager.update_state({"e_stopped": True, "mode": "idle"})
                            noti = {"type": "notification", "message": f"🚨 [긴급 정지 발동] ({reason}) 🚨"}
                            await _relay(json.dumps(noti))
                            # FE 시스템 로그에 상세 출력
                            await broadcast_to_fe({
                                "type": "log",
                                "data": {"level": "critical", "message": f"🚨 [긴급 정지 발동] 사유: {reason}"}
                            })
                            # 1호기 LCD 갱신 — 웹 UI 경로와 동일하게 디바이스 채널로 push
                            try:
                                from app.core.outbound import jetson_one
                                await jetson_one.show_estop(reason=reason)
                            except Exception:
                                logger.exception("[bridge] jetson_one.show_estop 실패")

                        # E-Stop 해제도 동일하게 처리 (1호기 LCD 정상 화면 복귀)
                        elif msg_type == "e_stop_resume":
                            state_manager.update_state({"e_stopped": False})
                            # FE 시스템 로그에 상세 출력
                            await broadcast_to_fe({
                                "type": "log",
                                "data": {"level": "info", "message": "🟢 [긴급 정지 해제] 로봇 상태 복귀 완료"}
                            })
                            # FE eStopped 상태 동기화 — FE는 e_stop_resume 타입을 처리하지 않으므로
                            # e_stop(eStopped=false) 포맷으로 명시 전달
                            try:
                                from app.core.outbound import dashboard
                                await dashboard.broadcast_estop(False)
                            except Exception:
                                logger.exception("[bridge] dashboard.broadcast_estop(False) 실패")
                            try:
                                from app.core.outbound import jetson_one
                                await jetson_one.hide_estop()
                            except Exception:
                                logger.exception("[bridge] jetson_one.hide_estop 실패")

                        # 1호기가 이제 직접 LLM을 돌려 API(/api/robot/command)를 호출하므로,
                        # 여기서 stt_command를 인터셉트해서 brain.reason을 중복 호출하던 코드는 삭제됨.

                        await _relay(raw)   # 원본 JSON 문자열 그대로 FE로 전달
                    except json.JSONDecodeError:
                        logger.warning(f"[bridge] JSON 파싱 실패: {raw[:80]}")

        except asyncio.CancelledError:
            # uvicorn shutdown 시 task.cancel() → 정상 정지 경로.
            # heartbeat / ws connection 정리 후 raise 로 loop 종료.
            logger.info("[bridge] run_bridge cancelled — graceful shutdown")
            if hb_task is not None:
                hb_task.cancel()
            _ws_connection = None
            raise
        except ConnectionClosed as exc:
            close_reason = getattr(exc, "reason", "")
            if not close_reason and hasattr(exc, "rcvd") and exc.rcvd:
                close_reason = getattr(exc.rcvd, "reason", "")
            close_reason = close_reason or "알 수 없는 연결 종료"

            logger.warning(f"[bridge] 2호기 연결 종료 (사유: {close_reason}), 재접속 대기...")
            if hb_task is not None:
                hb_task.cancel()
            _ws_connection = None
            _seen_first_joint = False
            state_manager.update_state({"connection": "disconnected", "real_connection": False})
            try:
                await broadcast_to_fe({
                    "type": "log",
                    "data": {"level": "warn", "message": f"⚠️ 2호기 perception bridge 끊김 (사유: {close_reason})"}
                })
            except Exception:
                pass
        except Exception as e:
            logger.warning(f"[bridge] 연결 실패: {e}, 5초 후 재시도")
            if hb_task is not None:
                hb_task.cancel()
            _ws_connection = None
            _seen_first_joint = False
            state_manager.update_state({"connection": "disconnected", "real_connection": False})

        try:
            await asyncio.sleep(5)  # 재접속 대기
        except asyncio.CancelledError:
            logger.info("[bridge] sleep 중 cancelled — graceful shutdown")
            raise
