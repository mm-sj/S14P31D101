import asyncio
import json
import math
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from app.core.state_manager import state_manager

class MockGenerator:
    """
    FE 테스트를 위해 가짜 로봇 데이터를 생성하는 클래스.
    관절 각도를 사인파 형태로 변화시켜 부드러운 움직임을 시뮬레이션함.
    """
    def __init__(self):
        self.is_running = False
        self.broadcast_func: Optional[Callable] = None
        self.start_time = time.time()

    def set_broadcast(self, func: Callable):
        self.broadcast_func = func

    async def run_simulation(self):
        self.is_running = True
        print("🚀 [Mock Master] 마스터 시뮬레이터 가동 (Joint + Vision + Posture)")
        
        loop_count = 0
        while self.is_running:
            loop_count += 1
            current_state = state_manager.get_state()
            
            # E-Stop 상태 확인
            if current_state.get("e_stopped"):
                await asyncio.sleep(0.1)
                continue

            # 진짜 장치가 연결되어 있다면 시뮬레이션 중단 (실제 장치 데이터 우선)
            if current_state.get("real_connection"):
                await asyncio.sleep(1.0)
                continue

            elapsed = time.time() - self.start_time
            
            # 1. 관절 각도 시뮬레이션 (사인파)
            angle = math.sin(elapsed * 2) * 30.0
            mock_joint_state = {
                "left": {"angles": [angle, -10.0, 20.0, 0.0, 10.0, angle/2], "gripper": (math.sin(elapsed) + 1) / 2},
                "right": {"angles": [-angle, 10.0, -20.0, 0.0, -10.0, -angle/2], "gripper": (math.cos(elapsed) + 1) / 2}
            }

            # 2. 비전 인식 시뮬레이션 (물체 이동)
            mock_x = math.sin(elapsed * 0.5) * 0.3
            mock_z = 0.6 + math.cos(elapsed * 0.5) * 0.2
            mock_perception = [
                {"label": "water_bottle", "confidence": 0.95, "x": mock_x, "y": 0.0, "z": mock_z, "distance": mock_z}
            ]

            # 3. 자세 판정 시뮬레이션 (10초마다 변화)
            mock_status = "good" if int(elapsed / 10) % 2 == 0 else "warning"
            mock_posture = {
                "main_status": mock_status,
                "forward_offset_m": 0.05 if mock_status == "good" else 0.18,
                "cva_mp_mean_deg": 55.0 if mock_status == "good" else 42.0
            }

            # 상태 매니저 업데이트
            state_manager.update_state({
                "joint_state": mock_joint_state,
                "perception": mock_perception,
                "posture": mock_posture
            })

            # 웹소켓 브로드캐스트
            if self.broadcast_func:
                ts = datetime.now(timezone.utc).isoformat()
                # 관절 정보 전송
                await self.broadcast_func(json.dumps({"type": "joint_state", "timestamp": ts, "data": mock_joint_state}))
                
                # 5Hz 정도로 비전/자세 전송
                if loop_count % 4 == 0:
                    await self.broadcast_func(json.dumps({"type": "perception", "timestamp": ts, "data": mock_perception}))
                    await self.broadcast_func(json.dumps({"type": "posture", "timestamp": ts, "data": mock_posture}))

            await asyncio.sleep(0.05) # 20Hz

    def stop(self):
        self.is_running = False

# 전역 인스턴스
mock_gen = MockGenerator()
