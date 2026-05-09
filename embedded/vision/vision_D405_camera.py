"""Intel RealSense D405 카메라 래퍼 (Jabis 거북목·졸음 감지용).

배치 위치: embedded/vision/d405_camera.py (vision 루트)
- D405는 카메라 하드웨어 계층이므로 posture 외 다른 기능에서도 재사용 가능.

설계 포인트
-----------
- D405는 근거리 특화 (이상 작동 7~50cm)이므로,
  사용자 얼굴까지 거리(보통 40~70cm)는 권장 범위의 **상한 근처**이다.
  → depth hole(값 0) 발생 가능성 고려한 헬퍼 포함 (sample_depth, is_depth_valid).

- RGB와 Depth가 D405는 같은 센서 ISP에서 나와 원천적으로 정렬되어 있지만,
  `rs.align`을 명시적으로 적용해 프레임 간 미세 차이를 제거한다.

- 3D 지표(① 3D 버전, ③ Z-offset) 계산에 필요한
  `deproject(u, v, depth_m)` — 픽셀 → 실제 3D 좌표(mm) 역투영 헬퍼 제공.

- 기존 Jabis(구명)의 RealsenseCamera와 인터페이스 일관성 유지:
  start() / read() / stop() 패턴.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("D405Camera")


@dataclass
class D405Frame:
    """D405에서 얻은 한 쌍의 프레임 묶음.

    Attributes
    ----------
    color : np.ndarray
        BGR 이미지 (H, W, 3), dtype=uint8
    depth_colormap : np.ndarray
        시각화용 컬러맵 (H, W, 3), dtype=uint8
    depth_frame : object
        pyrealsense2 depth_frame 객체. deproject()에 필요하므로 원본 보관.
    depth_raw : np.ndarray
        raw depth 배열 (H, W), dtype=uint16, 단위=depth unit (기본 0.1mm)
    """
    color: np.ndarray
    depth_colormap: np.ndarray
    depth_frame: object
    depth_raw: np.ndarray


class D405Camera:
    """Intel RealSense D405 카메라 래퍼.

    사용 예::

        cam = D405Camera()
        cam.start()
        try:
            while True:
                frame = cam.read()
                if frame is None:
                    continue
                # 픽셀 (u, v)의 실제 3D 좌표 (mm)
                depth_m = cam.sample_depth(frame, u=640, v=360, window=5)
                if depth_m is not None:
                    x_mm, y_mm, z_mm = cam.deproject(640, 360, depth_m)
        finally:
            cam.stop()
    """

    def __init__(
        self,
        width: int = 1280,
        height: int = 720,
        fps: int = 30,
    ) -> None:
        """D405 스트림 설정.

        Parameters
        ----------
        width, height : int
            RGB + Depth 해상도. D405는 1280x720 권장 (정확도 최상).
        fps : int
            스트림 FPS. 30 고정 권장.
        """
        # pyrealsense2는 Linux/Windows에서만 동작 (macOS 미지원)이므로
        # 런타임에 import하여 플랫폼별 import 오류를 지연시킨다.
        import pyrealsense2 as rs
        self._rs = rs

        self._width = width
        self._height = height
        self._fps = fps

        # pipeline: 스트림 제어의 최상위 객체
        self._pipeline = rs.pipeline()

        # config: 어떤 스트림을 어떤 포맷으로 받을지 설정
        self._config = rs.config()
        # 같은 USB 버스에 D456 이 함께 붙어있으면 시리얼 미지정 시 D456 을
        # 먼저 잡아 D456 측 init 이 'Device or resource busy' 로 실패하므로 명시 매핑.
        import os as _os
        _serial = _os.getenv("D405_SERIAL", "315122271117")
        if _serial:
            self._config.enable_device(_serial)
        # color stream: BGR8 (OpenCV 호환)
        self._config.enable_stream(
            rs.stream.color, width, height, rs.format.bgr8, fps
        )
        # depth stream: Z16 (16bit unsigned, 단위는 depth_scale로 환산)
        self._config.enable_stream(
            rs.stream.depth, width, height, rs.format.z16, fps
        )

        # colorizer: depth를 시각화용 컬러맵(BGR)으로 변환
        self._colorizer = rs.colorizer()

        # align: depth를 color 좌표계로 정렬 (픽셀 단위 대응)
        # D405는 RGB와 Depth가 같은 센서에서 나와 이미 거의 정렬되어 있지만,
        # 명시적으로 적용하면 좀 더 안전하다.
        self._align = rs.align(rs.stream.color)

        # 시작 후 채워지는 값들
        self._profile = None
        self._depth_intrinsics = None  # type: Optional[object]
        self._depth_scale = None       # type: Optional[float]  # depth unit → meter

        # USB EPIPE / control stall 등으로 wait_for_frames 가 None 만 반환하면
        # 영영 None 만 받게 되는 결함 (vision_to_server 가 read() None 시 sleep+continue 만 함).
        # 일정 횟수 연속 None 이면 pipeline 재초기화로 자동 복구.
        # 재초기화 자체가 stall 일 수 있으므로 cooldown 두고, 실패해도 다음 호출에서 또 시도.
        self._consecutive_nones = 0
        self._reinit_after_n_nones = 30        # ≈ wait_for_frames 30회 실패
        self._reinit_cooldown_s = 5.0          # 재초기화 시도 간 최소 간격
        self._reinit_backoff_s = 0.7           # stop() 후 start() 사이 대기 (USB teardown)
        self._last_reinit_at = 0.0

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    def start(self) -> None:
        """파이프라인 시작 + intrinsics/depth_scale 캐시."""
        self._profile = self._pipeline.start(self._config)

        # depth intrinsics (fx, fy, ppx, ppy 등) — 역투영에 필수
        depth_stream = self._profile.get_stream(self._rs.stream.depth)
        self._depth_intrinsics = (
            depth_stream.as_video_stream_profile().get_intrinsics()
        )

        # depth_scale: raw depth 값(uint16) × scale = 실제 거리(미터)
        # D405는 기본 0.0001m(=0.1mm)이지만 장치마다 다를 수 있어 런타임에 획득.
        depth_sensor = self._profile.get_device().first_depth_sensor()
        self._depth_scale = depth_sensor.get_depth_scale()

    def stop(self) -> None:
        """파이프라인 종료."""
        if self._profile is not None:
            try:
                self._pipeline.stop()
            except Exception:
                pass
            finally:
                self._profile = None

    def _try_reinit(self) -> bool:
        """USB EPIPE 등 누적된 stall 후 pipeline 재초기화.

        cooldown 안에 재시도하지 않도록 가드. 실패해도 다음 호출에서 다시 시도.
        Returns: 재초기화 성공 여부.
        """
        import time as _time
        now = _time.monotonic()
        if now - self._last_reinit_at < self._reinit_cooldown_s:
            return False
        self._last_reinit_at = now

        try:
            self.stop()
        except Exception:
            pass
        _time.sleep(self._reinit_backoff_s)

        # pipeline 객체는 재사용 가능 (librealsense API 보장).
        # config 도 동일하게 enable_device(시리얼) + 두 스트림 enable 상태 유지.
        try:
            self.start()
            logger.warning("D405 pipeline 자동 재초기화 성공 (연속 None %d 회 후)", self._consecutive_nones)
            self._consecutive_nones = 0
            return True
        except Exception as e:
            # 다음 read() 에서 또 시도. 카운터는 초기화 안 함 → 즉시 재시도 차단되지만 cooldown 후 재진입.
            logger.warning("D405 pipeline 재초기화 실패: %s (cooldown 후 재시도)", e)
            return False

    # ------------------------------------------------------------------
    # 프레임 획득
    # ------------------------------------------------------------------
    def read(self, timeout_ms: int = 3000) -> Optional[D405Frame]:
        """프레임 한 쌍을 읽어 D405Frame으로 반환. 실패/타임아웃 시 None.

        N회 연속 None 누적 시 자동으로 pipeline 재초기화 시도 (cooldown 적용).
        """
        if self._profile is None:
            # 재초기화 실패 후 _profile 이 None 인 상태에서 호출되면 다시 start 시도.
            if not self._try_reinit():
                return None

        try:
            frames = self._pipeline.wait_for_frames(timeout_ms=timeout_ms)
        except Exception:
            self._consecutive_nones += 1
            if self._consecutive_nones >= self._reinit_after_n_nones:
                self._try_reinit()
            return None

        # align: depth를 color 좌표계로 맞춤 → 같은 (u,v)가 같은 실제 지점
        aligned = self._align.process(frames)

        color_frame = aligned.get_color_frame()
        depth_frame = aligned.get_depth_frame()

        if not color_frame or not depth_frame:
            self._consecutive_nones += 1
            if self._consecutive_nones >= self._reinit_after_n_nones:
                self._try_reinit()
            return None

        # 정상 프레임 — 카운터 초기화
        self._consecutive_nones = 0

        # numpy 배열로 변환
        color = np.asanyarray(color_frame.get_data())        # (H, W, 3) BGR uint8
        depth_raw = np.asanyarray(depth_frame.get_data())    # (H, W) uint16
        depth_colormap = np.asanyarray(
            self._colorizer.colorize(depth_frame).get_data()
        )  # (H, W, 3) BGR uint8

        return D405Frame(
            color=color,
            depth_colormap=depth_colormap,
            depth_frame=depth_frame,
            depth_raw=depth_raw,
        )

    # ------------------------------------------------------------------
    # Depth 샘플링 & 3D 역투영 (거북목 지표 계산용)
    # ------------------------------------------------------------------
    def sample_depth(
        self,
        frame: D405Frame,
        u: int,
        v: int,
        window: int = 5,
    ) -> Optional[float]:
        """픽셀 (u, v) 주변 window×window 영역의 median depth(m)를 반환.

        단일 픽셀 depth는 노이즈가 크고 hole(값 0)이 자주 생긴다.
        → 주변 영역의 median을 취해 안정적인 값을 얻는다.

        Parameters
        ----------
        frame : D405Frame
            read()로 얻은 프레임.
        u, v : int
            샘플링할 픽셀 좌표 (OpenCV 관습: u=x, v=y).
        window : int
            샘플링 정사각형 한 변의 길이 (픽셀, 홀수 권장).

        Returns
        -------
        float | None
            유효한 median depth (단위: 미터). 유효 픽셀이 하나도 없으면 None.
        """
        h, w = frame.depth_raw.shape
        half = window // 2

        # 이미지 경계 밖이면 None
        u0, u1 = max(u - half, 0), min(u + half + 1, w)
        v0, v1 = max(v - half, 0), min(v + half + 1, h)
        if u1 <= u0 or v1 <= v0:
            return None

        patch = frame.depth_raw[v0:v1, u0:u1]

        # raw depth가 0인 픽셀은 hole(측정 실패) → 제외
        valid = patch[patch > 0]
        if valid.size == 0:
            return None

        # median은 outlier에 강함 (예: 옷/머리카락 경계의 튀는 값)
        median_raw = float(np.median(valid))

        # raw × depth_scale = 미터
        return median_raw * self._depth_scale

    def deproject(
        self,
        u: float,
        v: float,
        depth_m: float,
    ) -> tuple[float, float, float]:
        """픽셀 (u, v) + depth(m) → 실제 3D 좌표 (mm).

        카메라 좌표계:
          +X = 오른쪽, +Y = 아래, +Z = 앞(피사체 방향)
        단위: 밀리미터로 반환 (거북목 지표 계산이 mm 단위로 편함).

        Parameters
        ----------
        u, v : float
            픽셀 좌표 (float 허용: landmark 소수점 값).
        depth_m : float
            해당 픽셀의 depth (미터). sample_depth()의 반환값을 넣으면 됨.

        Returns
        -------
        (x_mm, y_mm, z_mm) : tuple[float, float, float]
        """
        if self._depth_intrinsics is None:
            raise RuntimeError("start()를 먼저 호출하세요")

        # pyrealsense2의 역투영 함수: [u, v], depth(미터) → [x, y, z](미터)
        point_m = self._rs.rs2_deproject_pixel_to_point(
            self._depth_intrinsics, [float(u), float(v)], float(depth_m)
        )
        # 미터 → 밀리미터
        return point_m[0] * 1000.0, point_m[1] * 1000.0, point_m[2] * 1000.0

    def is_depth_valid(
        self,
        depth_m: Optional[float],
        min_m: float = 0.10,
        max_m: float = 0.70,
    ) -> bool:
        """depth 값이 판정에 쓸 만큼 유효한지 체크.

        Jabis 사용 상황에서 사용자 얼굴/상반신은 보통 30~70cm.
        - D405 이상 작동 범위: 7cm ~ 50cm
        - 50cm 초과 시에도 값 자체는 나오지만 노이즈 증가.
        - 70cm를 초과하는 값은 사용자가 아닌 뒷배경일 가능성 높음 → 무시.

        이 함수가 False를 반환하면 2D fallback으로 분기해야 한다.
        """
        if depth_m is None:
            return False
        return min_m <= depth_m <= max_m

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def fps(self) -> int:
        return self._fps

    @property
    def depth_intrinsics(self):
        """pyrealsense2 intrinsics 객체. 외부에서 custom 역투영 할 때 사용."""
        return self._depth_intrinsics

    @property
    def depth_scale(self) -> Optional[float]:
        """raw depth unit → meter 변환 계수."""
        return self._depth_scale


# ----------------------------------------------------------------------
# 디버그/검증용 단독 실행
# ----------------------------------------------------------------------
def _debug_main() -> None:
    """마우스 클릭한 픽셀의 실제 3D 좌표(mm)를 표시하는 데모.

    Day 1 검증 목적:
      - RGB/Depth 정렬이 맞는지 시각적으로 확인
      - 얼굴 중앙을 클릭해 depth가 40~70cm 범위로 나오는지
      - depth hole이 어느 영역에서 자주 뜨는지 관찰
    """
    cam = D405Camera(width=1280, height=720, fps=30)
    cam.start()

    # 마우스 클릭 위치 저장
    click_state = {"uv": None}

    def on_mouse(event, x, y, flags, param):
        # 표시 화면은 원본의 1/2 스케일이고 좌측이 RGB, 우측이 depth colormap.
        # 클릭은 좌측(RGB) 영역만 받아 원본 해상도 좌표로 환산한다.
        if event == cv2.EVENT_LBUTTONDOWN:
            half_w = cam.width // 2
            if x < half_w:
                click_state["uv"] = (x * 2, y * 2)

    cv2.namedWindow("D405 Debug")
    cv2.setMouseCallback("D405 Debug", on_mouse)

    print("=" * 60)
    print("D405 Debug Mode")
    print(f"  - 해상도: {cam.width}x{cam.height} @ {cam.fps}fps")
    print(f"  - depth_scale: {cam.depth_scale}")
    print("  - 화면을 클릭하면 해당 픽셀의 3D 좌표(mm) 출력")
    print("  - 'q' 키: 종료")
    print("=" * 60)

    try:
        while True:
            frame = cam.read()
            if frame is None:
                continue

            vis = frame.color.copy()

            # 클릭한 픽셀의 3D 좌표 표시
            if click_state["uv"] is not None:
                u, v = click_state["uv"]
                depth_m = cam.sample_depth(frame, u, v, window=5)

                # 클릭 지점 마커
                cv2.drawMarker(vis, (u, v), (0, 255, 255),
                               markerType=cv2.MARKER_CROSS,
                               markerSize=20, thickness=2)

                if depth_m is None:
                    info = f"({u},{v}) depth=HOLE"
                elif not cam.is_depth_valid(depth_m):
                    info = f"({u},{v}) depth={depth_m*100:.1f}cm [RANGE OUT]"
                else:
                    x_mm, y_mm, z_mm = cam.deproject(u, v, depth_m)
                    info = (f"({u},{v}) "
                            f"X={x_mm:+.0f} Y={y_mm:+.0f} Z={z_mm:.0f} mm")

                cv2.putText(vis, info, (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                            (0, 255, 255), 2)

            # 안내 문구
            cv2.putText(vis, "Click: 3D coord | q: quit",
                        (10, cam.height - 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (255, 255, 255), 1)

            # RGB | depth colormap 나란히 (노트북 화면에 맞게 절반 축소)
            h, w = vis.shape[:2]
            vis_small = cv2.resize(vis, (w // 2, h // 2))
            depth_small = cv2.resize(frame.depth_colormap, (w // 2, h // 2))
            combined = np.hstack((vis_small, depth_small))
            cv2.imshow("D405 Debug", combined)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cam.stop()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    _debug_main()