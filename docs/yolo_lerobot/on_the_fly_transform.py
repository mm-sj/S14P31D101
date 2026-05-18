"""On-the-fly training transform for LeRobot ACT (front camera).

S14P31D101-368 Phase 2h/2k. Codex 5.5 xhigh 3차 자문 반영:
  - 공통 preprocessing 함수(`lib.roi_preprocess`) 호출 → train/infer 일관성
  - train-only JPEG augmentation 옵션 (분포 robustness 보완)
  - inference에는 augmentation 적용 X (default off)

사용 예 (학습):
    from on_the_fly_transform import wrap_lerobot_dataset_front_only
    dataset = LeRobotDataset(repo_id, ...)
    dataset = wrap_lerobot_dataset_front_only(dataset, jpeg_aug=True)

사용 예 (추론):
    from lib.roi_preprocess import crop_resize_bgr_hwc_uint8
    # camera frame (BGR HWC uint8) → 추론 입력
    processed = crop_resize_bgr_hwc_uint8(frame)
"""
from __future__ import annotations
import random
import sys
from pathlib import Path
from typing import Iterable

import torch
import torchvision.transforms.v2 as v2
import torchvision.transforms.v2.functional as v2F

# 공통 preprocessing 모듈 (단일 source of truth)
sys.path.insert(0, str(Path(__file__).parent))
from lib.roi_preprocess import (   # noqa: E402
    DEFAULT_ROI,
    DEFAULT_TARGET_HW,
    FRONT_KEYS,
    crop_resize_chw_tensor,
)

DEFAULT_JPEG_QUALITY = (75, 95)
DEFAULT_JPEG_P = 0.3


class TrainROITransform:
    """학습 전용 transform: ROI crop+resize + (선택) JPEG aug.

    inference path는 이 클래스 호출 X. lib.roi_preprocess 함수 직접 호출.
    """

    def __init__(
        self,
        roi: dict | None = None,
        target_hw: tuple[int, int] | None = None,
        jpeg_aug: bool = False,
        jpeg_quality: tuple[int, int] = DEFAULT_JPEG_QUALITY,
        jpeg_p: float = DEFAULT_JPEG_P,
    ):
        self.roi = roi or DEFAULT_ROI
        self.target_hw = target_hw or DEFAULT_TARGET_HW
        self.jpeg_aug = jpeg_aug
        self.jpeg_quality = jpeg_quality
        self.jpeg_p = jpeg_p

    def __call__(self, x: torch.Tensor) -> torch.Tensor:
        # 1) ROI crop+resize (공통 함수 호출 — train/infer 동일)
        x = crop_resize_chw_tensor(x, self.roi, self.target_hw)

        # 2) Train-only JPEG aug. v2.JPEG 은 uint8 [3,H,W] 요구 → 변환.
        if self.jpeg_aug and random.random() < self.jpeg_p:
            x = self._apply_jpeg(x)
        return x

    def _apply_jpeg(self, x: torch.Tensor) -> torch.Tensor:
        is_float = x.dtype.is_floating_point
        if is_float:
            xu = (x.clamp(0.0, 1.0) * 255.0).to(torch.uint8)
        else:
            xu = x.to(torch.uint8)
        q = random.randint(self.jpeg_quality[0], self.jpeg_quality[1])
        # v2F.jpeg expects [..., 3, H, W] uint8 on CPU
        xu = v2F.jpeg(xu.cpu(), quality=q)
        if is_float:
            return (xu.to(x.device).to(torch.float32) / 255.0).to(x.dtype)
        return xu.to(x.device).to(x.dtype)


def wrap_lerobot_dataset_front_only(
    dataset,
    roi: dict | None = None,
    target_hw: tuple[int, int] | None = None,
    front_keys: Iterable[str] = FRONT_KEYS,
    jpeg_aug: bool = False,
    jpeg_quality: tuple[int, int] = DEFAULT_JPEG_QUALITY,
    jpeg_p: float = DEFAULT_JPEG_P,
):
    """LeRobotDataset 인스턴스를 wrap. front 카메라에만 transform 적용. wrist는 원본 유지."""
    transform = TrainROITransform(
        roi=roi, target_hw=target_hw,
        jpeg_aug=jpeg_aug, jpeg_quality=jpeg_quality, jpeg_p=jpeg_p,
    )
    front_set = frozenset(front_keys)
    base_cls = dataset.__class__

    class _FrontROIDataset(base_cls):
        def __getitem__(self, idx):
            item = super().__getitem__(idx)
            for k in front_set & set(item.keys()):
                item[k] = transform(item[k])
            return item

    dataset.__class__ = _FrontROIDataset
    dataset._roi_transform = transform
    return dataset


if __name__ == "__main__":
    print("=== Sanity test ===")
    tf = TrainROITransform(jpeg_aug=False)
    x = torch.rand(3, 480, 640)
    y = tf(x)
    assert y.shape == (3, 480, 640), y.shape
    print(f"OK no-aug: in={tuple(x.shape)} → out={tuple(y.shape)}, dtype={y.dtype}")

    tf_aug = TrainROITransform(jpeg_aug=True, jpeg_p=1.0)  # 항상 적용
    y2 = tf_aug(x)
    assert y2.shape == (3, 480, 640), y2.shape
    # JPEG 적용했으니 no-aug 결과와 달라야 함
    diff = (y - y2).abs().mean().item()
    print(f"OK jpeg-aug: diff vs no-aug = {diff:.5f} (>0 expected, JPEG 손실)")

    # ROI 안 픽셀만 살았는지
    x = torch.zeros(3, 480, 640)
    x[:, 100:200, 200:300] = 1.0
    x[:, 0:50, 0:50] = 1.0
    y = TrainROITransform(jpeg_aug=False)(x)
    bright = (y[0] > 0.5).sum().item()
    print(f"OK ROI mask: {bright} bright pixels (외부 0,0,0 영역은 사라져야)")
