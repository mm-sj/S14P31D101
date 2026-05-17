"""LeRobot Camera 인터페이스 호환 어댑터 — camera_daemon SHM 에서 프레임 공급.

LeRobot 의 `RealSenseCamera` / `OpenCVCamera` 가 카메라 하드웨어를 직접 열면
다른 프로세스(top_to_server, wrist_to_server)와 충돌(EBUSY). 이 어댑터는
이미 camera_daemon 이 점유한 카메라의 SHM 출력을 LeRobot 이 사용하도록 함.

LeRobot 카메라 키 → camera_daemon ID 매핑:
    front       → top         (D456)
    wrist_left  → arm-left
    wrist_right → arm-right

ACT 학습 시 RGB/BGR 변환 방향은 LeRobot config 의 color_mode 에 따름.
SHM 에는 카메라 native 색공간 (보통 BGR) 으로 저장돼 있으므로 필요 시 변환.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

import os

import cv2
import numpy as np

from vision.camera_client import CameraClient

logger = logging.getLogger("lerobot_camera_adapter")

# LeRobot 카메라 키 → camera_daemon SHM ID
# 단팔 모드 (so_follower) 와 양팔 모드 (bi_so_follower 가 자동 prefix 부여) 둘 다 지원.
LEROBOT_TO_DAEMON_ID = {
    # 단팔 모드 (so_follower / so101_follower)
    "front": "top",
    "wrist_left": "arm-left",
    "wrist_right": "arm-right",
    # 양팔 모드 (bi_so_follower 가 left_/right_ prefix 자동 부여)
    # bi_so_follower._cameras_ft (bi_so_follower.py:78-86) 참조
    "left_front": "top",
    "left_wrist": "arm-left",
    "right_wrist": "arm-right",
}


class ShmCameraAdapter:
    """LeRobot Camera 호환 클래스 — camera_daemon SHM 에서 프레임 수신.

    LeRobot 의 `Camera` 추상 클래스 API 를 흉내내므로 `make_cameras_from_configs`
    의 반환 dict 에 그대로 들어갈 수 있다.
    """

    def __init__(self, lerobot_key: str, config: Any) -> None:
        self._lerobot_key = lerobot_key
        # 1차: 직접 키 매핑 (단팔 + 양팔 prefixed 키 둘 다 cover)
        daemon_id = LEROBOT_TO_DAEMON_ID.get(lerobot_key)
        # 2차: bi_so_follower 자식 arm 안에서는 wrist 키가 left/right 충돌.
        # V4L2 device path 를 EVAL_WRIST_LEFT_DEVICE / EVAL_WRIST_RIGHT_DEVICE 와
        # 비교해서 disambiguate.
        if daemon_id is None:
            device = str(getattr(config, "index_or_path", "") or "")
            if device:
                if device == os.environ.get("EVAL_WRIST_LEFT_DEVICE", ""):
                    daemon_id = "arm-left"
                elif device == os.environ.get("EVAL_WRIST_RIGHT_DEVICE", ""):
                    daemon_id = "arm-right"
        # 3차: fallback (이전 동작 유지) — 로그로 추적
        if daemon_id is None:
            daemon_id = lerobot_key
            logger.warning(
                "ShmCameraAdapter: lerobot_key=%r 매핑 실패. SHM ID=%r 로 시도.",
                lerobot_key, daemon_id,
            )
        self._daemon_id = daemon_id

        # config 에서 메타데이터 추출 (RealSenseCameraConfig / OpenCVCameraConfig)
        self._color_mode_is_rgb = self._detect_rgb_mode(config)
        self.width: int = getattr(config, "width", None) or 640
        self.height: int = getattr(config, "height", None) or 480
        self.fps: int = getattr(config, "fps", None) or 30

        self._client: Optional[CameraClient] = None
        self._last_frame: Optional[np.ndarray] = None
        self._warmup_s = float(getattr(config, "warmup_s", 1.0) or 1.0)

        logger.info(
            "[adapter:%s→%s] 어댑터 생성 (color_mode=%s, %dx%d@%d)",
            lerobot_key, self._daemon_id,
            "RGB" if self._color_mode_is_rgb else "BGR",
            self.width, self.height, self.fps,
        )

    @staticmethod
    def _detect_rgb_mode(config: Any) -> bool:
        """LeRobot config 의 color_mode 가 RGB 인지. BGR 면 False."""
        color_mode = getattr(config, "color_mode", None)
        if color_mode is None:
            return True  # LeRobot 기본 RGB
        # ColorMode enum 비교 — name 으로 비교해서 import 안 함
        name = getattr(color_mode, "name", str(color_mode))
        return "RGB" in name.upper()

    # ------------------------------------------------------------ Camera API
    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client._reader is not None

    def connect(self, warmup: bool = True) -> None:
        """camera_daemon SHM 에 접속. 데몬이 안 떴으면 connect_timeout 까지 대기."""
        self._client = CameraClient(
            camera_id=self._daemon_id,
            stale_threshold_s=1.0,
            connect_timeout_s=10.0,
        )
        try:
            self._client.start()
        except RuntimeError as e:
            raise ConnectionError(
                f"[adapter:{self._lerobot_key}→{self._daemon_id}] "
                f"camera_daemon 연결 실패: {e}. 데몬이 실행 중인지 확인하세요."
            )

        if warmup:
            # 첫 프레임 도착 보장 (학습 시 LeRobot 의 warmup_s 와 동일 시맨틱)
            deadline = time.monotonic() + self._warmup_s
            while time.monotonic() < deadline:
                frame = self._client.read_latest()
                if frame is not None:
                    self._last_frame = frame
                    logger.info("[adapter:%s] warmup OK", self._daemon_id)
                    return
                time.sleep(0.05)
            logger.warning("[adapter:%s] warmup %.1fs 안에 첫 프레임 없음 (계속)",
                           self._daemon_id, self._warmup_s)

    def read(self, color_mode: Any = None, timeout_ms: int = 10000) -> np.ndarray:
        """싱크로너스 읽기 — 새 프레임이 올 때까지 대기 (블로킹)."""
        return self.async_read(timeout_ms=float(timeout_ms))

    def async_read(self, timeout_ms: float = 200) -> np.ndarray:
        """새 프레임이 timeout_ms 안에 도착하면 반환, 없으면 마지막 캐시.

        둘 다 없으면 TimeoutError (LeRobot 이 다음 cycle 에서 재시도).
        """
        if self._client is None:
            raise RuntimeError(f"[adapter:{self._daemon_id}] not connected")

        frame = self._client.read_new(timeout_s=timeout_ms / 1000.0)
        if frame is not None:
            self._last_frame = frame
            return self._convert(frame)

        # Timeout — fallback 으로 마지막 캐시 사용 (ACT 안 멈춤)
        if self._last_frame is not None:
            return self._convert(self._last_frame)

        raise TimeoutError(
            f"[adapter:{self._daemon_id}] no frame within {timeout_ms:.0f}ms and no cache"
        )

    def read_latest(self, max_age_ms: int = 500) -> np.ndarray:
        """현재 latest 프레임 즉시 반환 (newness 무시)."""
        if self._client is None:
            raise RuntimeError(f"[adapter:{self._daemon_id}] not connected")

        frame = self._client.read_latest()
        if frame is not None:
            self._last_frame = frame
            return self._convert(frame)

        if self._last_frame is not None:
            return self._convert(self._last_frame)

        raise RuntimeError(f"[adapter:{self._daemon_id}] no frame yet")

    def read_depth(self, timeout_ms: int = 200) -> np.ndarray:
        # SHM 에는 depth 없음. ACT 가 depth 안 쓰면 호출 안 됨.
        raise NotImplementedError(
            f"[adapter:{self._daemon_id}] depth not supported via camera_daemon"
        )

    def disconnect(self) -> None:
        if self._client is not None:
            self._client.stop()
            self._client = None
        self._last_frame = None

    @staticmethod
    def find_cameras() -> list:
        return []  # 하드웨어 발견은 daemon 의 역할

    # ------------------------------------------------------------ 내부
    def _convert(self, frame: np.ndarray) -> np.ndarray:
        """SHM 저장 색공간(BGR) → LeRobot 요구 색공간(RGB/BGR) 변환."""
        if self._color_mode_is_rgb:
            return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return frame
