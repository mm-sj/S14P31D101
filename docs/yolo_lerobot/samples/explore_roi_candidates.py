#!/usr/bin/env python3
"""다양한 ROI 후보 + 파란 트레이 가시성 비교.

사용자 우려:
- 현재 roi-center (80,80,480,360) 가 너무 좁아 파란 트레이 안 보일 수도
- 절반 crop 시 검은 padding 사용 OK (실시간 일관성만)
- 오른팔 task = 왼팔 안 보여도 OK

여러 ROI 후보 시각 비교 + letterbox 처리.
"""
from __future__ import annotations
from pathlib import Path

import av
import cv2
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np

SAMPLES = Path(__file__).resolve().parent
MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")

for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break


def first_frame(mp4: Path) -> np.ndarray:
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def crop_resize_letterbox(frame, roi, target_hw=(480, 640), fill=(0, 0, 0)):
    """ROI crop → aspect 유지하며 target 안에 letterbox padding 적용."""
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    th, tw = target_hw
    # ROI aspect = rw/rh, target aspect = tw/th
    scale = min(tw / rw, th / rh)
    new_w = int(rw * scale)
    new_h = int(rh * scale)
    resized = cv2.resize(cropped, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    out = np.full((th, tw, 3), fill, dtype=np.uint8)
    y0 = (th - new_h) // 2
    x0 = (tw - new_w) // 2
    out[y0:y0 + new_h, x0:x0 + new_w] = resized
    return out


def crop_resize_stretch(frame, roi, target_hw=(480, 640)):
    """ROI crop → stretch (aspect 무시)."""
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (target_hw[1], target_hw[0]),
                      interpolation=cv2.INTER_LINEAR)


def overlay_roi(frame, roi, color=(0, 255, 255), label=""):
    out = frame.copy()
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cv2.rectangle(out, (rx, ry), (rx + rw, ry + rh), color, 2)
    if label:
        cv2.putText(out, label, (rx + 4, max(0, ry - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
    return out


def main():
    frame = first_frame(MP4)
    H, W = frame.shape[:2]
    print(f"frame {W}x{H}")

    # ROI 후보들
    ROI_CURRENT = {"x": 80, "y": 80, "w": 480, "h": 360, "name": "현재 roi-center", "ar": "4:3"}
    ROI_FULL_MAT = {"x": 0, "y": 0, "w": 640, "h": 480, "name": "매트 전체", "ar": "4:3 (전체)"}
    ROI_WIDE = {"x": 40, "y": 40, "w": 560, "h": 400, "name": "넓은 매트", "ar": "7:5"}
    ROI_LEFT_HALF = {"x": 0, "y": 80, "w": 320, "h": 360, "name": "왼쪽 절반",
                     "ar": "8:9 (세로 letterbox)"}
    ROI_RIGHT_HALF = {"x": 320, "y": 80, "w": 320, "h": 360, "name": "오른쪽 절반",
                      "ar": "8:9 (세로 letterbox)"}

    # 2개 row × 3개 col 그리드:
    # row 1: 원본 + ROI overlay (5 후보 중 3개 - center, full, wide)
    # row 2: crop+resize 결과 (5 후보 중 3개 - center stretch, left letterbox, right letterbox)
    fig, axes = plt.subplots(3, 4, figsize=(20, 12))
    fig.suptitle(
        "ROI 후보 탐색 — buds_left_la1/file-000 첫 frame\n"
        "파란 트레이 위치 + ROI 영역 + crop+resize 결과 비교",
        fontsize=13, fontweight="bold", y=0.995)

    # row 0: raw + 5가지 ROI overlay
    row0 = [
        ("RAW 원본 (640×480)\n파란 트레이 위치 확인용", frame),
        (f"{ROI_CURRENT['name']} ({ROI_CURRENT['ar']})\n(80,80,480,360) — 현재 학습 모델",
            overlay_roi(frame, ROI_CURRENT, (0, 255, 255))),
        (f"{ROI_FULL_MAT['name']} ({ROI_FULL_MAT['ar']})\n(0,0,640,480) — 처리 없음과 동일",
            overlay_roi(frame, ROI_FULL_MAT, (0, 200, 0))),
        (f"{ROI_WIDE['name']} ({ROI_WIDE['ar']})\n(40,40,560,400) — 넓게 + 작은 letterbox",
            overlay_roi(frame, ROI_WIDE, (255, 100, 100))),
    ]
    for ax, (title, img) in zip(axes[0], row0):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # row 1: 절반 crop ROI overlay
    row1 = [
        ("raw + 왼팔 task ROI overlay\n(0,80,320,360)",
            overlay_roi(frame, ROI_LEFT_HALF, (0, 150, 255), "LEFT")),
        ("raw + 오른팔 task ROI overlay\n(320,80,320,360)",
            overlay_roi(frame, ROI_RIGHT_HALF, (255, 150, 0), "RIGHT")),
        ("raw + 양팔 task ROI overlay\n(80,80,480,360) center",
            overlay_roi(frame, ROI_CURRENT, (0, 255, 255), "BOTH")),
        ("raw + 매트 전체 ROI overlay\n(0,0,640,480) — letterbox 0",
            overlay_roi(frame, ROI_FULL_MAT, (0, 200, 0), "FULL")),
    ]
    for ax, (title, img) in zip(axes[1], row1):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # row 2: crop+resize 결과 (letterbox 처리)
    row2 = [
        ("결과: 왼팔 task\nROI 절반 → letterbox 640×480\n(검은 padding 옆에)",
            crop_resize_letterbox(frame, ROI_LEFT_HALF)),
        ("결과: 오른팔 task\nROI 절반 → letterbox 640×480",
            crop_resize_letterbox(frame, ROI_RIGHT_HALF)),
        ("결과: 양팔 task\nroi-center stretch → 640×480\n(현재 학습 모델 본 것)",
            crop_resize_stretch(frame, ROI_CURRENT)),
        ("결과: 매트 전체 stretch → 640×480\n(처리 없음과 거의 동일)",
            crop_resize_stretch(frame, ROI_FULL_MAT)),
    ]
    for ax, (title, img) in zip(axes[2], row2):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    plt.tight_layout()
    out = SAMPLES / "explore_roi_candidates.png"
    plt.savefig(out, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
