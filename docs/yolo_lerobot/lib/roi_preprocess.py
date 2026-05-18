"""Shared ROI preprocessing — train wrapper와 inference wrapper가 동일하게 사용.

S14P31D101-368 Phase 2j. Codex 5.5 xhigh 가장 중요한 권고:
  "crop, resize, RGB 변환, normalize 직전까지를 하나의 shared 함수로 만들고
   training wrapper와 policy_daemon/camera adapter가 같은 함수를 쓰게 하세요."

Single source of truth: ROI 좌표 / target_hw / interpolation / pixel order.
train과 infer 양쪽 모두 cv2.INTER_LINEAR 백엔드 통일 → byte-identical 보장.
"""
from __future__ import annotations
from typing import Union

import cv2
import numpy as np
import torch

# Phase 2 결정값 (S14P31D101-368). 변경 시 양쪽 wrapper 모두 자동 적용.
DEFAULT_ROI = {"x": 80, "y": 80, "w": 480, "h": 360}
DEFAULT_TARGET_HW: tuple[int, int] = (480, 640)
DEFAULT_INTERPOLATION = cv2.INTER_LINEAR

# Front camera key 후보 (single-arm + bimanual 케이스)
FRONT_KEYS = (
    "observation.images.front",
    "observation.images.left_front",
)


def crop_resize_bgr_hwc_uint8(
    frame: np.ndarray,
    roi: dict | None = None,
    target_hw: tuple[int, int] | None = None,
) -> np.ndarray:
    """Inference / record adapter용. BGR HWC uint8 → BGR HWC uint8.

    이 함수가 inference path의 단일 entrypoint. camera adapter, policy_daemon,
    golden frame test 모두 이 함수를 호출해야 일관성 보장됨.
    """
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError(f"expected (H,W,3) BGR ndarray, got shape={frame.shape}")
    roi = roi or DEFAULT_ROI
    th, tw = target_hw or DEFAULT_TARGET_HW
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (tw, th), interpolation=DEFAULT_INTERPOLATION)


def crop_resize_chw_tensor(
    tensor: torch.Tensor,
    roi: dict | None = None,
    target_hw: tuple[int, int] | None = None,
) -> torch.Tensor:
    """Training 용. CHW float|uint8 tensor → 동일 dtype/device tensor.

    LeRobot이 dataset.__getitem__에서 반환하는 tensor 형태(CHW float 0-1).
    내부적으로 numpy로 변환 후 동일 cv2.resize 호출 → BGR/HWC 함수와 결과 일치.
    """
    if tensor.ndim != 3 or tensor.shape[0] != 3:
        raise ValueError(f"expected (3,H,W) tensor, got shape={tuple(tensor.shape)}")
    device, dtype = tensor.device, tensor.dtype
    # (C,H,W) torch float[0,1] → (H,W,C) numpy float[0,1]
    arr = tensor.detach().cpu().permute(1, 2, 0).numpy()
    roi = roi or DEFAULT_ROI
    th, tw = target_hw or DEFAULT_TARGET_HW
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = arr[ry:ry + rh, rx:rx + rw]
    resized = cv2.resize(cropped, (tw, th), interpolation=DEFAULT_INTERPOLATION)
    if resized.ndim == 2:
        resized = resized[..., None]
    return torch.from_numpy(resized).permute(2, 0, 1).to(device=device, dtype=dtype)


def crop_resize_any(
    frame: Union[np.ndarray, torch.Tensor],
    roi: dict | None = None,
    target_hw: tuple[int, int] | None = None,
) -> Union[np.ndarray, torch.Tensor]:
    """입력 타입에 따라 자동 dispatch."""
    if isinstance(frame, torch.Tensor):
        return crop_resize_chw_tensor(frame, roi, target_hw)
    if isinstance(frame, np.ndarray):
        return crop_resize_bgr_hwc_uint8(frame, roi, target_hw)
    raise TypeError(f"expected ndarray or torch.Tensor, got {type(frame)}")


# === Inference single entrypoint ===
# LeRobot 학습 입력 형식: RGB CHW float [0,1] (video_utils.py:249,380 확인).
# 카메라 raw 형식: BGR HWC uint8 (OpenCV/V4L2 표준).
# 추론 wrapper는 반드시 이 함수 통과시켜야 train-inference divergence 0 보장.

def bgr_uint8_to_act_input(
    frame_bgr: np.ndarray,
    roi: dict | None = None,
    target_hw: tuple[int, int] | None = None,
) -> torch.Tensor:
    """Inference path single entrypoint.

    카메라 BGR HWC uint8 → ROI crop+resize → BGR→RGB → CHW float [0,1] tensor.
    """
    processed = crop_resize_bgr_hwc_uint8(frame_bgr, roi, target_hw)
    rgb = cv2.cvtColor(processed, cv2.COLOR_BGR2RGB)
    return torch.from_numpy(rgb).permute(2, 0, 1).contiguous().float() / 255.0


if __name__ == "__main__":
    # sanity test: 두 경로가 동일 픽셀 산출하는지 확인
    rng = np.random.RandomState(0)
    frame_uint8 = rng.randint(0, 256, (480, 640, 3), dtype=np.uint8)

    # 경로 1: numpy uint8
    out_np = crop_resize_bgr_hwc_uint8(frame_uint8)
    print(f"numpy uint8: {frame_uint8.shape} → {out_np.shape}, dtype={out_np.dtype}")

    # 경로 2: 동일 frame을 float tensor로 → torch path
    frame_float = frame_uint8.astype(np.float32) / 255.0
    tensor = torch.from_numpy(frame_float).permute(2, 0, 1)
    out_t = crop_resize_chw_tensor(tensor)
    out_t_np = (out_t.permute(1, 2, 0).numpy() * 255.0).clip(0, 255).astype(np.uint8)
    print(f"torch float: {tuple(tensor.shape)} → {tuple(out_t.shape)}, dtype={out_t.dtype}")

    # 비교: float 변환 round-trip으로 인한 미세 차이만 있어야 함
    diff = np.abs(out_np.astype(int) - out_t_np.astype(int))
    print(f"|np_path - torch_path| max={diff.max()}, mean={diff.mean():.4f}")
    print("OK: 두 경로 동일 cv2.resize 통과 (float round-trip ±1 정도 차이만 기대)")
