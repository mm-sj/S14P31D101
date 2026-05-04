import asyncio
import json
import math
import time
import os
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
        
        # 좌우 개별 장비 Mock 여부 읽기
        mock_top = os.getenv("MOCK_TOP_CAM", "false").lower() == "true"
        mock_front = os.getenv("MOCK_FRONT_CAM", "false").lower() == "true"
        mock_l_arm = os.getenv("MOCK_LEFT_ARM", "false").lower() == "true"
        mock_r_arm = os.getenv("MOCK_RIGHT_ARM", "false").lower() == "true"
        mock_voice = os.getenv("MOCK_VOICE", "false").lower() == "true"
        
        if any([mock_top, mock_front, mock_l_arm, mock_r_arm, mock_voice]):
            print(f"🚀 [Mock Master] 좌우 개별 시뮬레이션 가동")
            print(f"   - Arms: Left({mock_l_arm}), Right({mock_r_arm})")
        
        loop_count = 0
        while self.is_running:
            loop_count += 1
            current_state = state_manager.get_state()
            
            if current_state.get("e_stopped"):
                await asyncio.sleep(0.1)
                continue

            elapsed = time.time() - self.start_time
            ts = datetime.now(timezone.utc).isoformat()

            # 1. 로봇 관절 시뮬레이션 (10초 동작, 2초 휴식)
            if mock_l_arm or mock_r_arm:
                # 총 12초 주기 (10초 동작 + 2초 멈춤)
                cycle_length = 12.0
                move_duration = 10.0
                
                num_cycles = int(elapsed // cycle_length)
                cycle_time = elapsed % cycle_length
                
                # 움직이는 시간(active_time)만 누적해야 위치가 순간이동(튀는 현상)하지 않음
                active_time = (num_cycles * move_duration) + min(cycle_time, move_duration)
                
                # 부드러운 사인파 움직임 적용
                angle = math.sin(active_time * 2) * 30.0
                
                # 기존 상태를 가져와서 덮어씌움 (FE의 깐깐한 요구사항 충족)
                current_joints = current_state.get("joint_state", {})
                mock_joints = {
                    "left": current_joints.get("left", {"angles": [0]*6, "gripper": 0}),
                    "right": current_joints.get("right", {"angles": [0]*6, "gripper": 0})
                }
                
                if mock_l_arm:
                    mock_joints["left"] = {"angles": [angle, -10.0, 20.0, 0.0, 10.0, angle/2], "gripper": 0.5}
                if mock_r_arm:
                    mock_joints["right"] = {"angles": [-angle, 10.0, -20.0, 0.0, -10.0, -angle/2], "gripper": 0.5}
                
                # 상태 업데이트 및 전송
                state_manager.update_state({"joint_state": mock_joints})
                if self.broadcast_func:
                    await self.broadcast_func(json.dumps({"type": "joint_state", "timestamp": ts, "data": mock_joints}))

            # 2. 비전/자세 시뮬레이션 (탑/프론트)
            if (mock_top or mock_front) and loop_count % 4 == 0:
                mock_objects = []
                if mock_top: 
                    mock_objects.append({
                        "object_id": "obj_001",
                        "name": "coffee",
                        "confidence": 0.95,
                        "position3d": {"x": 0.1, "y": 0.0, "z": 0.4},
                        "is_displaced": False,
                        "bbox": [150, 120, 250, 220],
                        "camera": "top"
                    })
                if mock_front: 
                    mock_objects.append({
                        "object_id": "obj_002",
                        "name": "water_bottle",
                        "confidence": 0.88,
                        "position3d": {"x": 0.0, "y": 0.0, "z": 0.7},
                        "is_displaced": True,
                        "bbox": [320, 180, 420, 380],
                        "camera": "front"
                    })
                
                perception_payload = {
                    "type": "perception",
                    "timestamp": ts,
                    "objects": mock_objects
                }
                state_manager.update_state({"perception": mock_objects})
                if self.broadcast_func:
                    await self.broadcast_func(json.dumps(perception_payload))

            await asyncio.sleep(0.05)

    def stop(self):
        self.is_running = False

# 전역 인스턴스
mock_gen = MockGenerator()
