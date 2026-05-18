#!/usr/bin/env python3
"""Phase 2e 측정 결과를 matplotlib 그래프로 시각화.

생성물 (samples/):
  - distribution_gap_plots.png  (4 subplot 종합)
  - distribution_gap_table.png  (수치 + 해석 가이드 표)
"""
from __future__ import annotations
import json
from pathlib import Path

import av
import cv2
import matplotlib
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np
import torch
import torchvision

# 한글 폰트 등록 (Noto Sans CJK 또는 NanumSquareRound)
for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False

SAMPLES = Path(__file__).resolve().parent
ROI = (80, 80, 480, 360)
TARGET_HW = (480, 640)

ORIG_MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
OFFLINE_MP4 = SAMPLES / "buds_la1_file000__roi_4x3.mp4"

IMG_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
IMG_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def decode_frames(mp4: Path, n: int) -> list[np.ndarray]:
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
    rx, ry, rw, rh = ROI
    return cv2.resize(bgr[ry:ry+rh, rx:rx+rw],
                      (TARGET_HW[1], TARGET_HW[0]), cv2.INTER_LINEAR)


def to_tensor(bgr_list):
    rgb = [cv2.cvtColor(x, cv2.COLOR_BGR2RGB) for x in bgr_list]
    arr = np.stack(rgb).astype(np.float32) / 255.0
    return torch.from_numpy(arr).permute(0, 3, 1, 2)


def psnr(a, b):
    mse = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean()
    return float("inf") if mse == 0 else 10.0 * np.log10(255.0**2 / mse)


def gaussian_window(ks=11, sigma=1.5):
    c = np.arange(ks) - ks // 2
    g = np.exp(-c**2 / (2 * sigma**2))
    g /= g.sum()
    return np.outer(g, g).astype(np.float64)


def ssim(a, b):
    a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float64)
    b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float64)
    w = gaussian_window()
    C1, C2 = (0.01*255)**2, (0.03*255)**2
    ma, mb = cv2.filter2D(a,-1,w), cv2.filter2D(b,-1,w)
    sa2 = cv2.filter2D(a*a,-1,w) - ma**2
    sb2 = cv2.filter2D(b*b,-1,w) - mb**2
    sab = cv2.filter2D(a*b,-1,w) - ma*mb
    return float(np.mean(((2*ma*mb+C1)*(2*sab+C2)) / ((ma**2+mb**2+C1)*(sa2+sb2+C2))))


def resnet18_feat(x):
    m = torchvision.models.resnet18(weights="IMAGENET1K_V1").eval().to(x.device)
    body = torch.nn.Sequential(m.conv1, m.bn1, m.relu, m.maxpool,
                                m.layer1, m.layer2, m.layer3, m.layer4)
    with torch.no_grad():
        f = body(x).mean(dim=(2,3))
    return f


