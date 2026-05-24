"""ESP32 LCD Serial Bridge — 1호기 Jetson ↔ ESP32 ILI9488 LCD 통신.

pyserial로 USB Serial 연결. 데몬 스레드에서 수신 루프를 돌며
LCD 터치 이벤트(모드 선택, E-Stop)를 시스템으로 전달하고,
시스템 이벤트(모드 변경, 음성 상태, 로봇 동작)를 LCD로 전송한다.

LCD 펌웨어 v2.6 메시지 스키마:
  수신(Jetson→LCD): display_update, robot_signal, voice_event, set_cal
  송신(LCD→Jetson): touch_event, control, display_ack
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Callable, Optional

import serial

logger = logging.getLogger("lcd.serial_bridge")

DEFAULT_PORT = "/dev/ttyUSB0"
# 펌웨어 jabis.h.ino v3.4.2 의 Serial.begin(921600) 과 일치시켜야 한다.
# 115200 으로 잡으면 모든 바이트가 garbage 로 디코드되어 touch_event 가 전혀 파싱되지 않는다.
DEFAULT_BAUD = 921600
RECONNECT_DELAY = 2.0


class SerialBridge:
    """ESP32 LCD와 Serial JSON 통신을 관리한다.

    수신 이벤트는 콜백으로 외부에 전달한다:
      on_touch_event(mode: str)        — LCD 터치 모드 선택
      on_estop()                       — LCD 터치 E-Stop
      on_estop_resume()                — LCD 터치 Resume
    """

    def __init__(
        self,
        port: str = DEFAULT_PORT,
        baud: int = DEFAULT_BAUD,
        on_touch_event: Optional[Callable[[str], None]] = None,
        on_estop: Optional[Callable[[], None]] = None,
        on_estop_resume: Optional[Callable[[], None]] = None,
    ) -> None:
        self._port = port
        self._baud = baud
        self._on_touch_event = on_touch_event
        self._on_estop = on_estop
        self._on_estop_resume = on_estop_resume

        self._serial: Optional[serial.Serial] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

    # ── 라이프사이클 ──────────────────────────────────────────────

    def start(self) -> None:
        """수신 루프 스레드를 시작한다."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._read_loop, daemon=True, name="lcd-serial"
        )
        self._thread.start()
        logger.info("SerialBridge started (port=%s, baud=%d)", self._port, self._baud)

    def stop(self) -> None:
        """수신 루프를 종료하고 시리얼 포트를 닫는다."""
        self._running = False
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        logger.info("SerialBridge stopped")

    # ── 송신: Jetson → ESP32 LCD ─────────────────────────────────

    def send_display_update(self, mode: str, status: str = "active", message: str = "") -> None:
        """LCD 화면을 갱신한다. 모드 전환 시 호출."""
        self._send({
            "type": "display_update",
            "mode": mode,
            "status": status,
            "message": message,
        })

    def send_robot_signal(self, status: str = "moving") -> None:
        """로봇 팔 동작 시작 → LCD에 E-Stop 화면 표시."""
        self._send({
            "type": "robot_signal",
            "status": status,
        })

    def send_voice_event(self, state: str, msg: str = "") -> None:
        """음성 상태 변경을 LCD에 전달.

        state: "start" | "speaking" | "end"
        """
        self._send({
            "type": "voice_event",
            "state": state,
            "msg": msg,
        })

    def _sync_time(self) -> None:
        """연결 직후 Jetson 시스템 시각을 LCD에 전송."""
        from datetime import datetime
        now = datetime.now()
        self._send({"type": "set_time", "h": now.hour, "m": now.minute, "s": now.second})
        logger.info("time synced to LCD: %02d:%02d:%02d", now.hour, now.minute, now.second)

    def _send(self, data: dict) -> None:
        """JSON 직렬화 후 Serial로 전송. 연결 안 되어 있으면 무시."""
        with self._lock:
            if self._serial is None or not self._serial.is_open:
                logger.debug("serial not connected, dropping: %s", data.get("type"))
                return
            try:
                line = json.dumps(data, ensure_ascii=False) + "\n"
                self._serial.write(line.encode("utf-8"))
                self._serial.flush()
            except Exception as e:
                logger.warning("serial send failed: %s", e)

    # ── 수신: ESP32 LCD → Jetson ─────────────────────────────────

    def _read_loop(self) -> None:
        """데몬 스레드에서 실행. Serial readline → JSON parse → 콜백 디스패치."""
        import time

        while self._running:
            # 연결 시도
            if self._serial is None or not self._serial.is_open:
                try:
                    self._serial = serial.Serial(
                        self._port, self._baud, timeout=1.0
                    )
                    logger.info("serial connected: %s", self._port)
                    self._sync_time()
                except (serial.SerialException, OSError) as e:
                    logger.warning("serial connect failed: %s, retry in %.0fs", e, RECONNECT_DELAY)
                    time.sleep(RECONNECT_DELAY)
                    continue

            # 한 줄 읽기
            try:
                raw = self._serial.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
            except (serial.SerialException, OSError) as e:
                logger.warning("serial read error: %s, reconnecting", e)
                self._close_serial()
                time.sleep(RECONNECT_DELAY)
                continue

            # JSON 파싱
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                # 펌웨어 디버그 로그 등 비-JSON 라인 무시
                logger.debug("non-JSON from LCD: %s", line[:80])
                continue

            self._dispatch(data)

    def _dispatch(self, data: dict) -> None:
        """수신된 JSON 메시지를 콜백으로 라우팅."""
        msg_type = data.get("type", "")

        if msg_type == "touch_event":
            mode = data.get("mode", "")
            if mode and self._on_touch_event is not None:
                try:
                    self._on_touch_event(mode)
                except Exception:
                    logger.exception("on_touch_event callback error")

        elif msg_type == "control":
            action = data.get("action", "")
            if action == "stop" and self._on_estop is not None:
                try:
                    self._on_estop()
                except Exception:
                    logger.exception("on_estop callback error")
            elif action == "resume" and self._on_estop_resume is not None:
                try:
                    self._on_estop_resume()
                except Exception:
                    logger.exception("on_estop_resume callback error")

        elif msg_type == "display_ack":
            logger.debug("LCD ack: %s", data)

        else:
            logger.debug("unknown LCD message type: %s", msg_type)

    def _close_serial(self) -> None:
        """시리얼 포트를 안전하게 닫는다."""
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None
