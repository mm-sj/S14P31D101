#!/usr/bin/env python3
"""roi-center 절반 + 회전 옵션 시각 비교.

사용자 아이디어: 세로형 ROI (240×360) → 90도 회전하면 가로형 (360×240)
→ target 640×480 (가로형)에 letterbox padding 거의 없음. 오브젝트 큼 + 비율 보존.

ACT 입장: 학습-추론 모두 같은 회전 적용 → 분포 일관성 유지 OK.
Frontend 영상: raw 그대로 demon 으로 송출 → 사용자 시각 변화 없음.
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


def crop(frame, roi):
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    return frame[ry:ry + rh, rx:rx + rw]


def fit_letterbox(img, target_hw=(480, 640), fill=IMAGENET_MEAN_BGR):
    h, w = img.shape[:2]
    th, tw = target_hw
    scale = min(tw / w, th / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(img, (new_w, new_h), cv2.INTER_LINEAR)
    out = np.full((th, tw, 3), fill, dtype=np.uint8)
    y0, x0 = (th - new_h) // 2, (tw - new_w) // 2
    out[y0:y0 + new_h, x0:x0 + new_w] = resized
    return out, (new_w, new_h, x0, y0)


def stretch(img, target_hw=(480, 640)):
    th, tw = target_hw
    return cv2.resize(img, (tw, th), cv2.INTER_LINEAR)


def main():
    frame = first_frame(MP4)
    print(f"frame {frame.shape}")

    ROI_HALF_L = {"x": 80, "y": 80, "w": 240, "h": 360}
    ROI_HALF_R = {"x": 320, "y": 80, "w": 240, "h": 360}

    left_crop = crop(frame, ROI_HALF_L)        # 240×360 (세로형)
    right_crop = crop(frame, ROI_HALF_R)        # 240×360 (세로형)

    # 회전: cv2.rotate. ROTATE_90_CLOCKWISE / COUNTERCLOCKWISE
    left_rot_cw = cv2.rotate(left_crop, cv2.ROTATE_90_CLOCKWISE)        # → 360×240 (가로형)
    left_rot_ccw = cv2.rotate(left_crop, cv2.ROTATE_90_COUNTERCLOCKWISE) # → 360×240 (가로형)
    right_rot_cw = cv2.rotate(right_crop, cv2.ROTATE_90_CLOCKWISE)
    right_rot_ccw = cv2.rotate(right_crop, cv2.ROTATE_90_COUNTERCLOCKWISE)

    # 처리 결과 계산
    left_stretch = stretch(left_crop)
    left_lb, _ = fit_letterbox(left_crop)
    left_rot_lb, info_l = fit_letterbox(left_rot_cw)
    print(f"left_rot_cw letterbox: image {info_l[0]}x{info_l[1]} + padding")

    right_rot_lb, info_r = fit_letterbox(right_rot_cw)

    fig, axes = plt.subplots(3, 4, figsize=(22, 13))
    fig.suptitle(
        "절반 ROI 회전 옵션 비교 — 사용자 아이디어: 90도 회전 → letterbox padding 거의 없음\n"
        "ACT 입장에서 학습-추론 모두 같은 회전 적용 시 분포 일관성 OK",
        fontsize=13, fontweight="bold", y=0.995)

    # === row 0: 입력 (왼팔 절반 crop) 변형 ===
    row0 = [
        (f"왼팔 절반 crop 원본\n240×360 (세로형)", left_crop),
        (f"왼팔 절반 → 90° CW 회전\n360×240 (가로형)", left_rot_cw),
        (f"왼팔 절반 → 90° CCW 회전\n360×240 (가로형)", left_rot_ccw),
        ("[참고] raw 640×480", frame),
    ]
    for ax, (title, img) in zip(axes[0], row0):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # === row 1: 왼팔 절반 처리 결과 비교 ===
    row1 = [
        ("[방식 A] stretch (회전 X)\n240×360 → 640×480\n가로 2.67× 왜곡",
            left_stretch),
        ("[방식 B] letterbox (회전 X)\n240×360 → 320×480 + 좌우 padding\npadding 50% (큼)",
            left_lb),
        ("[방식 C] 90° CW 회전 + letterbox\n360×240 → 640×427 + 위아래 padding 26px\npadding 10% (작음) ★",
            left_rot_lb),
        ("[방식 C] 90° CW 회전 + stretch\n360×240 → 640×480\n가로 1.78× 세로 2× (약한 왜곡)",
            stretch(left_rot_cw)),
    ]
    for ax, (title, img) in zip(axes[1], row1):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # === row 2: 오른팔도 동일 ===
    row2 = [
        ("오른팔 절반 crop 원본\n240×360 (세로형)", right_crop),
        ("오른팔 절반 → 90° CW 회전\n360×240 (가로형)", right_rot_cw),
        ("[방식 C] 오른팔 90° CW + letterbox\nletterbox padding 10% 만",
            right_rot_lb),
        ("[방식 C] 오른팔 90° CW + stretch\n가로 1.78× 세로 2× (약한 왜곡)",
            stretch(right_rot_cw)),
    ]
    for ax, (title, img) in zip(axes[2], row2):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    plt.tight_layout()
    out = SAMPLES / "explore_roi_rotation.png"
    plt.savefig(out, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
