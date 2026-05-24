"""상시 실행 팔 제어 데몬.

Unix 도메인 소켓(/tmp/arm_daemon_{side}.sock)으로 goto 명령을 수신해
subprocess 없이 즉시 실행한다. 모터 연결과 leRobot import를 한 번만 수행.

사용:
    uv run python -m robot.arm_daemon --side left   # 백그라운드 또는 별도 터미널
    uv run python -m robot.arm_daemon --side right

명령 프로토콜 (JSON):
    {"op": "ping"}
    {"op": "read"}
    {"op": "goto", "pose": {joint: deg, ...}, "duration_s": 2.5}
    {"op": "stop"}
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
os.environ.setdefault(
    "HF_LEROBOT_CALIBRATION",
    str(ROOT_DIR / "calibration" / "lerobot" / "shared"),
)


def sock_path(side: str) -> str:
    return f"/tmp/arm_daemon_{side}.sock"


def _smoothstep(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _lerp(a: dict, b: dict, t: float) -> dict:
    return {k: a[k] + (b[k] - a[k]) * t for k in a}


class ArmDaemon:
    def __init__(self, side: str):
        self.side = side
        self.follower = None
        self._stop = False
        self._busy = False

    # ──────────────────────────────────────────────────────────────
    # 초기화
    # ──────────────────────────────────────────────────────────────

    def connect(self) -> None:
        from robot.hybrid_arm_controller import _get_robot_port_id
        from lerobot.robots.so_follower import SOFollower
        from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig

        port, robot_id = _get_robot_port_id(self.side)
        self.follower = SOFollower(SOFollowerRobotConfig(port=port, id=robot_id))
        self.follower.config.disable_torque_on_disconnect = False
        self.follower.connect(calibrate=False)
        print(f"[arm_daemon:{self.side}] 연결 완료 @ {port}", flush=True)

    # ──────────────────────────────────────────────────────────────
    # 모터 헬퍼
    # ──────────────────────────────────────────────────────────────

    def _motor_only(self, d: dict) -> dict:
        return {k: float(v) for k, v in d.items() if k.endswith(".pos")}

    def _strip(self, d: dict) -> dict:
        return {k.removesuffix(".pos"): v for k, v in d.items()}

    def _current(self) -> dict:
        return self._motor_only(self.follower.get_observation())

    def _goto(self, pose: dict, duration_s: float) -> None:
        """pose: {joint_name: deg}  →  부드러운 보간 이동."""
        target = {f"{k}.pos": float(v) for k, v in pose.items()}
        start = self._current()
        steps = max(20, int(duration_s * 30))
        self.follower.bus.sync_write("Goal_Position", self._strip(start))
        time.sleep(0.05)
        for i in range(1, steps + 1):
            t = _smoothstep(i / steps)
            self.follower.bus.sync_write("Goal_Position", self._strip(_lerp(start, target, t)))
            time.sleep(duration_s / steps)

    # ──────────────────────────────────────────────────────────────
    # 명령 처리
    # ──────────────────────────────────────────────────────────────

    def _handle(self, cmd: dict) -> dict:
        op = cmd.get("op")

        if op == "ping":
            return {"status": "ok", "busy": self._busy}

        if op == "read":
            cur = {k.removesuffix(".pos"): v for k, v in self._current().items()}
            return {"status": "ok", "pose": cur}

        if op == "goto":
            if self._busy:
                return {"status": "error", "msg": "busy"}
            pose = cmd.get("pose")
            duration_s = float(cmd.get("duration_s", 2.5))
            if not pose:
                return {"status": "error", "msg": "pose 없음"}
            self._busy = True
            try:
                self._goto(pose, duration_s)
            except Exception as e:
                return {"status": "error", "msg": str(e)}
            finally:
                self._busy = False
            return {"status": "ok"}

        if op == "stop":
            self._stop = True
            return {"status": "ok"}

        return {"status": "error", "msg": f"unknown op: {op}"}

    # ──────────────────────────────────────────────────────────────
    # 소켓 서버
    # ──────────────────────────────────────────────────────────────

    async def _handle_client(self, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        try:
            data = await asyncio.wait_for(reader.read(65536), timeout=60.0)
            cmd = json.loads(data.decode())
            resp = await asyncio.get_event_loop().run_in_executor(None, self._handle, cmd)
        except Exception as e:
            resp = {"status": "error", "msg": str(e)}
        writer.write(json.dumps(resp).encode())
        await writer.drain()
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass

    async def serve(self) -> None:
        sock = sock_path(self.side)
        if os.path.exists(sock):
            os.unlink(sock)

        server = await asyncio.start_unix_server(self._handle_client, path=sock)
        os.chmod(sock, 0o666)
        print(f"[arm_daemon:{self.side}] 준비 완료 — 소켓: {sock}", flush=True)

        async with server:
            while not self._stop:
                await asyncio.sleep(0.05)

        if os.path.exists(sock):
            os.unlink(sock)
        print(f"[arm_daemon:{self.side}] 종료", flush=True)


# ──────────────────────────────────────────────────────────────────
# 클라이언트 헬퍼 (다른 모듈에서 import해서 사용)
# ──────────────────────────────────────────────────────────────────

def is_running(side: str) -> bool:
    """데몬 소켓이 존재하고 응답하면 True."""
    import socket
    p = sock_path(side)
    if not os.path.exists(p):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(p)
            s.sendall(json.dumps({"op": "ping"}).encode())
            s.shutdown(socket.SHUT_WR)
            resp = json.loads(s.recv(256))
            return resp.get("status") == "ok"
    except Exception:
        return False


def send_cmd(side: str, cmd: dict, timeout: float = 60.0) -> dict:
    """데몬에 명령 전송 후 응답 반환."""
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(sock_path(side))
        s.sendall(json.dumps(cmd).encode())
        s.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    return json.loads(b"".join(chunks))


# ──────────────────────────────────────────────────────────────────
# 진입점
# ──────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="팔 제어 데몬")
    parser.add_argument("--side", choices=["left", "right"], required=True)
    args = parser.parse_args()

    daemon = ArmDaemon(args.side)
    daemon.connect()

    def _shutdown(sig, frame):
        daemon._stop = True

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    asyncio.run(daemon.serve())


if __name__ == "__main__":
    main()
