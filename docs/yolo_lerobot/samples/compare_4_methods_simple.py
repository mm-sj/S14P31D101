#!/usr/bin/env python3
"""왼팔 절반 ROI 4가지 처리 방식 단순 비교 (가로 4장).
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
IMAGENET_MEAN_BGR = (103, 116, 123)

for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break


def first_frame(mp4):
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def letterbox(img, target_hw=(480, 640), fill=IMAGENET_MEAN_BGR):
    h, w = img.shape[:2]
    th, tw = target_hw
    scale = min(tw / w, th / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(img, (new_w, new_h), cv2.INTER_LINEAR)
    out = np.full((th, tw, 3), fill, dtype=np.uint8)
    y0, x0 = (th - new_h) // 2, (tw - new_w) // 2
    out[y0:y0 + new_h, x0:x0 + new_w] = resized
    return out


def stretch(img, target_hw=(480, 640)):
    th, tw = target_hw
    return cv2.resize(img, (tw, th), cv2.INTER_LINEAR)


def main():
    frame = first_frame(MP4)
    # 왼팔 절반 ROI (사용자 선호 방향 = CCW)
    rx, ry, rw, rh = 80, 80, 240, 360
    half_left = frame[ry:ry + rh, rx:rx + rw]  # 240×360 세로형
    rot_ccw = cv2.rotate(half_left, cv2.ROTATE_90_COUNTERCLOCKWISE)  # 360×240 가로형

    methods = [
        ("A. stretch (회전 X)", stretch(half_left),
            "가로 2.67× 늘림\n오브젝트 가로로 왜곡"),
        ("B. letterbox (회전 X)", letterbox(half_left),
            "비율 보존\n좌우 padding 160px씩\n오브젝트 작음"),
        ("C. 90° CCW 회전 + letterbox ★", letterbox(rot_ccw),
            "비율 보존 + 회전\n위아래 padding 27px씩 (작음)\n오브젝트 큼"),
        ("D. 90° CCW 회전 + stretch", stretch(rot_ccw),
            "가로 1.78× 세로 2.0×\n약한 왜곡, padding 0"),
    ]

    fig, axes = plt.subplots(2, 4, figsize=(22, 9))
    fig.suptitle(
        "왼팔 절반 ROI (80,80,240,360) 4가지 처리 방식 단순 비교 — 같은 입력, 다른 결과",
        fontsize=14, fontweight="bold", y=0.99)

    # row 0: 입력 (왼팔 절반 + 회전한 모양 비교용)
    inputs = [
        ("왼팔 절반 crop 원본\n240×360 (세로형)", half_left),
        ("→ 90° CCW 회전\n360×240 (가로형)", rot_ccw),
        ("[참고] raw 640×480", frame),
        ("padding 색 = ImageNet mean\nBGR(103,116,123)", np.full((480, 640, 3), IMAGENET_MEAN_BGR, dtype=np.uint8)),
    ]
    for ax, (title, img) in zip(axes[0], inputs):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=11)
        ax.axis("off")

    # row 1: 4가지 방식 결과 (640×480 동일 크기)
    for ax, (label, img, desc) in zip(axes[1], methods):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(f"{label}\n{desc}", fontsize=10)
        ax.axis("off")

    plt.tight_layout()
    out = SAMPLES / "compare_4_methods_simple.png"
    plt.savefig(out, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
