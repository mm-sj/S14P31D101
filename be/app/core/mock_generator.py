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
        print("[Mock] 가짜 데이터 생성기 시작 (20Hz)")
        
        while self.is_running:
            # 0. 진짜 로봇이 연결되어 있는지 확인
            if state_manager.get_state().get("real_connection"):
                # 진짜 로봇이 있으면 가짜 데이터 생성 및 전송 건너뜀
                await asyncio.sleep(0.5) 
                continue

            elapsed = time.time() - self.start_time
            
            # 1. 관절 각도 시뮬레이션 (사인파)
            # 주기적으로 -30도 ~ 30도 사이를 움직이게 함
            angle = math.sin(elapsed * 2) * 30.0  # 초당 약 0.3회 왕복
            
            mock_joint_state = {
                "left": {
                    "angles": [angle, -10.0, 20.0, 0.0, 10.0, angle/2],
                    "gripper": (math.sin(elapsed) + 1) / 2  # 0~1 사이 반복
                },
                "right": {
                    "angles": [-angle, 10.0, -20.0, 0.0, -10.0, -angle/2],
                    "gripper": (math.cos(elapsed) + 1) / 2
                }
            }

            # 2. 상태 매니저 업데이트
            state_manager.update_state({
                "joint_state": mock_joint_state
            })

            # 3. 웹소켓으로 즉시 브로드캐스트 (실시간성 확보)
            if self.broadcast_func:
                msg = json.dumps({
                    "type": "joint_state",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "data": mock_joint_state
                })
                await self.broadcast_func(msg)

            # 20Hz (0.05초) 대기
            await asyncio.sleep(0.05)

    def stop(self):
        self.is_running = False

# 전역 인스턴스
mock_gen = MockGenerator()
