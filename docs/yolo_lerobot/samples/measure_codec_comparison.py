#!/usr/bin/env python3
"""S14P31D101-368: codec 후보 검증 측정.

질문: h264_nvenc (NVIDIA HW 인코더, 빠름) 를 학습 dataset 재인코딩에 써도
      안전한가? — libaom-av1 (현재 사용, ratio 0.735) 와 분포 격차 비슷한가?

방법:
  단일 file-000.mp4 (av1 record 원본) 를 ROI crop+resize 적용 후
  세 가지 codec 으로 재인코딩 → 디코딩 → ResNet18 feature 비교.

  (A) raw_orig    : 원본 file-000.mp4 디코딩 (av1 1번)         [baseline 자연 변동용]
  (B) onthefly    : raw_orig → cv2 crop+resize (av1 1번)        [추론 시 실제 pipeline]
  (C) av1_off     : 원본 → ffmpeg libaom-av1 (crop+resize+av1)  (av1 2번)
  (D) nvenc_off   : 원본 → ffmpeg h264_nvenc (crop+resize+h264) (av1+h264)

판정:
  - ratio_av1   = L2(C, B) / within(C)   ≈ 0.735 (기존 측정 재현)
  - ratio_nvenc = L2(D, B) / within(D)
  - ratio_nvenc ≤ 0.75 → NVENC 채택 안전
  - ratio_nvenc > 0.80 → libaom-av1 유지

소요: la1 file-000 (240 frame) 변환 + 측정 ~3-5분.
"""
from __future__ import annotations
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import av
import cv2
import numpy as np
import torch
import torchvision

SAMPLES = Path(__file__).resolve().parent
ROI = (80, 80, 480, 360)            # x, y, w, h (4:3, 기존 baseline 과 동일)
TARGET_HW = (480, 640)              # h, w

ORIG_MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
N_SAMPLES = 30

IMG_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
IMG_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


# === ffmpeg 변환 ===
def vf_filter() -> str:
    rx, ry, rw, rh = ROI
    th, tw = TARGET_HW
    return f"crop={rw}:{rh}:{rx}:{ry},scale={tw}:{th}:flags=bilinear"


def encode(src: Path, dst: Path, codec: str) -> float:
    """src → ffmpeg crop+resize+codec → dst. 변환 시간(초) 반환."""
    if codec == "libaom-av1":
        enc = ["-c:v", "libaom-av1", "-crf", "30", "-b:v", "0",
               "-cpu-used", "8", "-pix_fmt", "yuv420p", "-g", "2"]
    elif codec == "h264_nvenc":
        # -g 2 (LeRobot default) 와 호환되도록 B-frame 0 으로 강제.
        enc = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr",
               "-cq", "23", "-b:v", "0", "-bf", "0",
               "-pix_fmt", "yuv420p", "-g", "2"]
    else:
        raise ValueError(codec)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-i", str(src), "-vf", vf_filter(), *enc, str(dst)]
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True)
    return time.perf_counter() - t0


# === decode / process ===
def decode_frames(mp4: Path, n: int) -> list[np.ndarray]:
    """mp4 → n frame 균등 추출 (BGR)."""
    with av.open(str(mp4)) as c:
        s = c.streams.video[0]
        total = s.frames
        targets = sorted(set(np.linspace(0, total - 1, n).astype(int).tolist()))
        target_set = set(targets)
        out = []
        for i, fr in enumerate(c.decode(s)):
            if i in target_set:
                out.append(fr.to_ndarray(format="bgr24"))
            if len(out) == n:
                break
    return out


def onthefly_process(bgr: np.ndarray) -> np.ndarray:
    """raw decoded BGR → cv2 crop+resize (= 추론과 동일)."""
    rx, ry, rw, rh = ROI
    cropped = bgr[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (TARGET_HW[1], TARGET_HW[0]),
                      interpolation=cv2.INTER_LINEAR)


# === metric utils ===
def to_tensor(bgr_batch: list[np.ndarray]) -> torch.Tensor:
    rgb = [cv2.cvtColor(x, cv2.COLOR_BGR2RGB) for x in bgr_batch]
    arr = np.stack(rgb).astype(np.float32) / 255.0
    return torch.from_numpy(arr).permute(0, 3, 1, 2)


def imagenet_normalize(x: torch.Tensor) -> torch.Tensor:
    return (x - IMG_MEAN.to(x.device)) / IMG_STD.to(x.device)


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    mse = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean()
    return float("inf") if mse == 0 else 10.0 * np.log10(255.0 ** 2 / mse)


_RESNET_BODY: torch.nn.Module | None = None


def resnet_body() -> torch.nn.Module:
    global _RESNET_BODY
    if _RESNET_BODY is None:
        m = torchvision.models.resnet18(weights="IMAGENET1K_V1").eval().to(DEVICE)
        _RESNET_BODY = torch.nn.Sequential(
            m.conv1, m.bn1, m.relu, m.maxpool,
            m.layer1, m.layer2, m.layer3, m.layer4,
        ).to(DEVICE)
    return _RESNET_BODY


def resnet18_feat(x_norm: torch.Tensor) -> torch.Tensor:
    with torch.no_grad():
        feat = resnet_body()(x_norm)
        return feat.mean(dim=(2, 3))


