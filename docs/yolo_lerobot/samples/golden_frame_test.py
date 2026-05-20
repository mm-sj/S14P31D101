#!/usr/bin/env python3
"""Golden frame test — train wrapper와 inference wrapper가 같은 frame에서 동일 텐서를 산출하는지 검증.

Codex 5.5 xhigh 3차 권고 (Phase 2l):
  같은 한 장을 train wrapper와 inference wrapper에 넣고
  shape/range/channel/feature embedding 비교.

검증 흐름:
  원본 mp4 (av1) → ① LeRobot 학습 경로 (torchvision/torchcodec decode → RGB CHW float → TrainROITransform)
                  → ② 추론 경로 (opencv BGR HWC uint8 decode → bgr_uint8_to_act_input)

기대: ① ≈ ② (max abs diff < 0.01 정도, float32 + cv2 interpolation 동일)
"""
from __future__ import annotations
import sys
from pathlib import Path

import av
import cv2
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np
import torch
import torchvision

SAMPLES = Path(__file__).resolve().parent
sys.path.insert(0, str(SAMPLES.parent))
from on_the_fly_transform import TrainROITransform     # noqa: E402
from lib.roi_preprocess import bgr_uint8_to_act_input  # noqa: E402

MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
N_FRAMES = 10

# 한글 폰트
for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break


def _decode_frames_pyav(mp4: Path, n: int, fmt: str) -> list[np.ndarray]:
    """pyav SW 디코딩 (av1 hardware decoder 없는 환경 호환).
    fmt: 'rgb24' (LeRobot 학습 경로 시뮬레이션) 또는 'bgr24' (카메라 시뮬레이션).
    """
    with av.open(str(mp4)) as c:
        stream = c.streams.video[0]
        total = stream.frames
        indices = set(np.linspace(0, total - 1, n).astype(int).tolist())
        out: list[np.ndarray] = []
        for i, fr in enumerate(c.decode(stream)):
            if i in indices:
                out.append(fr.to_ndarray(format=fmt))
            if len(out) == n:
                break
    return out


def decode_for_train(mp4: Path, n: int) -> torch.Tensor:
    """LeRobot 학습 경로 시뮬레이션: av decode → RGB → CHW float [0,1] (LeRobot video_utils.py:380 동일)."""
    rgb_list = _decode_frames_pyav(mp4, n, "rgb24")
    arr = np.stack(rgb_list).astype(np.float32) / 255.0   # (N, H, W, 3) RGB float
    return torch.from_numpy(arr).permute(0, 3, 1, 2).contiguous()  # (N, 3, H, W)


def decode_for_infer(mp4: Path, n: int) -> list[np.ndarray]:
    """카메라 시뮬레이션: av decode → BGR HWC uint8 (V4L2/OpenCV 카메라 입력 형식)."""
    return _decode_frames_pyav(mp4, n, "bgr24")


