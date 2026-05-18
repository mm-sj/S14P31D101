#!/usr/bin/env python3
"""사용자 4가지 질문에 대한 시각/수치 검증.

생성물:
1. 같은 첫 프레임에 4가지 fill 색 비교 (검정/회색/초록/ImageNet mean)
   + 각 색의 ImageNet stats 정규화 후 z-score (얼마나 OOD인지)
2. ROI crop+resize 버전 (검정 패딩 없이 작업 영역 확대)
3. seg 마스크 기반 fill 시연 (yolov8n-seg, 객체 외부만 색 채움)
4. 실시간 처리 latency 측정 (numpy fill, cv2.resize, ROI crop, YOLO seg)
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import av
import cv2
import numpy as np
from ultralytics import YOLO

OUT = Path(__file__).resolve().parent
DET_MODEL = "/home/gunho/project/2_em/embedded/yolov8n.pt"
SEG_MODEL = "/home/gunho/project/2_em/embedded/yolov8n-seg.pt"

# LeRobot factory.py:32 IMAGENET_STATS
IMG_MEAN = np.array([0.485, 0.456, 0.406])   # RGB, 0-1
IMG_STD = np.array([0.229, 0.224, 0.225])

ROI = {"x": 120, "y": 80, "w": 400, "h": 320}

# fill 색 후보 (BGR for OpenCV)
FILLS = {
    "black":  (0, 0, 0),
    "gray":   (127, 127, 127),
    "green":  (0, 255, 0),
    "imagenet_mean": (103, 116, 123),   # BGR ≈ RGB(123,116,103) = ImageNet mean × 255
}


def zscore_for_color_bgr(bgr: tuple[int, int, int]) -> tuple[float, float, float]:
    """fill 색을 ImageNet 정규화했을 때 z-score (RGB 순)."""
    rgb = np.array([bgr[2], bgr[1], bgr[0]]) / 255.0
    z = (rgb - IMG_MEAN) / IMG_STD
    return tuple(round(float(v), 2) for v in z)


def read_first_frame(mp4: Path) -> np.ndarray:
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def apply_fill(img: np.ndarray, roi: dict, bgr: tuple) -> np.ndarray:
    out = np.full_like(img, bgr, dtype=np.uint8)
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    out[y:y+h, x:x+w] = img[y:y+h, x:x+w]
    return out


def apply_crop_resize(img: np.ndarray, roi: dict, target_hw=(480, 640)) -> np.ndarray:
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = img[y:y+h, x:x+w]
    th, tw = target_hw
    return cv2.resize(cropped, (tw, th), interpolation=cv2.INTER_LINEAR)


def apply_seg_fill(img: np.ndarray, seg_model: YOLO, bgr: tuple,
                   conf: float = 0.25) -> tuple[np.ndarray, int]:
    """yolov8n-seg가 잡은 객체 mask 합집합 외부를 단색으로 채움."""
    res = seg_model(img, conf=conf, verbose=False, device="cpu")
    if not res or res[0].masks is None:
        return np.full_like(img, bgr), 0
    masks = res[0].masks.data.cpu().numpy()
    H, W = img.shape[:2]
    union = np.zeros((H, W), dtype=np.uint8)
    for m in masks:
        mb = cv2.resize((m > 0.5).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
        union |= mb
    out = np.full_like(img, bgr, dtype=np.uint8)
    out[union > 0] = img[union > 0]
    return out, int(masks.shape[0])


def label_panel(img: np.ndarray, title: str, sublines: list[str] | None = None,
                pad: int = 105) -> np.ndarray:
    h, w = img.shape[:2]
    canvas = np.zeros((h + pad, w, 3), dtype=np.uint8)
    canvas[pad:] = img
    cv2.putText(canvas, title, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    for i, line in enumerate(sublines or []):
        cv2.putText(canvas, line, (8, 44 + i * 15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 220, 255), 1)
    return canvas


def main():
    mp4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
    frame = read_first_frame(mp4)
    H, W = frame.shape[:2]
    print(f"frame {W}x{H}")

    panels: list[np.ndarray] = []

    # === Panel 0: 원본 ===
    panels.append(label_panel(frame, "0) RAW (480x640)", ["learn target reference"]))

    # === Panels 1-4: ROI fill 4가지 ===
    fill_zscores: dict[str, tuple] = {}
    for name, bgr in FILLS.items():
        z = zscore_for_color_bgr(bgr)
        fill_zscores[name] = z
        masked = apply_fill(frame, ROI, bgr)
        sublines = [
            f"BGR={bgr}",
            f"after ImageNet norm: R={z[0]} G={z[1]} B={z[2]}",
            f"||z||={(z[0]**2 + z[1]**2 + z[2]**2)**0.5:.2f}  (0 = neutral)",
        ]
        panels.append(label_panel(masked, f"ROI fill: {name}", sublines))

    # === Panel 5: crop + resize ===
    cropped = apply_crop_resize(frame, ROI, target_hw=(480, 640))
    panels.append(label_panel(cropped, "ROI crop + resize 640x480",
                              [f"crop {ROI['w']}x{ROI['h']} → 640x480 linear",
                               "no black padding · full pixel use",
                               "aspect 5:4 → 4:3 (slight stretch)"]))

    # === Panel 6: seg-based fill (ImageNet mean) ===
    seg = YOLO(SEG_MODEL)
    seg_filled, n_masks = apply_seg_fill(frame, seg, FILLS["imagenet_mean"])
    panels.append(label_panel(seg_filled, "YOLOv8n-seg fill (COCO classes)",
                              [f"{n_masks} mask(s) preserved",
                               "outside → ImageNet mean",
                               "downside: gripper/buds NOT in COCO"]))

    # === Composite: 2 rows x 4 cols (last cell empty if odd) ===
    cols = 4
    rows = (len(panels) + cols - 1) // cols
    ph, pw = panels[0].shape[:2]
    canvas = np.zeros((rows * ph, cols * pw, 3), dtype=np.uint8)
    for i, p in enumerate(panels):
        r, c = divmod(i, cols)
        canvas[r*ph:(r+1)*ph, c*pw:(c+1)*pw] = p
    cv2.imwrite(str(OUT / "compare_fills.png"), canvas)
    print(f"[saved] {OUT / 'compare_fills.png'}  ({canvas.shape[1]}x{canvas.shape[0]})")

    # === Latency measurement ===
    print("\n[latency, 100 iter avg on CPU]")
    bench: dict[str, float] = {}

    def bench_fn(name, fn, *args):
        for _ in range(3):  # warmup
            fn(*args)
        t0 = time.perf_counter()
        for _ in range(100):
            fn(*args)
        dt = (time.perf_counter() - t0) / 100 * 1000
        bench[name] = round(dt, 3)
        print(f"  {name:30s}: {dt:6.3f} ms")

    bench_fn("apply_fill (black)", apply_fill, frame, ROI, FILLS["black"])
    bench_fn("apply_fill (imagenet_mean)", apply_fill, frame, ROI, FILLS["imagenet_mean"])
    bench_fn("apply_crop_resize 640x480", apply_crop_resize, frame, ROI)
    # YOLO seg는 GPU/CPU 차이가 매우 큼. CPU만 측정.
    t0 = time.perf_counter()
    for _ in range(10):
        apply_seg_fill(frame, seg, FILLS["imagenet_mean"])
    bench["apply_seg_fill (yolov8n-seg, CPU)"] = round((time.perf_counter() - t0) / 10 * 1000, 1)
    print(f"  {'apply_seg_fill (yolov8n-seg, CPU)':30s}: {bench['apply_seg_fill (yolov8n-seg, CPU)']} ms")

    summary = {
        "ROI": ROI,
        "imagenet_stats": {"mean_RGB": IMG_MEAN.tolist(), "std_RGB": IMG_STD.tolist()},
        "fill_zscores_after_imagenet_norm": fill_zscores,
        "latency_ms_avg": bench,
        "frame_budget_30Hz_ms": round(1000 / 30, 2),
    }
    (OUT / "compare_fills_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n[saved] {OUT / 'compare_fills_summary.json'}")


if __name__ == "__main__":
    main()
