"""camera_daemon 의 shared memory 출력을 읽는 로컬 클라이언트.

같은 머신의 다른 프로세스(top_to_server, wrist_to_server, policy_daemon 등)가
사용. `RealsenseCamera` 와 호환되는 인터페이스(start / stop / read / read_new /
depth_intrinsics / width / height)를 제공해 드롭인 교체 가능.

특징:
    - SHM 기반 raw 프레임 (ACT 학습 도메인과 동일, JPEG 손실 없음)
    - read_new(timeout): 새 프레임 도착까지 대기 (캡처 cadence 동기화)
    - read_latest(): 즉시 반환 (ACT 자체 30Hz 루프 용)
    - 데몬 죽음 자동 감지 + 재접속 (500ms stale threshold)
"""
from __future__ import annotations

import logging
import time
from typing import Optional, Tuple

import numpy as np

from vision.shm_transport import SharedMemoryReader

logger = logging.getLogger("camera_client")


class CameraClient:
    """camera_daemon SHM 클라이언트 (RealsenseCamera 호환).

    Args:
        camera_id: 카메라 식별자 (예: "top", "arm-left", "front").
        stale_threshold_s: 마지막 새 프레임 이후 이 시간 안에 새 프레임 없으면
            데몬 죽음으로 보고 재접속 시도.
        connect_timeout_s: start() 호출 시 데몬 SHM 가 준비될 때까지 대기 시간.
    """

    def __init__(
        self,
        camera_id: str,
        stale_threshold_s: float = 0.5,
        connect_timeout_s: float = 5.0,
    ) -> None:
        self._camera_id = camera_id
        self._stale_threshold_s = stale_threshold_s
        self._connect_timeout_s = connect_timeout_s

        self._reader: Optional[SharedMemoryReader] = None
        self._last_frame_at: float = 0.0

    # ---------------------------------------------------------- RealsenseCamera 호환
    def start(self) -> None:
        """데몬 SHM 에 접속. 데몬이 아직 안 떴으면 connect_timeout_s 까지 재시도."""
        self._connect(timeout_s=self._connect_timeout_s)
        if self._reader is None:
            raise RuntimeError(
                f"[{self._camera_id}] camera_daemon SHM 접속 실패 "
                f"({self._connect_timeout_s}s 초과). 데몬이 실행 중인지 확인하세요."
            )
        # 첫 프레임 도착까지 짧게 대기 (데몬이 캡처 시작했는지 검증)
        first = self.read_new(timeout_s=2.0)
        if first is None:
            logger.warning("[%s] 첫 프레임이 2초 안에 도착하지 않음", self._camera_id)

    def stop(self) -> None:
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def read(self) -> Optional[Tuple[np.ndarray, None, None]]:
        """RealsenseCamera.read() 호환 — 즉시 반환 (latest).

        반환:
            (color_image, None, None) — depth_colormap / depth_frame 항상 None
            None — latest 프레임 없음
        """
        frame = self.read_latest()
        if frame is None:
            return None
        return frame, None, None

    def read_new(self, timeout_s: float = 1.0) -> Optional[np.ndarray]:
        """새 프레임이 도착할 때까지 대기 후 반환. 캡처 cadence 와 자연 동기화.

        반환:
            np.ndarray — 새 raw frame
            None       — timeout
        """
        if not self._ensure_connected():
            return None

        assert self._reader is not None
        frame = self._reader.read_new(timeout_s=timeout_s)
        if frame is not None:
            self._last_frame_at = time.monotonic()
        else:
            # 새 프레임 없음 — stale 검사로 재접속 트리거할지 결정
            self._check_stale_and_reconnect()
        return frame

    def read_latest(self) -> Optional[np.ndarray]:
        """현재 latest 프레임 즉시 반환 (newness 무시). ACT 자체 cadence 용."""
        if not self._ensure_connected():
            return None
        assert self._reader is not None
        frame = self._reader.read_latest()
        if frame is not None:
            self._last_frame_at = time.monotonic()
        return frame

    # RealsenseCamera 호환 속성들 (depth 는 SHM 에 없음)
    @property
    def depth_intrinsics(self):
        return None

    @property
    def width(self) -> int:
        return self._reader.width if self._reader else 640

    @property
    def height(self) -> int:
        return self._reader.height if self._reader else 480

    # ---------------------------------------------------------- 내부 — 연결/재접속
    def _ensure_connected(self) -> bool:
        """reader 가 None 이면 빠르게 한 번 재접속 시도."""
        if self._reader is None:
            self._connect(timeout_s=0.1)
        return self._reader is not None

    def _connect(self, timeout_s: float) -> None:
        """SHM 에 접속 시도. timeout_s 동안 재시도. 실패해도 예외 안 던짐 (caller 가 판단)."""
        if self._reader is not None:
            try:
                self._reader.close()
            except Exception:
                pass
            self._reader = None

        deadline = time.monotonic() + timeout_s
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                self._reader = SharedMemoryReader(self._camera_id)
                self._last_frame_at = time.monotonic()
                logger.info("[%s] camera_daemon SHM 접속 성공", self._camera_id)
                return
            except FileNotFoundError as e:
                last_err = e
                time.sleep(0.2)
            except Exception as e:
                last_err = e
                time.sleep(0.5)

        if last_err is not None and timeout_s >= 1.0:
            logger.warning("[%s] SHM 접속 실패 (%.1fs): %s", self._camera_id, timeout_s, last_err)

    def _check_stale_and_reconnect(self) -> None:
        """오래 새 프레임 없으면 SHM 재접속 (데몬 재시작 대응)."""
        if self._last_frame_at == 0.0:
            return  # 한 번도 받은 적 없음 — start() 가 처리
        if time.monotonic() - self._last_frame_at <= self._stale_threshold_s:
            return

        logger.warning(
            "[%s] %.1fs 동안 새 프레임 없음 — SHM 재접속 시도",
            self._camera_id, time.monotonic() - self._last_frame_at,
        )
        self._connect(timeout_s=0.5)