def main():
    print(f"Decoding {N_FRAMES} frames from {MP4.name}...")
    train_frames = decode_for_train(MP4, N_FRAMES)      # (N, 3, H, W) RGB float
    infer_frames = decode_for_infer(MP4, N_FRAMES)      # list of (H, W, 3) BGR uint8

    train_tf = TrainROITransform(jpeg_aug=False)        # 결정론적 (aug off)

    print(f"\n=== Per-frame train vs infer tensor diff ===")
    print(f"{'frame':>5} | {'shape':>14} | {'dtype':>10} | {'mean abs diff':>14} | {'max abs diff':>13} | {'PSNR (dB)':>10}")
    diffs: list[dict] = []
    for i in range(N_FRAMES):
        # ① Train path
        train_out = train_tf(train_frames[i])           # (3, 480, 640) RGB float [0,1]
        # ② Infer path
        infer_out = bgr_uint8_to_act_input(infer_frames[i])  # (3, 480, 640) RGB float [0,1]
        assert train_out.shape == infer_out.shape
        d = (train_out - infer_out).abs()
        mse = ((train_out - infer_out) ** 2).mean().item()
        psnr = 10 * np.log10(1.0 / mse) if mse > 0 else float("inf")
        diffs.append({"mean": d.mean().item(), "max": d.max().item(), "psnr": psnr})
        print(f"  {i:>3} | {tuple(train_out.shape)!s:>14} | "
              f"{str(train_out.dtype):>10} | {d.mean().item():>14.6f} | "
              f"{d.max().item():>13.4f} | {psnr:>10.2f}")

    mean_psnr = np.mean([x["psnr"] for x in diffs])
    mean_abs = np.mean([x["mean"] for x in diffs])
    max_abs = max(x["max"] for x in diffs)
    print(f"\nOverall: mean abs diff = {mean_abs:.6f}, max abs diff = {max_abs:.4f}, "
          f"mean PSNR = {mean_psnr:.2f} dB")
    if max_abs < 0.01 and mean_psnr > 50:
        verdict = "✓ 두 경로 사실상 동일 (train-infer divergence 무시 가능)"
    elif max_abs < 0.05 and mean_psnr > 35:
        verdict = "△ 작은 차이 존재 (대부분 av1↔opencv decode 차이로 추정, 학습에 영향 미미)"
    else:
        verdict = "✗ 큰 차이 — RGB/BGR 순서, interpolation, normalize 어딘가 mismatch 의심"
    print(f"\n{verdict}\n")

    # === ResNet18 feature distance (학습-추론 backbone 관점) ===
    print("=== Frozen ResNet18 feature distance ===")
    IMG_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
    IMG_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    m = torchvision.models.resnet18(weights="IMAGENET1K_V1").eval().to(device)
    body = torch.nn.Sequential(m.conv1, m.bn1, m.relu, m.maxpool,
                                m.layer1, m.layer2, m.layer3, m.layer4)

    train_batch = torch.stack([train_tf(train_frames[i]) for i in range(N_FRAMES)]).to(device)
    infer_batch = torch.stack([bgr_uint8_to_act_input(f) for f in infer_frames]).to(device)
    train_norm = (train_batch - IMG_MEAN.to(device)) / IMG_STD.to(device)
    infer_norm = (infer_batch - IMG_MEAN.to(device)) / IMG_STD.to(device)
    with torch.no_grad():
        train_feat = body(train_norm).mean(dim=(2, 3))
        infer_feat = body(infer_norm).mean(dim=(2, 3))
    l2 = (train_feat - infer_feat).norm(dim=1)
    cos = torch.nn.functional.cosine_similarity(train_feat, infer_feat, dim=1)
    print(f"  L2(train, infer)         mean={l2.mean():.4f}  std={l2.std():.4f}")
    print(f"  cosine_sim(train, infer) mean={cos.mean():.6f}  min={cos.min():.6f}")
    if l2.mean() < 0.5 and cos.mean() > 0.999:
        print("  ✓ Feature space 사실상 동일 — train wrap과 infer wrap이 같은 표현 산출")
    elif l2.mean() < 2.0 and cos.mean() > 0.995:
        print("  △ Feature 거의 동일 — 작은 차이는 decode 백엔드 차이로 추정")
    else:
        print("  ✗ Feature 차이 큼 — pipeline mismatch 추적 필요")

    # === 시각 비교 grid ===
    fig, axes = plt.subplots(3, 4, figsize=(14, 9))
    for i, ax_col in enumerate(axes.T):
        if i >= 4:
            break
        t = (train_tf(train_frames[i]).permute(1, 2, 0).numpy() * 255).clip(0, 255).astype(np.uint8)
        u = (bgr_uint8_to_act_input(infer_frames[i]).permute(1, 2, 0).numpy() * 255).clip(0, 255).astype(np.uint8)
        d = np.abs(t.astype(int) - u.astype(int)).astype(np.uint8) * 5  # 5× 강조
        ax_col[0].imshow(t); ax_col[0].set_title(f"frame {i} — train wrap")
        ax_col[1].imshow(u); ax_col[1].set_title(f"frame {i} — infer wrap")
        ax_col[2].imshow(d); ax_col[2].set_title(f"|diff|×5  max={d.max()}")
        for ax in ax_col:
            ax.axis("off")
    fig.suptitle(f"Golden frame test — train wrap vs infer wrap\n"
                 f"mean abs diff = {mean_abs:.5f}, max = {max_abs:.4f}, mean PSNR = {mean_psnr:.2f} dB",
                 fontsize=12, fontweight="bold")
    plt.tight_layout()
    out = SAMPLES / "golden_frame_test.png"
    plt.savefig(out, dpi=110, bbox_inches="tight")
    plt.close()
    print(f"\n[saved] {out}")


if __name__ == "__main__":
    main()
