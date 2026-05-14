import asyncio
import json
import math
import time
import os
from datetime import datetime, timezone
from typing import Callable, Optional

from app.core.config import is_mock_mode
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
        # MOCK_MODE 가드: m.sh 만 true. j1/j2.sh 운영 실행에선 false 라 가짜 데이터 절대 송출 안 함.
        if not is_mock_mode():
            print("🚫 [Mock Master] MOCK_MODE=false → 시뮬레이션 비활성화 (운영 실행)")
            return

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

            # 1. 로봇 관절 시뮬레이션 (평소에는 가만히 있도록 설정)
            if mock_l_arm or mock_r_arm:
                # 가만히 있는 기본 자세 (0, 0, 0, 0, 0, 0)
                mock_joints = {
                    "left": {"angles": [0.0]*6, "gripper": 0.0},
                    "right": {"angles": [0.0]*6, "gripper": 0.0}
                }
                
                # 상태 업데이트 및 전송 (움직임 없이 현재의 고정된 상태만 브로드캐스트)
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
                    mock_objects.append({
                        "object_id": "obj_003",
                        "name": "buds",
                        "confidence": 0.99,
                        "position3d": {"x": 0.2, "y": -0.1, "z": 0.5},
                        "bbox": [400, 200, 480, 280],
                        "camera": "front"
                    })
                    mock_objects.append({
                        "object_id": "obj_004",
                        "name": "digital_car_key",
                        "confidence": 0.97,
                        "position3d": {"x": -0.2, "y": 0.1, "z": 0.5},
                        "bbox": [100, 250, 180, 330],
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

    async def trigger_mock_task(self, task_id: str, action: str, target: str):
        """명령 수신 시 5초간 동작을 시뮬레이션하고 상태를 전송함 (FE 연동 테스트용)"""
        # MOCK_MODE 가드: 운영 실행(j1/j2.sh)에서는 가짜 task_status 송출 안 함.
        if not is_mock_mode():
            return
        if not self.broadcast_func:
            return
            
        print(f"🤖 [Mock Task] 로봇 동작 시뮬레이션 시작: {action} -> {target}")
        
        # 1. 실행 시작 (executing)
        start_payload = {
            "type": "task_status",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": {
                "task_id": task_id,
                "status": "executing",
                "target": target
            }
        }
        await self.broadcast_func(json.dumps(start_payload))
        
        # 2. 로봇 이동 시간(5초) 대기
        await asyncio.sleep(5.0)
        
        # 3. 실행 완료 (complete)
        print(f"🤖 [Mock Task] 로봇 동작 시뮬레이션 완료: {action} -> {target}")
        complete_payload = {
            "type": "task_status",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": {
                "task_id": task_id,
                "status": "complete",
                "target": target
            }
        }
        await self.broadcast_func(json.dumps(complete_payload))

    def stop(self):
        self.is_running = False

    def get_stt_scenario(self, scenario: str) -> dict:
        """STT 가상 시나리오별 데이터를 반환함"""
        if scenario == "grasp_water":
            return {
                "action": "grasp", 
                "target": "water_bottle", 
                "arm": "auto", 
                "params": {"description": "물병을 집어드리겠습니다."}
            }
        elif scenario == "mode_focus":
            return {
                "action": "mode_switch", 
                "target": "focus", 
                "arm": "auto", 
                "params": {"description": "집중 모드로 전환합니다. 알림을 차단합니다.", "destination": "focus"}
            }
        elif scenario == "posture_alert":
            return {
                "action": "idle", 
                "target": "none", 
                "arm": "both", 
                "params": {"description": "거북목이 감지되었습니다. 자세를 바르게 유지해 주세요.", "action": "posture_alert"}
            }
        elif scenario == "mode_outing":
            return {
                "action": "mode_switch", 
                "target": "outing", 
                "arm": "left", 
                "params": {
                    "policy_name": "act_outing_v1",
                    "description": "외출 모드입니다. ACT 모델을 사용하여 차키와 버즈를 정리합니다.",
                    "destination": "outing"
                }
            }
        elif scenario == "mode_movie":
            return {
                "action": "mode_switch", 
                "target": "movie", 
                "arm": "auto", 
                "params": {"description": "영화 모드로 전환합니다. 모니터를 뒤로 밀어드릴게요.", "destination": "movie"}
            }
        elif scenario == "mode_game":
            return {
                "action": "mode_switch", 
                "target": "game", 
                "arm": "auto", 
                "params": {"description": "게임 모드로 전환합니다. 즐거운 시간 보내세요!", "destination": "game"}
            }
        elif scenario == "stop":
            return {
                "action": "e_stop", 
                "target": "none", 
                "arm": "both", 
                "params": {"description": "긴급 정지 발동!"}
            }
        return None

    def get_mock_action_pending_payload(self) -> Optional[dict]:
        """가짜 action_pending 알림 페이로드 반환. MOCK_MODE=false 면 None."""
        if not is_mock_mode():
            return None
        import uuid
        from datetime import datetime, timezone
        return {
            "type": "action_pending",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": {
                "task_id": f"test_{uuid.uuid4().hex[:8]}",
                "action": "grasp",
                "target_object": "물병",
                "reason": "테스트: 프론트엔드 UI 확인용",
                "arm": "right",
                "tts_text": "로봇 동작 테스트를 시작합니다.",
                "priority": 1,
                "countdown_sec": 3
            }
        }

    def create_mock_stt_command(self, scenario: str) -> dict:
        """환경 변수 검사 및 시나리오 데이터 조립을 모두 처리하여 반환"""
        if not is_mock_mode():
            return {"error": {
                "code": 403,
                "message": "MOCK_MODE=false: mock STT disabled in production run (j1/j2.sh)"
            }}
        mock_voice = os.getenv("MOCK_VOICE", "false").lower() == "true"
        if not mock_voice:
            return {"error": {
                "code": 403, 
                "message": "SPEAKER_AND_MIC is ON. 1호기 마이크가 켜져 있으므로, 실제 음성으로 명령해주세요. (또는 j1.sh에서 SPEAKER_AND_MIC='off'로 설정 후 다시 켜주세요)"
            }}
            
        scenario_data = self.get_stt_scenario(scenario)
        if not scenario_data:
            return {"error": {"code": 400, "message": "Unknown scenario"}}
            
        return {"command": scenario_data}

# 전역 인스턴스
mock_gen = MockGenerator()