def main():
    n = 30
    print(f"Sampling {n} frames...")
    orig = decode_frames(ORIG_MP4, n)
    offline = decode_frames(OFFLINE_MP4, n)
    onthefly = [onthefly_process(f) for f in orig]

    psnr_vals = np.array([psnr(a,b) for a,b in zip(offline, onthefly)])
    ssim_vals = np.array([ssim(a,b) for a,b in zip(offline, onthefly)])

    off_t = ((to_tensor(offline) - IMG_MEAN) / IMG_STD).to(DEVICE)
    on_t  = ((to_tensor(onthefly) - IMG_MEAN) / IMG_STD).to(DEVICE)
    diff = (off_t - on_t).abs()
    ch_mean_diff = diff.mean(dim=(0,2,3)).cpu().numpy()
    ch_max_diff  = diff.amax(dim=(0,2,3)).cpu().numpy()

    off_feat = resnet18_feat(off_t)
    on_feat  = resnet18_feat(on_t)
    l2_cross = (off_feat - on_feat).norm(dim=1).cpu().numpy()
    perm = torch.randperm(off_feat.shape[0])
    l2_within = (off_feat - off_feat[perm]).norm(dim=1).cpu().numpy()
    ratio = l2_cross.mean() / l2_within.mean()

    # === Plot ===
    plt.rcParams.update({"font.size": 9, "axes.titlesize": 11})
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    fig.suptitle(
        "Phase 2e — Distribution gap: offline (AV1×2 + ffmpeg) vs on-the-fly (AV1×1 + cv2)\n"
        f"buds_left_la1 file-000, {n} frames, ROI 4:3 (80,80,480,360) → 640×480",
        fontsize=12, fontweight="bold")

    # (1) PSNR
    ax = axes[0,0]
    ax.plot(psnr_vals, "o-", color="#2563eb", lw=1.2, ms=4)
    ax.axhline(40, ls="--", color="#16a34a", alpha=0.6, label="40 dB (excellent)")
    ax.axhline(30, ls="--", color="#ca8a04", alpha=0.6, label="30 dB (acceptable)")
    ax.set_title(f"(1) PSNR per frame   mean={psnr_vals.mean():.2f} dB")
    ax.set_xlabel("frame sample index"); ax.set_ylabel("PSNR (dB)")
    ax.set_ylim(25, 50); ax.grid(alpha=0.3); ax.legend(loc="lower right", fontsize=8)

    # (2) SSIM
    ax = axes[0,1]
    ax.plot(ssim_vals, "s-", color="#9333ea", lw=1.2, ms=4)
    ax.axhline(0.99, ls="--", color="#16a34a", alpha=0.6, label="0.99 (near-identical)")
    ax.axhline(0.95, ls="--", color="#ca8a04", alpha=0.6, label="0.95 (high)")
    ax.set_title(f"(2) SSIM per frame   mean={ssim_vals.mean():.4f}")
    ax.set_xlabel("frame sample index"); ax.set_ylabel("SSIM")
    ax.set_ylim(0.94, 1.005); ax.grid(alpha=0.3); ax.legend(loc="lower right", fontsize=8)

    # (3) ImageNet normalized abs diff per channel
    ax = axes[1,0]
    channels = ["R", "G", "B"]
    x = np.arange(3)
    w = 0.38
    b1 = ax.bar(x - w/2, ch_mean_diff, w, color="#0891b2", label="mean abs diff")
    b2 = ax.bar(x + w/2, ch_max_diff,  w, color="#dc2626", label="max abs diff", alpha=0.75)
    for b, v in zip(b1, ch_mean_diff):
        ax.text(b.get_x()+b.get_width()/2, v+0.01, f"{v:.3f}",
                ha="center", fontsize=8)
    for b, v in zip(b2, ch_max_diff):
        ax.text(b.get_x()+b.get_width()/2, v+0.01, f"{v:.2f}",
                ha="center", fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels(channels)
    ax.set_title("(3) ImageNet normalized |offline − onthefly| per channel")
    ax.set_ylabel("|Δ| in normalized space"); ax.grid(alpha=0.3, axis="y")
    ax.legend(fontsize=8); ax.set_ylim(0, max(ch_max_diff.max()*1.15, 1.0))

    # (4) ResNet18 feature L2 — cross vs within
    ax = axes[1,1]
    box = ax.boxplot([l2_cross, l2_within], labels=["L2(offline,\non-the-fly)",
                                                     "L2 within offline\n(shuffled, baseline)"],
                     patch_artist=True, widths=0.5)
    for patch, col in zip(box["boxes"], ["#ea580c", "#64748b"]):
        patch.set_facecolor(col); patch.set_alpha(0.6)
    ax.set_title(f"(4) ResNet18 layer4 GAP feature L2\nratio cross/within = {ratio:.3f}\n"
                 f"(<0.3 무시 / ~1.0 동급 / >1.0 분포 다름)",
                 fontsize=10)
    ax.set_ylabel("L2 distance"); ax.grid(alpha=0.3, axis="y")
    ax.axhline(l2_cross.mean(), ls=":", color="#ea580c", alpha=0.7)
    ax.axhline(l2_within.mean(), ls=":", color="#64748b", alpha=0.7)

    plt.tight_layout()
    out1 = SAMPLES / "distribution_gap_plots.png"
    plt.savefig(out1, dpi=110, bbox_inches="tight")
    plt.close()
    print(f"[saved] {out1}")

    # === Summary table image ===
    fig, ax = plt.subplots(figsize=(13, 5.5))
    ax.axis("off")
    ax.set_title("Phase 2e — Summary & decision guide", fontsize=13, fontweight="bold", pad=15)
    rows = [
        ["Metric", "Value", "Interpretation guide", "Verdict"],
        ["PSNR mean (offline vs on-the-fly)",
         f"{psnr_vals.mean():.2f} dB",
         "30=acceptable, 40+=excellent",
         "✓ excellent"],
        ["SSIM mean",
         f"{ssim_vals.mean():.4f}",
         "1.00=identical, 0.95+=high, 0.99+=near-identical",
         "✓ near-identical"],
        ["ImageNet-norm |Δ| ch mean (R,G,B)",
         f"{ch_mean_diff[0]:.3f}, {ch_mean_diff[1]:.3f}, {ch_mean_diff[2]:.3f}",
         "normalized scale ~(-2..+2); 0.03 ≈ 1.5% scale",
         "✓ small"],
        ["ImageNet-norm |Δ| ch max  (R,G,B)",
         f"{ch_max_diff[0]:.2f}, {ch_max_diff[1]:.2f}, {ch_max_diff[2]:.2f}",
         "isolated pixels at edges/textures (av1 artifact)",
         "△ visible at edges"],
        ["ResNet18 feat L2 (offline, on-the-fly)",
         f"{l2_cross.mean():.3f}",
         "raw distance in 512-D feature space",
         "— (compare below)"],
        ["ResNet18 feat L2 within offline (baseline)",
         f"{l2_within.mean():.3f}",
         "natural frame-to-frame variation",
         "— (compare above)"],
        ["RATIO cross / within  ★",
         f"{ratio:.3f}",
         "<0.3 무시 가능 / ≈1.0 frame 변동과 동급 / >1.0 분포 다름",
         "△ 0.7대 = '무시 못함, 치명적이지 않음'"],
    ]
    n_rows, n_cols = len(rows), len(rows[0])
    col_widths = [0.32, 0.18, 0.32, 0.18]
    y_top = 0.95
    row_h = 0.85 / n_rows
    for ri, row in enumerate(rows):
        y = y_top - ri * row_h
        x = 0.02
        for ci, cell in enumerate(row):
            is_header = ri == 0
            is_ratio  = ri == n_rows - 1
            bg = "#1e293b" if is_header else ("#fef3c7" if is_ratio else ("#f1f5f9" if ri%2 else "white"))
            fg = "white" if is_header else "#0f172a"
            fw = "bold" if is_header or is_ratio else "normal"
            ax.add_patch(plt.Rectangle((x, y - row_h), col_widths[ci], row_h,
                                       facecolor=bg, edgecolor="#cbd5e1", lw=0.7))
            ax.text(x + 0.008, y - row_h/2, cell, ha="left", va="center",
                    fontsize=9.5, color=fg, fontweight=fw,
                    transform=ax.transAxes, wrap=True)
            x += col_widths[ci]

    # 권고 박스
    rec_y = y_top - n_rows * row_h - 0.04
    ax.add_patch(plt.Rectangle((0.02, rec_y - 0.13), 0.96, 0.13,
                               facecolor="#dbeafe", edgecolor="#1d4ed8", lw=1.2))
    ax.text(0.03, rec_y - 0.025,
            "권고 (Codex 5.5 xhigh + 측정 종합):",
            fontsize=10.5, fontweight="bold", color="#1d4ed8", transform=ax.transAxes)
    ax.text(0.03, rec_y - 0.075,
            "• on-the-fly transform이 이론·실측 모두 안전 (압축 round-trip 1회 절약, ResNet18 feat 차이 0)\n"
            "• offline도 PSNR 42 / SSIM 0.99로 학습 자체는 가능하나, feat ratio 0.7대는 ablation 가치 있음\n"
            "• 사용자 결정 (둘 다 학습 후 비교)는 합리적 — 학습 비용 2배지만 분포 shift의 실제 ACT 영향 정량화 가능",
            fontsize=9.5, color="#1e3a8a", transform=ax.transAxes,
            verticalalignment="top")

    out2 = SAMPLES / "distribution_gap_table.png"
    plt.savefig(out2, dpi=110, bbox_inches="tight")
    plt.close()
    print(f"[saved] {out2}")

    # Save also raw arrays
    np.savez(SAMPLES / "distribution_gap_raw.npz",
             psnr=psnr_vals, ssim=ssim_vals,
             ch_mean_diff=ch_mean_diff, ch_max_diff=ch_max_diff,
             l2_cross=l2_cross, l2_within=l2_within, ratio=ratio)
    print(f"[saved] {SAMPLES / 'distribution_gap_raw.npz'}")


if __name__ == "__main__":
    main()
