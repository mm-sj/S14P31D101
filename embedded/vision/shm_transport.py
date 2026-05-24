"""POSIX shared memory 기반 카메라 프레임 IPC.

camera_daemon 이 raw numpy 프레임을 /dev/shm 에 직접 기록하면, 같은 머신의
여러 소비자(top_to_server, policy_daemon, wrist_to_server 등)가 인코딩/디코딩
없이 동일한 raw 데이터를 읽을 수 있다. ACT 가 raw 카메라로 학습된 경우에도
도메인 시프트 없이 그대로 사용 가능.

동기화: seqlock 패턴 (홀짝 frame_id)
    - 짝수 = 완료된 프레임 (읽기 OK)
    - 홀수 = writer 가 쓰는 중 (reader 는 대기)
    - reader 는 copy() 후 frame_id 재확인으로 torn read 방지

메모리 레이아웃 (카메라당 1개):
    offset 0   : uint64  frame_id     (seqlock — 0 = 초기, odd = writing, even = ready)
    offset 8   : float64 timestamp    (writer monotonic 시각)
    offset 16  : uint32  width
    offset 20  : uint32  height
    offset 24  : uint32  channels
    offset 28  : uint32  dtype_code   (1=uint8)
    offset 32-63: padding
    offset 64- : raw frame buffer (H × W × C × bytes_per_element)

SHM 이름: camera_<id>   (예: camera_top, camera_arm-left)
"""
from __future__ import annotations

import logging
import struct
import time
from multiprocessing import shared_memory
from typing import Optional

import numpy as np

logger = logging.getLogger("shm_transport")

HEADER_SIZE = 64
_HDR_FRAME_ID = 0
_HDR_TIMESTAMP = 8
_HDR_WIDTH = 16
_HDR_HEIGHT = 20
_HDR_CHANNELS = 24
_HDR_DTYPE_CODE = 28

_DTYPE_CODES = {
    np.dtype(np.uint8): 1,
    np.dtype(np.uint16): 2,
    np.dtype(np.float32): 3,
}
_CODE_TO_DTYPE = {v: k for k, v in _DTYPE_CODES.items()}


def _shm_name(camera_id: str) -> str:
    """카메라 ID → SHM 이름. POSIX 표준상 슬래시 금지, 길이 제한 있어 단순 prefix."""
    return f"camera_{camera_id}"


# ---------------------------------------------------------------------------
# Writer (camera_daemon 측)
# ---------------------------------------------------------------------------