def compare(label: str, processed_frames: list[np.ndarray],
            onthefly_frames: list[np.ndarray]) -> dict:
    """label codec 결과 vs on-the-fly baseline 비교."""
    # pixel PSNR
    psnr_vals = [psnr(a, b) for a, b in zip(processed_frames, onthefly_frames)]
    # ResNet18 feature
    proc_t = imagenet_normalize(to_tensor(processed_frames)).to(DEVICE)
    on_t = imagenet_normalize(to_tensor(onthefly_frames)).to(DEVICE)
    proc_feat = resnet18_feat(proc_t)
    on_feat = resnet18_feat(on_t)
    l2_cross = (proc_feat - on_feat).norm(dim=1)
    cos = torch.nn.functional.cosine_similarity(proc_feat, on_feat, dim=1)
    # within (자연 변동 baseline)
    perm = torch.randperm(proc_feat.shape[0])
    l2_within = (proc_feat - proc_feat[perm]).norm(dim=1)
    ratio = (l2_cross.mean() / l2_within.mean()).item()
    out = {
        "psnr_mean_db": round(float(np.mean(psnr_vals)), 2),
        "psnr_min_db": round(float(min(psnr_vals)), 2),
        "resnet_l2_cross_mean": round(l2_cross.mean().item(), 3),
        "resnet_l2_within_mean": round(l2_within.mean().item(), 3),
        "cosine_sim_mean": round(cos.mean().item(), 4),
        "ratio_cross_over_within": round(ratio, 3),
    }
    print(f"\n[{label}]")
    print(f"  PSNR   mean={out['psnr_mean_db']:.2f} dB   min={out['psnr_min_db']:.2f}")
    print(f"  feat L2 cross   = {out['resnet_l2_cross_mean']:.3f}")
    print(f"  feat L2 within  = {out['resnet_l2_within_mean']:.3f}")
    print(f"  cosine sim      = {out['cosine_sim_mean']:.4f}")
    print(f"  ratio = L2(cross) / L2(within) = {out['ratio_cross_over_within']:.3f}")
    return out


def main():
    assert ORIG_MP4.exists(), f"원본 mp4 없음: {ORIG_MP4}"
    print(f"원본: {ORIG_MP4}")

    tmpdir = Path(tempfile.mkdtemp(prefix="codec_cmp_"))
    av1_mp4 = tmpdir / "av1.mp4"
    nvenc_mp4 = tmpdir / "nvenc.mp4"

    try:
        print("\n=== 인코딩 ===")
        t_av1 = encode(ORIG_MP4, av1_mp4, "libaom-av1")
        print(f"  libaom-av1 : {t_av1:.1f}s  ({av1_mp4.stat().st_size/1024:.0f} KB)")
        t_nv = encode(ORIG_MP4, nvenc_mp4, "h264_nvenc")
        print(f"  h264_nvenc : {t_nv:.1f}s  ({nvenc_mp4.stat().st_size/1024:.0f} KB)")
        print(f"  speedup    : {t_av1 / max(t_nv, 0.001):.1f}x")

        print(f"\n=== {N_SAMPLES} frame 디코딩 ===")
        orig = decode_frames(ORIG_MP4, N_SAMPLES)
        onthefly = [onthefly_process(f) for f in orig]
        av1_off = decode_frames(av1_mp4, N_SAMPLES)
        nvenc_off = decode_frames(nvenc_mp4, N_SAMPLES)
        print(f"  raw_orig  : {len(orig)} frames  shape={orig[0].shape}")
        print(f"  on-the-fly: {len(onthefly)} frames shape={onthefly[0].shape}")
        print(f"  av1_off   : {len(av1_off)} frames  shape={av1_off[0].shape}")
        print(f"  nvenc_off : {len(nvenc_off)} frames shape={nvenc_off[0].shape}")

        print("\n=== Codec 비교 (vs on-the-fly baseline) ===")
        r_av1 = compare("av1_off vs onthefly (현재 lab1to4_roi 와 동일 codec)",
                        av1_off, onthefly)
        r_nv = compare("nvenc_off vs onthefly (NVIDIA HW H264)",
                       nvenc_off, onthefly)

        print("\n=== 판정 ===")
        ratio_av1 = r_av1["ratio_cross_over_within"]
        ratio_nv = r_nv["ratio_cross_over_within"]
        print(f"  libaom-av1 ratio : {ratio_av1:.3f}  (기존 baseline 0.735)")
        print(f"  h264_nvenc ratio : {ratio_nv:.3f}")
        delta = ratio_nv - ratio_av1
        print(f"  delta            : {delta:+.3f}")
        if ratio_nv <= 0.75:
            verdict = "✓ NVENC OK — libaom-av1 와 비슷, 채택 안전"
        elif ratio_nv <= 0.80:
            verdict = "~ NVENC 경계선 — 조심스러운 채택 (학습 측정 권장)"
        else:
            verdict = "✗ NVENC reject — 분포 격차 너무 큼, libaom-av1 유지"
        print(f"  판정             : {verdict}")
        print(f"\n  속도 비교         : NVENC 이 libaom-av1 보다 {t_av1/max(t_nv,0.001):.1f}배 빠름")

        summary = {
            "roi": list(ROI),
            "target_hw": list(TARGET_HW),
            "samples": N_SAMPLES,
            "source_mp4": str(ORIG_MP4),
            "encoding_time_seconds": {
                "libaom_av1": round(t_av1, 2),
                "h264_nvenc": round(t_nv, 2),
                "speedup": round(t_av1 / max(t_nv, 0.001), 2),
            },
            "file_size_kb": {
                "libaom_av1": round(av1_mp4.stat().st_size / 1024, 0),
                "h264_nvenc": round(nvenc_mp4.stat().st_size / 1024, 0),
            },
            "av1_off_vs_onthefly": r_av1,
            "nvenc_off_vs_onthefly": r_nv,
            "verdict": verdict,
        }
        out_path = SAMPLES / "codec_comparison_summary.json"
        out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
        print(f"\n[saved] {out_path}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
