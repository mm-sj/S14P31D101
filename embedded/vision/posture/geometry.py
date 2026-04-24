"""자세 감지용 순수 기하 계산 함수.

depth 기반 3D 좌표·각도 계산, forward offset, CVA(3D / MediaPipe) 산출.
각 함수는 파라미터에서 필요한 정보만 받아 결과 dict를 반환. 상태 없음.
"""

from __future__ import annotations

import numpy as np

from vision.posture.thresholds import (
    CVA_THRESHOLD_DEG,
    CVA_WARN_DEG,
    DEPTH_MAX_M,
    DEPTH_MIN_M,
)
from vision.vision_D405_camera import D405Camera
from vision.vision_pose import MPPoseLandmarks, PoseLandmarks


def depth_in_range(depth_m) -> bool:
    """compute_* 함수용 depth 유효성 체크 (D405 트래킹 범위)."""
    if depth_m is None:
        return False
    return DEPTH_MIN_M <= depth_m <= DEPTH_MAX_M


def compute_shoulder_geometry(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> tuple[np.ndarray | None, tuple[int, int] | None, float | None]:
    """어깨 mid의 (3D mm, 픽셀, 어깨 사이 px 거리) 추출.

    - 3D는 D405 depth 유효할 때만 반환, hole이면 None.
    - 픽셀 / 어깨 거리는 좌·우 어깨 keypoint만 보이면 항상 산출.
    - 어깨 keypoint 미검출 시 (None, None, None).
    """
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if not (ls and rs):
        return None, None, None

    mid_u = int((ls.x + rs.x) / 2)
    mid_v = int((ls.y + rs.y) / 2)
    dist_px = float(np.hypot(ls.x - rs.x, ls.y - rs.y))

    shoulder_3d_mm: np.ndarray | None = None
    depth_m = cam.sample_depth(frame, mid_u, mid_v, window=7)
    if depth_in_range(depth_m):
        shoulder_3d_mm = np.asarray(
            cam.deproject(mid_u, mid_v, depth_m), dtype=float
        )

    return shoulder_3d_mm, (mid_u, mid_v), dist_px


def compute_shoulder_yaw_deg(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> float | None:
    """좌·우 어깨 3D z 차이로 어깨 라인의 yaw(회전) 각도(°) 추정.

    카메라 frame 기준: 정면(yaw=0)이면 좌·우 어깨 z가 같음. 사용자가
    오른쪽으로 회전하면 왼 어깨 z↓·우 어깨 z↑ → atan2(dz, dx)로 산출.
    좌·우 어깨 둘 다 depth 유효해야 함, 아니면 None.
    """
    ls, rs = pose.left_shoulder, pose.right_shoulder
    if not (ls and rs):
        return None
    ls_depth = cam.sample_depth(frame, int(ls.x), int(ls.y), window=5)
    rs_depth = cam.sample_depth(frame, int(rs.x), int(rs.y), window=5)
    if not (depth_in_range(ls_depth) and depth_in_range(rs_depth)):
        return None
    ls_3d = np.asarray(cam.deproject(int(ls.x), int(ls.y), ls_depth), dtype=float)
    rs_3d = np.asarray(cam.deproject(int(rs.x), int(rs.y), rs_depth), dtype=float)
    vec = rs_3d - ls_3d  # 좌→우 어깨 벡터
    dx = float(vec[0])
    dz = float(vec[2])
    if abs(dx) + abs(dz) < 1.0:  # mm 단위, 거의 0이면 의미 없음
        return None
    return float(np.degrees(np.arctan2(dz, dx)))


def compute_forward_offset(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> dict:
    """어깨 중점 Z - 코 Z = forward_offset(m) 계산.

    Returns
    -------
    dict with keys:
        shoulder_z, head_z, forward_offset, depth_valid, hole_shoulder, hole_head
    """
    ls, rs, nose = pose.left_shoulder, pose.right_shoulder, pose.nose

    result = {
        "shoulder_z": None,
        "head_z": None,
        "forward_offset": None,
        "depth_valid": False,
        "hole_shoulder": False,
        "hole_head": False,
    }

    # 어깨 중점 depth 샘플링
    if ls and rs:
        mid_u = int((ls.x + rs.x) / 2)
        mid_v = int((ls.y + rs.y) / 2)
        s_depth = cam.sample_depth(frame, mid_u, mid_v, window=7)
        if s_depth is None:
            result["hole_shoulder"] = True
        else:
            result["shoulder_z"] = s_depth

    # 코 depth 샘플링
    if nose:
        h_depth = cam.sample_depth(frame, int(nose.x), int(nose.y), window=5)
        if h_depth is None:
            result["hole_head"] = True
        else:
            result["head_z"] = h_depth

    # forward_offset 계산
    if result["shoulder_z"] is not None and result["head_z"] is not None:
        offset = result["shoulder_z"] - result["head_z"]
        result["forward_offset"] = offset
        # 두 값 모두 D405 트래킹 범위(0.2~1.2m)인지 체크
        result["depth_valid"] = (
            depth_in_range(result["shoulder_z"])
            and depth_in_range(result["head_z"])
        )

    return result


def compute_cva_3d(
    cam: D405Camera,
    frame,
    pose: PoseLandmarks,
) -> dict:
    """3D Craniovertebral Angle (CVA) 계산.

    좌/우 귀-어깨 쌍을 각각 3D 좌표로 역투영한 뒤, 각 쌍이
    수평선과 이루는 각도를 구해 평균을 낸다.

    수식
    ----
        v          = ear_3d - shoulder_3d         (mm, 카메라 프레임)
        vertical   = |v.y|                        (카메라 +Y = 아래)
        horizontal = sqrt(v.x^2 + v.z^2)          (좌우 + 앞뒤)
        CVA(deg)   = degrees(atan2(vertical, horizontal))

    Returns
    -------
    dict with keys:
        cva_left_deg, cva_right_deg, cva_mean_deg,
        status ("normal"|"warning"|"turtle_neck"|"invalid"),
        valid (bool)
    """
    result = {
        "cva_left_deg": None,
        "cva_right_deg": None,
        "cva_mean_deg": None,
        "status": "invalid",
        "valid": False,
    }

    def _get_3d(kp, window: int = 5):
        """Keypoint (u,v) → 3D (x,y,z) mm. 실패 시 None.

        유효 depth 범위는 D405 트래킹 범위(DEPTH_MIN_M ~ DEPTH_MAX_M).
        """
        if kp is None:
            return None
        u, v = int(kp.x), int(kp.y)
        depth_m = cam.sample_depth(frame, u, v, window=window)
        if not depth_in_range(depth_m):
            return None
        return np.asarray(cam.deproject(u, v, depth_m), dtype=float)

    def _cva_pair(ear_3d, shoulder_3d):
        if ear_3d is None or shoulder_3d is None:
            return None
        v = ear_3d - shoulder_3d  # 어깨 → 귀
        vertical = float(abs(v[1]))
        horizontal = float(np.sqrt(v[0] ** 2 + v[2] ** 2))
        if vertical + horizontal < 1.0:  # mm 단위, 거의 0이면 의미 없음
            return None
        return float(np.degrees(np.arctan2(vertical, horizontal)))

    left_ear_3d       = _get_3d(pose.left_ear)
    right_ear_3d      = _get_3d(pose.right_ear)
    left_shoulder_3d  = _get_3d(pose.left_shoulder)
    right_shoulder_3d = _get_3d(pose.right_shoulder)

    cva_l = _cva_pair(left_ear_3d, left_shoulder_3d)
    cva_r = _cva_pair(right_ear_3d, right_shoulder_3d)
    result["cva_left_deg"]  = cva_l
    result["cva_right_deg"] = cva_r

    values = [v for v in (cva_l, cva_r) if v is not None]
    if values:
        mean = sum(values) / len(values)
        result["cva_mean_deg"] = mean
        result["valid"] = True
        if mean >= CVA_WARN_DEG:
            result["status"] = "normal"
        elif mean >= CVA_THRESHOLD_DEG:
            result["status"] = "warning"
        else:
            result["status"] = "turtle_neck"

    return result


def compute_cva_mp(mp_pose: MPPoseLandmarks | None) -> dict:
    """MediaPipe Pose world landmarks(미터 단위, hip 원점) 기반 CVA.

    depth 카메라 없이 단일 RGB 입력만으로 계산됨.
    귀-어깨 3D 벡터가 수평선과 이루는 각도 (도).

    Returns
    -------
    dict: cva_left_deg, cva_right_deg, cva_mean_deg, status, valid
    """
    result = {
        "cva_left_deg": None,
        "cva_right_deg": None,
        "cva_mean_deg": None,
        "status": "invalid",
        "valid": False,
    }
    if mp_pose is None:
        return result

    def _cva_pair(ear, shoulder):
        if ear is None or shoulder is None:
            return None
        v_x = ear.x - shoulder.x
        v_y = ear.y - shoulder.y
        v_z = ear.z - shoulder.z
        vertical = float(abs(v_y))
        horizontal = float(np.sqrt(v_x ** 2 + v_z ** 2))
        if vertical + horizontal < 1e-4:  # 미터 단위, 거의 0이면 의미 없음
            return None
        return float(np.degrees(np.arctan2(vertical, horizontal)))

    cva_l = _cva_pair(mp_pose.left_ear, mp_pose.left_shoulder)
    cva_r = _cva_pair(mp_pose.right_ear, mp_pose.right_shoulder)
    result["cva_left_deg"] = cva_l
    result["cva_right_deg"] = cva_r

    values = [v for v in (cva_l, cva_r) if v is not None]
    if values:
        mean = sum(values) / len(values)
        result["cva_mean_deg"] = mean
        result["valid"] = True
        if mean >= CVA_WARN_DEG:
            result["status"] = "normal"
        elif mean >= CVA_THRESHOLD_DEG:
            result["status"] = "warning"
        else:
            result["status"] = "turtle_neck"

    return result