class SharedMemoryWriter:
    """카메라 프레임을 shared memory 에 기록.

    camera_daemon 이 카메라당 하나씩 인스턴스화. 매 캡처마다 write(frame) 호출.
    seqlock 패턴으로 reader 와 torn read 회피.
    """

    def __init__(
        self,
        camera_id: str,
        height: int,
        width: int,
        channels: int = 3,
        dtype: np.dtype = np.uint8,
    ) -> None:
        self._camera_id = camera_id
        self._height = height
        self._width = width
        self._channels = channels
        self._dtype = np.dtype(dtype)

        if self._dtype not in _DTYPE_CODES:
            raise ValueError(f"지원하지 않는 dtype: {dtype}")

        frame_bytes = height * width * channels * self._dtype.itemsize
        total_bytes = HEADER_SIZE + frame_bytes

        # 이전 인스턴스 잔재가 남아있을 수 있음 (크래시 후 재시작 등) — 강제 정리.
        name = _shm_name(camera_id)
        try:
            existing = shared_memory.SharedMemory(name=name)
            existing.close()
            existing.unlink()
            logger.warning("[%s] 기존 SHM 잔재 제거", camera_id)
        except FileNotFoundError:
            pass

        self._shm = shared_memory.SharedMemory(create=True, size=total_bytes, name=name)

        # Header field views — 8-byte aligned 64-bit word 는 ARM/x86_64 모두 atomic.
        self._frame_id_view = np.ndarray((1,), dtype=np.uint64, buffer=self._shm.buf[_HDR_FRAME_ID:_HDR_FRAME_ID + 8])
        self._timestamp_view = np.ndarray((1,), dtype=np.float64, buffer=self._shm.buf[_HDR_TIMESTAMP:_HDR_TIMESTAMP + 8])

        # 헤더 초기화 (메타데이터)
        struct.pack_into("<I", self._shm.buf, _HDR_WIDTH, width)
        struct.pack_into("<I", self._shm.buf, _HDR_HEIGHT, height)
        struct.pack_into("<I", self._shm.buf, _HDR_CHANNELS, channels)
        struct.pack_into("<I", self._shm.buf, _HDR_DTYPE_CODE, _DTYPE_CODES[self._dtype])

        # Frame buffer view
        self._frame_buf = np.ndarray(
            (height, width, channels) if channels > 1 else (height, width),
            dtype=self._dtype,
            buffer=self._shm.buf[HEADER_SIZE:],
        )

        # 초기값 0 (reader 가 "아직 프레임 없음" 으로 인식)
        self._frame_id_view[0] = 0

        logger.info(
            "[%s] SHM writer 생성 (%dx%d×%d, total=%d bytes, name=%s)",
            camera_id, width, height, channels, total_bytes, name,
        )

    def write(self, frame: np.ndarray) -> None:
        """seqlock 패턴으로 프레임 기록.

        1. 현재 ID 읽어 OR 1 → 홀수 (writing)
        2. frame 복사
        3. timestamp 갱신
        4. ID += 1 → 짝수 (complete)
        """
        if frame.shape != self._frame_buf.shape:
            raise ValueError(
                f"[{self._camera_id}] frame shape mismatch: "
                f"expected {self._frame_buf.shape}, got {frame.shape}"
            )

        current = int(self._frame_id_view[0])
        # 짝수에서 OR 1 → 홀수 (in-progress)
        # 만약 누군가 비정상적으로 홀수 상태로 남겨놨다면 그래도 동일 값 → 다음 라인에서 +1 로 복구.
        self._frame_id_view[0] = current | 1

        np.copyto(self._frame_buf, frame)
        self._timestamp_view[0] = time.monotonic()

        # 완료 표시 (짝수)
        self._frame_id_view[0] = (current | 1) + 1

    @property
    def camera_id(self) -> str:
        return self._camera_id

    def close(self) -> None:
        try:
            self._shm.close()
            self._shm.unlink()
            logger.info("[%s] SHM unlink 완료", self._camera_id)
        except FileNotFoundError:
            pass
        except Exception:
            logger.exception("[%s] SHM close/unlink 실패", self._camera_id)


# ---------------------------------------------------------------------------
# Reader (소비자 측)
# ---------------------------------------------------------------------------

