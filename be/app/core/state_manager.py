import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from sqlmodel import Session
from app.core.database import engine
from app.core.models import History

class StateManager:
    """
    로봇의 실시간 상태를 인메모리에 저장하고 관리하는 싱글톤 클래스.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(StateManager, cls).__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self):
        # 초기 상태값 설정
        self.state = {
            "mode": "idle",
            "brain": "local",
            "connection": "disconnected",
            "real_connection": False,
            "current_task": None,
            "joint_state": {
                "left": {"angles": [0.0] * 6, "gripper": 0.0},
                "right": {"angles": [0.0] * 6, "gripper": 0.0}
            },
            "task_queue": [],
            "e_stopped": False,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        self.prev_e_stopped = False  # 이전 상태 기억용
        self.last_update_time = time.time()

    def _log_e_stop(self):
        """긴급 정지 발생 시 DB에 이력 남기기"""
        try:
            with Session(engine) as session:
                new_history = History(
                    action="E-Stop",
                    status="cancelled",
                    error_message="긴급 정지 이벤트 발생 (상태 매니저 자동 감지)",
                    timestamp=datetime.now(timezone.utc)
                )
                session.add(new_history)
                session.commit()
                print("🚨 [StateManager] 긴급 정지 이벤트가 DB에 기록되었습니다.")
        except Exception as e:
            print(f"❌ [StateManager] DB 로깅 실패: {e}")

    def update_state(self, new_data: Dict[str, Any]):
        """상태 정보 업데이트"""
        # E-Stop 상태 변화 감지 (False -> True 일 때만 로깅)
        if "e_stopped" in new_data:
            current_e_stop = new_data["e_stopped"]
            if current_e_stop and not self.prev_e_stopped:
                self._log_e_stop()
            self.prev_e_stopped = current_e_stop

        self.state.update(new_data)
        self.state["timestamp"] = datetime.now(timezone.utc).isoformat()
        self.last_update_time = time.time()
        self.state["connection"] = "connected"

    def get_state(self) -> Dict[str, Any]:
        """현재 상태 반환"""
        if time.time() - self.last_update_time > 5.0:
            self.state["connection"] = "disconnected"
        return self.state

# 싱글톤 인스턴스 생성
state_manager = StateManager()
