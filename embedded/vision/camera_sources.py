"""카메라 소스 추상화.

여러 종류의 카메라(RealSense, V4L2 웹캠)를 동일한 인터페이스로 추상화한다.
camera_daemon 이 이 인터페이스 위에 동작하므로, 새 카메라 종류를 지원하려면
이 모듈에 source 클래스를 추가하면 된다.

지원 종류:
    - RealSenseSource — D456 / D405 등 Intel RealSense (pyrealsense2)
    - V4L2Source      — 손목 UVC 웹캠 (cv2.VideoCapture, V4L2 backend)
"""
from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("camera_sources")


class CameraSource(ABC):
    """카메라 소스 공통 인터페이스.

    구현체는 open() 으로 하드웨어 점유, read() 로 최신 컬러 프레임 반환,
    close() 로 자원 해제. 일시적 실패는 내부에서 자가 복구해야 하며,
    영구 실패 시 close() 후 RuntimeError 를 throw.
    """

    def __init__(self, camera_id: str, width: int = 640, height: int = 480, fps: int = 30) -> None:
        self.camera_id = camera_id
        self.width = width
        self.height = height
        self.fps = fps

    @abstractmethod
    def open(self) -> None:
        """카메라 자원 점유 + 스트림 시작."""

    @abstractmethod
    def read(self) -> Optional[np.ndarray]:
        """최신 컬러 프레임 (BGR uint8, shape=(H, W, 3)) 또는 None.

        호출이 짧게 블로킹할 수 있음. 일시적 실패는 None 반환 (호출자가 재시도).
        """

    @abstractmethod
    def close(self) -> None:
        """자원 해제 (idempotent)."""


# ---------------------------------------------------------------------------
# RealSense (D456, D405)
# ---------------------------------------------------------------------------

class RealSenseSource(CameraSource):
    """Intel RealSense 카메라 (pyrealsense2).

    USB EPIPE / control stall 등 일시 실패 시 N 회 연속 None 누적 후 pipeline
    재초기화로 자동 복구. cooldown 으로 폭주 방지.
    """

    REINIT_AFTER_N_NONES = 30
    REINIT_COOLDOWN_S = 5.0
    REINIT_BACKOFF_S = 0.7

    def __init__(
        self,
        camera_id: str,
        serial: str,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
    ) -> None:
        super().__init__(camera_id, width, height, fps)
        self._serial = serial

        # pyrealsense2 는 Linux 전용. 런타임 import.
        import pyrealsense2 as rs
        self._rs = rs

        self._pipeline: Optional[object] = None
        self._profile: Optional[object] = None
        self._consecutive_nones = 0
        self._last_reinit_at = 0.0
        self._on_depth = None
        self._depth_intrinsics_dict: Optional[dict] = None

    def set_depth_callback(self, fn) -> None:
        """depth 프레임 콜백 등록. fn(depth_raw: np.ndarray) 형태. None 이면 해제."""
        self._on_depth = fn

    @property
    def depth_intrinsics_dict(self) -> Optional[dict]:
        """depth 스트림 intrinsics + scale. open() 후 사용 가능."""
        return self._depth_intrinsics_dict

    def open(self) -> None:
        rs = self._rs
        self._pipeline = rs.pipeline()
        config = rs.config()
        if self._serial:
            config.enable_device(self._serial)
        config.enable_stream(rs.stream.color, self.width, self.height, rs.format.bgr8, self.fps)
        if self._on_depth is not None:
            config.enable_stream(rs.stream.depth, self.width, self.height, rs.format.z16, self.fps)
        self._profile = self._pipeline.start(config)

        if self._on_depth is not None:
            depth_stream = self._profile.get_stream(rs.stream.depth)
            intr = depth_stream.as_video_stream_profile().get_intrinsics()
            depth_sensor = self._profile.get_device().first_depth_sensor()
            self._depth_intrinsics_dict = {
                "width": intr.width, "height": intr.height,
                "fx": intr.fx, "fy": intr.fy,
                "ppx": intr.ppx, "ppy": intr.ppy,
                "depth_scale": depth_sensor.get_depth_scale(),
            }
            logger.info("[%s] depth intrinsics: %s", self.camera_id, self._depth_intrinsics_dict)

        logger.info("[%s] RealSense 시작 (serial=%s, %dx%d@%d, depth=%s)",
                    self.camera_id, self._serial, self.width, self.height, self.fps,
                    self._on_depth is not None)

    def read(self) -> Optional[np.ndarray]:
        if self._profile is None:
            if not self._try_reinit():
                return None

        try:
            frames = self._pipeline.wait_for_frames(timeout_ms=3000)
        except Exception:
            self._consecutive_nones += 1
            if self._consecutive_nones >= self.REINIT_AFTER_N_NONES:
                self._try_reinit()
            return None

        color = frames.get_color_frame()
        if not color:
            self._consecutive_nones += 1
            if self._consecutive_nones >= self.REINIT_AFTER_N_NONES:
                self._try_reinit()
            return None

        if self._on_depth is not None:
            depth = frames.get_depth_frame()
            if depth:
                try:
                    self._on_depth(np.asanyarray(depth.get_data()))
                except Exception:
                    pass

        self._consecutive_nones = 0
        return np.asanyarray(color.get_data())

    def _try_reinit(self) -> bool:
        now = time.monotonic()
        if now - self._last_reinit_at < self.REINIT_COOLDOWN_S:
            return False
        self._last_reinit_at = now

        try:
            self.close()
        except Exception:
            pass
        time.sleep(self.REINIT_BACKOFF_S)

        try:
            self.open()
            logger.warning("[%s] RealSense pipeline 자동 재초기화 성공", self.camera_id)
            self._consecutive_nones = 0
            return True
        except Exception as e:
            logger.warning("[%s] RealSense 재초기화 실패: %s", self.camera_id, e)
            return False

    def close(self) -> None:
        if self._pipeline is not None:
            try:
                self._pipeline.stop()
            except Exception:
                pass
        self._pipeline = None
        self._profile = None