class SharedMemoryReader:
    """shared memory 에서 프레임 읽기. writer 와 같은 머신 내에서만 동작.

    `read_new(timeout_s)` — 새 프레임 도착까지 폴링 (블로킹). seqlock 검증.
    `read_latest()` — 현재 latest 프레임 즉시 반환 (단일 시도).
    """

    POLL_INTERVAL_S = 0.001  # 1ms
    HALF_POLL_S = 0.0005     # writer in-progress 일 때 더 짧게

    def __init__(self, camera_id: str) -> None:
        self._camera_id = camera_id
        name = _shm_name(camera_id)
        self._shm = shared_memory.SharedMemory(name=name)  # FileNotFoundError if 데몬 미실행

        # Header field views
        self._frame_id_view = np.ndarray((1,), dtype=np.uint64, buffer=self._shm.buf[_HDR_FRAME_ID:_HDR_FRAME_ID + 8])
        self._timestamp_view = np.ndarray((1,), dtype=np.float64, buffer=self._shm.buf[_HDR_TIMESTAMP:_HDR_TIMESTAMP + 8])

        width = struct.unpack_from("<I", self._shm.buf, _HDR_WIDTH)[0]
        height = struct.unpack_from("<I", self._shm.buf, _HDR_HEIGHT)[0]
        channels = struct.unpack_from("<I", self._shm.buf, _HDR_CHANNELS)[0]
        dtype_code = struct.unpack_from("<I", self._shm.buf, _HDR_DTYPE_CODE)[0]
        if dtype_code not in _CODE_TO_DTYPE:
            raise ValueError(
                f"[{camera_id}] 알 수 없는 dtype_code={dtype_code} — 데몬과 스키마 버전 불일치 가능"
            )
        dtype = _CODE_TO_DTYPE[dtype_code]

        self._width = width
        self._height = height
        self._channels = channels
        self._dtype = dtype

        self._frame_buf = np.ndarray(
            (height, width, channels) if channels > 1 else (height, width),
            dtype=dtype,
            buffer=self._shm.buf[HEADER_SIZE:],
        )

        self._last_seen_id = 0

        # reader는 SHM 소유자가 아니므로 resource_tracker 등록 해제.
        # Python SharedMemory는 create=False 시에도 resource_tracker에 등록해
        # 프로세스 종료 시 shm_unlink()를 호출한다 — writer(camera_daemon)가 살아있어도.
        # 해제하지 않으면 reader 프로세스 재시작마다 /dev/shm/camera_* 이름이 삭제된다.
        # 참고: https://bugs.python.org/issue39959
        try:
            from multiprocessing import resource_tracker as _rt
            _rt.unregister(self._shm._name, "shared_memory")
        except Exception:
            pass

        logger.info(
            "[%s] SHM reader 연결 (%dx%d×%d, name=%s)",
            camera_id, width, height, channels, name,
        )

    @property
    def camera_id(self) -> str:
        return self._camera_id

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def channels(self) -> int:
        return self._channels

    def get_frame_id(self) -> int:
        """현재 frame_id. 0 = 아직 첫 프레임 없음. stale 검사용."""
        return int(self._frame_id_view[0])

    def read_new(self, timeout_s: float = 1.0) -> Optional[np.ndarray]:
        """새 프레임 (last_seen_id 와 다른 짝수 ID) 이 올 때까지 폴링.

        반환:
            np.ndarray — 새 프레임 (writer 영역에서 안전하게 복사)
            None       — timeout_s 안에 새 프레임 없음

        torn read 방지: copy 후 frame_id 가 변하지 않았는지 재확인. 변했으면 재시도.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            id1 = int(self._frame_id_view[0])

            if id1 == 0:
                # 아직 첫 프레임 없음
                time.sleep(self.POLL_INTERVAL_S)
                continue

            if id1 & 1:
                # writer in-progress, 짧게 대기
                time.sleep(self.HALF_POLL_S)
                continue

            if id1 == self._last_seen_id:
                # 새 프레임 없음
                time.sleep(self.POLL_INTERVAL_S)
                continue

            # 짝수이고 새 ID — 복사 시도
            frame = self._frame_buf.copy()

            # 복사 도중 writer 가 끼었는지 검증
            id2 = int(self._frame_id_view[0])
            if id1 == id2:
                self._last_seen_id = id1
                return frame
            # else: writer 가 도중에 새 프레임 썼음 → 재시도

        return None

    def read_latest(self) -> Optional[np.ndarray]:
        """현재 latest 프레임 즉시 반환 (newness 무시). 재시도 3회까지.

        ACT 같이 자체 cadence 로 도는 호출자가 "최신 프레임이면 뭐든" 받을 때 사용.
        """
        for _ in range(3):
            id1 = int(self._frame_id_view[0])
            if id1 == 0 or (id1 & 1):
                time.sleep(self.POLL_INTERVAL_S)
                continue
            frame = self._frame_buf.copy()
            id2 = int(self._frame_id_view[0])
            if id1 == id2:
                self._last_seen_id = id1
                return frame
        return None

    def close(self) -> None:
        """SHM 해제 (unlink 는 writer 의 책임이라 안 함)."""
        try:
            self._shm.close()
        except Exception:
            pass
