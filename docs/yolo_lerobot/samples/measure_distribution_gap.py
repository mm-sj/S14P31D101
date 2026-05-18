#!/usr/bin/env python3
"""Phase 2e: offline vs on-the-fly 분포 차이 측정.

Codex 5.5 xhigh 권고 metric 3종:
  (1) PSNR/SSIM        — pixel-level (av1 2회 + ffmpeg resize vs av1 1회 + cv2 resize)
  (2) ImageNet normalize 후 channel mean/std abs diff
  (3) frozen ResNet18 (ImageNet pretrained) feature L2 / cosine distance

대상:
  A) offline   — buds_la1_file000__roi_4x3.mp4 디코딩 BGR (av1 1번 + ffmpeg crop+scale + av1 2번 → 디코딩)
  B) onthefly  — buds_left_la1 원본 file-000.mp4 디코딩 → cv2 crop+resize (av1 1번 + cv2 resize)
  C) raw_orig  — 원본 file-000.mp4 디코딩 (av1 1번, crop·resize 없음) — 참고 baseline

샘플: episode 0의 30 frame 균등.
"""
from __future__ import annotations
import json
from pathlib import Path

import av
import cv2
import numpy as np
import torch
import torchvision

SAMPLES = Path(__file__).resolve().parent
ROI = (80, 80, 480, 360)            # x, y, w, h (4:3)
TARGET_HW = (480, 640)              # output h, w

ORIG_MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
OFFLINE_MP4 = SAMPLES / "buds_la1_file000__roi_4x3.mp4"

IMG_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
IMG_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def decode_frames(mp4: Path, n: int) -> list[np.ndarray]:
    """mp4를 디코딩해 n 프레임 균등 추출 (BGR)."""
    with av.open(str(mp4)) as c:
        s = c.streams.video[0]
        total = s.frames
        targets = set(np.linspace(0, total - 1, n).astype(int).tolist())
        out = []
        for i, fr in enumerate(c.decode(s)):
            if i in targets:
                out.append(fr.to_ndarray(format="bgr24"))
            if len(out) == n:
                break
    return out


def onthefly_process(bgr: np.ndarray) -> np.ndarray:
    """raw decoded BGR → cv2 crop + resize (학습/추론 동일 구현 가정)."""
    rx, ry, rw, rh = ROI
    cropped = bgr[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (TARGET_HW[1], TARGET_HW[0]),
                      interpolation=cv2.INTER_LINEAR)


def to_tensor(bgr_batch: list[np.ndarray]) -> torch.Tensor:
    """BGR ndarray list (H,W,3) → torch (N,3,H,W) RGB 0-1."""
    rgb = [cv2.cvtColor(x, cv2.COLOR_BGR2RGB) for x in bgr_batch]
    arr = np.stack(rgb).astype(np.float32) / 255.0
    return torch.from_numpy(arr).permute(0, 3, 1, 2)  # NCHW


def imagenet_normalize(x: torch.Tensor) -> torch.Tensor:
    return (x - IMG_MEAN.to(x.device)) / IMG_STD.to(x.device)


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    """0-255 BGR ndarray 사이 PSNR (dB)."""
    mse = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean()
    return float("inf") if mse == 0 else 10.0 * np.log10(255.0 ** 2 / mse)


def gaussian_window(ks: int = 11, sigma: float = 1.5) -> np.ndarray:
    coords = np.arange(ks) - ks // 2
    g = np.exp(-coords ** 2 / (2 * sigma ** 2))
    g /= g.sum()
    return np.outer(g, g)


def ssim_simple(a: np.ndarray, b: np.ndarray) -> float:
    """Wang 2004 SSIM, grayscale (BGR → luminance)."""
    a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float64)
    b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float64)
    win = gaussian_window().astype(np.float64)
    C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2

    mu_a = cv2.filter2D(a, -1, win)
    mu_b = cv2.filter2D(b, -1, win)
    mu_a2, mu_b2, mu_ab = mu_a ** 2, mu_b ** 2, mu_a * mu_b
    sa2 = cv2.filter2D(a * a, -1, win) - mu_a2
    sb2 = cv2.filter2D(b * b, -1, win) - mu_b2
    sab = cv2.filter2D(a * b, -1, win) - mu_ab
    num = (2 * mu_ab + C1) * (2 * sab + C2)
    den = (mu_a2 + mu_b2 + C1) * (sa2 + sb2 + C2)
    return float(np.mean(num / den))


def resnet18_feat(x_norm: torch.Tensor) -> torch.Tensor:
    """ImageNet-normalized (N,3,H,W) → ResNet18 layer4 feature → GAP → (N, D)."""
    m = torchvision.models.resnet18(weights="IMAGENET1K_V1").eval().to(x_norm.device)
    # ACT는 layer4 feature map을 사용 (modeling_act.py:332 IntermediateLayerGetter).
    # 여기선 비교용으로 layer4 → GAP 1D vector 사용.
    body = torch.nn.Sequential(
        m.conv1, m.bn1, m.relu, m.maxpool,
        m.layer1, m.layer2, m.layer3, m.layer4,
    )
    with torch.no_grad():
        feat = body(x_norm)               # (N, 512, h', w')
        feat = feat.mean(dim=(2, 3))      # GAP → (N, 512)
    return feat