# ---------------------------------------------------------------------------
# V4L2 (wrist 웹캠)
# ---------------------------------------------------------------------------

class V4L2Source(CameraSource):
    """UVC 웹캠 (cv2.VideoCapture + V4L2 백엔드).

    by-path device 경로 지원. open() 실패 시 짧은 재시도 (USB 인식 지연 대비).
    """

    OPEN_RETRY_S = 5.0
    OPEN_RETRY_INTERVAL_S = 0.5

    def __init__(
        self,
        camera_id: str,
        device: str,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
        fourcc: str = "MJPG",
    ) -> None:
        super().__init__(camera_id, width, height, fps)
        self._device = device
        self._fourcc = fourcc
        self._cap: Optional[cv2.VideoCapture] = None

    def open(self) -> None:
        deadline = time.monotonic() + self.OPEN_RETRY_S
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                cap = cv2.VideoCapture(self._device, cv2.CAP_V4L2)
                if cap.isOpened():
                    # FOURCC / 해상도 / fps 설정 (best-effort)
                    if self._fourcc:
                        fourcc_int = cv2.VideoWriter_fourcc(*self._fourcc)
                        cap.set(cv2.CAP_PROP_FOURCC, fourcc_int)
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                    cap.set(cv2.CAP_PROP_FPS, self.fps)
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # 버퍼 1프레임 → 최신 프레임 즉시 반환, 딜레이 감소
                    self._cap = cap
                    logger.info("[%s] V4L2 시작 (%s, %s, %dx%d@%d)",
                                self.camera_id, self._device, self._fourcc,
                                self.width, self.height, self.fps)
                    return
                cap.release()
            except Exception as e:
                last_err = e
            time.sleep(self.OPEN_RETRY_INTERVAL_S)

        raise RuntimeError(
            f"[{self.camera_id}] V4L2 open 실패 ({self._device}, {self.OPEN_RETRY_S}s 초과): {last_err}"
        )

    def read(self) -> Optional[np.ndarray]:
        if self._cap is None:
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        return frame

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
        self._cap = None


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def make_source(config: dict) -> CameraSource:
    """설정 dict 으로부터 CameraSource 인스턴스 생성.

    config 필수 키: id, type
    type 별 추가 키:
        realsense: serial
        v4l2: device, (optional) fourcc

    공통 옵션: width, height, fps (없으면 기본값)
    환경변수 치환: 값이 "${VAR:-default}" 형식이면 os.environ 에서 가져옴.
    """
    cam_id = config["id"]
    cam_type = config["type"]
    width = int(config.get("width", 640))
    height = int(config.get("height", 480))
    fps = int(config.get("fps", 30))

    if cam_type == "realsense":
        serial = _expand_env(config.get("serial", ""))
        return RealSenseSource(cam_id, serial=serial, width=width, height=height, fps=fps)

    if cam_type == "v4l2":
        device = _expand_env(config.get("device", ""))
        fourcc = config.get("fourcc", "MJPG")
        if not device:
            raise ValueError(f"[{cam_id}] v4l2 카메라는 device 경로가 필요합니다")
        return V4L2Source(cam_id, device=device, width=width, height=height, fps=fps, fourcc=fourcc)

    raise ValueError(f"[{cam_id}] 알 수 없는 카메라 타입: {cam_type}")


_ENV_PATTERN_RE = None


def _expand_env(value: str) -> str:
    """`${VAR}` 또는 `${VAR:-default}` 형식 환경변수 치환.

    PyYAML 가 직접 지원하지 않아 간단히 구현.
    """
    if not isinstance(value, str):
        return value

    import re
    global _ENV_PATTERN_RE
    if _ENV_PATTERN_RE is None:
        _ENV_PATTERN_RE = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)(?::-([^}]*))?\}")

    def _sub(m: re.Match) -> str:
        var_name = m.group(1)
        default = m.group(2) or ""
        return os.environ.get(var_name, default)

    return _ENV_PATTERN_RE.sub(_sub, value)
