#!/usr/bin/env python3
"""사용자에게 카메라 처리 옵션 5가지 시각 비교.

옵션:
  1. raw           — 처리 없음
  2. roi-center    — 매트 중앙 crop+resize (현재 ROI)
  3. roi-left      — 매트 왼쪽 절반 crop+resize (단팔 왼팔용)
  4. roi-right     — 매트 오른쪽 절반 crop+resize (단팔 오른팔용)
  5. mask-outside  — 매트 외부 검은색 fill (역마스킹)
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

# 한글 폰트
for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break

# ROI 좌표 (4:3 비율, 480x640 target과 stretch 0)
ROI_CENTER = {"x": 80, "y": 80, "w": 480, "h": 360}
ROI_LEFT = {"x": 0, "y": 80, "w": 480, "h": 360}
ROI_RIGHT = {"x": 160, "y": 80, "w": 480, "h": 360}
TARGET_HW = (480, 640)


def first_frame(mp4: Path) -> np.ndarray:
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def crop_resize(frame: np.ndarray, roi: dict, target_hw=TARGET_HW) -> np.ndarray:
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (target_hw[1], target_hw[0]),
                      interpolation=cv2.INTER_LINEAR)


def mask_outside(frame: np.ndarray, roi: dict) -> np.ndarray:
    """매트 외부 검은색 fill (역마스킹)."""
    out = frame.copy()
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    out[:ry, :] = 0
    out[ry + rh:, :] = 0
    out[ry:ry + rh, :rx] = 0
    out[ry:ry + rh, rx + rw:] = 0
    return out


def overlay_roi_box(frame: np.ndarray, roi: dict, color=(0, 255, 255)) -> np.ndarray:
    """ROI 박스 overlay (raw frame 위에 노란 사각형)."""
    out = frame.copy()
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cv2.rectangle(out, (rx, ry), (rx + rw, ry + rh), color, 2)
    return out


def main():
    frame = first_frame(MP4)
    H, W = frame.shape[:2]
    print(f"frame {W}x{H}")

    # 옵션별 결과
    panels = [
        ("1. raw\n처리 없음", frame),
        ("2. roi-center\n매트 중앙 4:3 crop+resize\n(현재 우리 ROI, lab1to4_roi 학습됨)",
            crop_resize(frame, ROI_CENTER)),
        ("3. roi-left\n매트 왼쪽 절반 4:3 crop+resize\n(단팔 왼팔 task용)",
            crop_resize(frame, ROI_LEFT)),
        ("4. roi-right\n매트 오른쪽 절반 4:3 crop+resize\n(단팔 오른팔 task용)",
            crop_resize(frame, ROI_RIGHT)),
        ("5. mask-outside\n매트 외부 검은색 fill\n('역마스킹', shape 유지)",
            mask_outside(frame, ROI_CENTER)),
    ]

    # ROI 박스 overlay 도 같이 (raw 위에 어디가 잘리는지 표시)
    overlay_panels = [
        ("raw + ROI overlay\n(roi-center 박스, 노란 사각형)",
            overlay_roi_box(frame, ROI_CENTER)),
        ("raw + ROI overlay\n(roi-left, 왼팔 영역)",
            overlay_roi_box(frame, ROI_LEFT, color=(0, 200, 255))),
        ("raw + ROI overlay\n(roi-right, 오른팔 영역)",
            overlay_roi_box(frame, ROI_RIGHT, color=(0, 100, 255))),
    ]

    # 1행: 5가지 처리 결과
    # 2행: 어디가 잘리는지 ROI overlay (3개)
    fig, axes = plt.subplots(2, 5, figsize=(22, 9))
    fig.suptitle(
        "카메라 처리 옵션 5가지 비교 — 모델별 학습 시 사용한 옵션과 추론 시점 옵션이 일치해야 함",
        fontsize=14, fontweight="bold", y=0.99)

    for ax, (title, img) in zip(axes[0], panels):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # 2행: 3개 overlay + 빈 2개
    for i, ax in enumerate(axes[1]):
        if i < len(overlay_panels):
            title, img = overlay_panels[i]
            ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            ax.set_title(title, fontsize=10)
        else:
            # 추가 정보 박스
            ax.text(0.5, 0.6,
                    "용어 정리:\n\n"
                    "raw  = 처리 없음\n"
                    "roi-center / left / right  = 매트 영역 crop+resize\n"
                    "mask-outside  = ROI 외부 검은색 fill (역마스킹)\n\n"
                    "ROI 4:3 (480×360) + target 640×480 4:3\n"
                    "→ stretch 0, 검은 배경 없음\n\n"
                    "현재 우리 학습 모델 (lab1to4_roi)\n"
                    "= roi-center 처리 dataset 학습본",
                    ha="center", va="center", fontsize=9.5,
                    transform=ax.transAxes,
                    bbox=dict(boxstyle="round,pad=0.5", fc="#fef3c7", ec="#92400e", lw=1.2))
            ax.axis("off")

    plt.tight_layout()
    out = SAMPLES / "compare_processing_options.png"
    plt.savefig(out, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