def main():
    n = 30
    print(f"Sampling {n} frames from each source...")
    orig_frames = decode_frames(ORIG_MP4, n)      # av1 1번
    offline_frames = decode_frames(OFFLINE_MP4, n) # av1 2번 + ffmpeg crop+scale
    print(f"  raw_orig   : {len(orig_frames)} frames, shape={orig_frames[0].shape}")
    print(f"  offline    : {len(offline_frames)} frames, shape={offline_frames[0].shape}")

    # on-the-fly: 원본 BGR → cv2 crop+resize
    onthefly_frames = [onthefly_process(f) for f in orig_frames]
    print(f"  on-the-fly : {len(onthefly_frames)} frames, shape={onthefly_frames[0].shape}")

    # === (1) PSNR / SSIM: offline vs on-the-fly ===
    print("\n=== (1) Pixel-level: offline vs on-the-fly ===")
    psnr_vals = [psnr(a, b) for a, b in zip(offline_frames, onthefly_frames)]
    ssim_vals = [ssim_simple(a, b) for a, b in zip(offline_frames, onthefly_frames)]
    print(f"  PSNR  mean={np.mean(psnr_vals):.2f} dB   min={min(psnr_vals):.2f}  max={max(psnr_vals):.2f}")
    print(f"  SSIM  mean={np.mean(ssim_vals):.4f}   min={min(ssim_vals):.4f}  max={max(ssim_vals):.4f}")

    # === (2) ImageNet normalize 후 channel stats ===
    print("\n=== (2) ImageNet normalized tensor channel stats ===")
    off_t = imagenet_normalize(to_tensor(offline_frames)).to(DEVICE)
    on_t  = imagenet_normalize(to_tensor(onthefly_frames)).to(DEVICE)
    diff = (off_t - on_t).abs()
    print(f"  abs diff  per-channel mean: {diff.mean(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")
    print(f"  abs diff  per-channel  max: {diff.amax(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")
    print(f"  offline   channel mean    : {off_t.mean(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")
    print(f"  onthefly  channel mean    : {on_t.mean(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")
    print(f"  offline   channel std     : {off_t.std(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")
    print(f"  onthefly  channel std     : {on_t.std(dim=(0,2,3)).cpu().numpy().round(4).tolist()}")

    # === (3) frozen ResNet18 (ImageNet pretrained) feature distance ===
    print("\n=== (3) Frozen ResNet18 layer4 GAP feature distance ===")
    off_feat = resnet18_feat(off_t)        # (N, 512)
    on_feat  = resnet18_feat(on_t)
    l2 = (off_feat - on_feat).norm(dim=1)
    cos = torch.nn.functional.cosine_similarity(off_feat, on_feat, dim=1)
    # 참고: 같은 dataset 다른 frame 사이의 L2 (within-dataset variation) — baseline.
    perm = torch.randperm(off_feat.shape[0])
    within_l2 = (off_feat - off_feat[perm]).norm(dim=1)
    print(f"  L2(offline, onthefly)         mean={l2.mean().item():.3f}  std={l2.std().item():.3f}")
    print(f"  cosine_sim(offline, onthefly) mean={cos.mean().item():.4f}  min={cos.min().item():.4f}")
    print(f"  [baseline] L2 within offline (shuffled) mean={within_l2.mean().item():.3f}  std={within_l2.std().item():.3f}")
    print(f"  → ratio L2(off,on) / L2(within) = {(l2.mean()/within_l2.mean()).item():.3f}")
    print(f"    (1.0이면 차이가 frame-간 자연 변동과 동급, <0.3 정도면 무시 가능, >1.0이면 분포 다름)")

    # save
    summary = {
        "samples": n,
        "roi": ROI,
        "target_hw": list(TARGET_HW),
        "pixel": {
            "psnr_mean_db": round(float(np.mean(psnr_vals)), 2),
            "psnr_min_db": round(float(min(psnr_vals)), 2),
            "ssim_mean": round(float(np.mean(ssim_vals)), 4),
            "ssim_min": round(float(min(ssim_vals)), 4),
        },
        "normalized_tensor": {
            "abs_diff_channel_mean_rgb": diff.mean(dim=(0,2,3)).cpu().numpy().round(4).tolist(),
            "abs_diff_channel_max_rgb": diff.amax(dim=(0,2,3)).cpu().numpy().round(4).tolist(),
        },
        "resnet18_feat": {
            "l2_offline_vs_onthefly_mean": round(l2.mean().item(), 3),
            "cosine_sim_mean": round(cos.mean().item(), 4),
            "within_offline_l2_mean": round(within_l2.mean().item(), 3),
            "ratio_cross_over_within": round((l2.mean()/within_l2.mean()).item(), 3),
        },
    }
    (SAMPLES / "distribution_gap_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n[saved] {SAMPLES / 'distribution_gap_summary.json'}")


if __name__ == "__main__":
    main()
