#!/usr/bin/env python3
"""ROI 좌표 의미 설명 + roi-center 절반 자르기 옵션 시각화.

사용자 의도:
- roi-center (80,80,480,360) = 책상 너머 배경 잘라낸 매트 영역
- 그 안에서 왼쪽 절반 / 오른쪽 절반 자르고 싶음
- 오브젝트 크게 보이는 게 좋음 (stretch vs letterbox 둘 다 보여줌)
- letterbox padding = ImageNet mean BGR(103,116,123)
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


def first_frame(mp4: Path) -> np.ndarray:
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def crop_stretch(frame, roi, target_hw=(480, 640)):
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    return cv2.resize(cropped, (target_hw[1], target_hw[0]), cv2.INTER_LINEAR)


def crop_letterbox(frame, roi, target_hw=(480, 640), fill=IMAGENET_MEAN_BGR):
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]
    th, tw = target_hw
    scale = min(tw / rw, th / rh)
    new_w, new_h = int(rw * scale), int(rh * scale)
    resized = cv2.resize(cropped, (new_w, new_h), cv2.INTER_LINEAR)
    out = np.full((th, tw, 3), fill, dtype=np.uint8)
    y0, x0 = (th - new_h) // 2, (tw - new_w) // 2
    out[y0:y0 + new_h, x0:x0 + new_w] = resized
    return out


def overlay_roi(frame, roi, color=(0, 255, 255), label=""):
    out = frame.copy()
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cv2.rectangle(out, (rx, ry), (rx + rw, ry + rh), color, 2)
    if label:
        cv2.putText(out, label, (rx + 4, max(0, ry - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
    return out


def annotate_coords(frame: np.ndarray) -> np.ndarray:
    """좌표 의미 시각화: (0,0) 표시 + 격자."""
    out = frame.copy()
    H, W = out.shape[:2]
    # (0,0) 표시
    cv2.putText(out, "(0,0)", (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    cv2.putText(out, f"({W},{H})", (W - 90, H - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    # 80px 격자 (가이드)
    for x in range(0, W + 1, 80):
        cv2.line(out, (x, 0), (x, H), (60, 60, 60), 1)
    for y in range(0, H + 1, 80):
        cv2.line(out, (0, y), (W, y), (60, 60, 60), 1)
    return out


def main():
    frame = first_frame(MP4)
    H, W = frame.shape[:2]
    print(f"frame {W}x{H}")

    # ROI 정의
    ROI_CENTER = {"x": 80, "y": 80, "w": 480, "h": 360, "name": "roi-center"}
    ROI_HALF_L = {"x": 80, "y": 80, "w": 240, "h": 360, "name": "roi-center 왼쪽 절반"}
    ROI_HALF_R = {"x": 320, "y": 80, "w": 240, "h": 360, "name": "roi-center 오른쪽 절반"}

    fig, axes = plt.subplots(3, 4, figsize=(22, 14))
    fig.suptitle(
        "ROI 좌표 의미 설명 + roi-center 절반 자르기 옵션\n"
        "사용자 의도: 책상 너머 배경 잘라낸 매트 영역에서 절반씩 task별 분기",
        fontsize=13, fontweight="bold", y=0.995)

    # === row 0: 좌표 의미 + roi-center 박스 ===
    annotated = annotate_coords(frame)
    overlay_center = overlay_roi(annotated, ROI_CENTER, (0, 255, 255), "roi-center")
    overlay_half_l = overlay_roi(annotated, ROI_HALF_L, (0, 150, 255), "LEFT half")
    overlay_half_r = overlay_roi(annotated, ROI_HALF_R, (255, 150, 0), "RIGHT half")

    row0 = [
        ("좌표 의미 (회색 격자 80px 단위)\n(0,0) 왼쪽 위 → (640,480) 오른쪽 아래",
            annotated),
        ("roi-center (80, 80, 480, 360)\nx=80,y=80 시작 / 가로 480 세로 360\n→ 매트 영역 (책상 너머 잘라냄)",
            overlay_center),
        ("roi-center 왼쪽 절반 (80, 80, 240, 360)\n→ 왼팔 task용\n가로 240, 세로 360 (2:3 세로형)",
            overlay_half_l),
        ("roi-center 오른쪽 절반 (320, 80, 240, 360)\n→ 오른팔 task용\n동일 비율",
            overlay_half_r),
    ]
    for ax, (title, img) in zip(axes[0], row0):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # === row 1: stretch 결과 (사용자 선호 = 오브젝트 크게) ===
    row1 = [
        ("[stretch] roi-center → 640×480\n(현재 우리 lab1to4_roi 학습 모델)",
            crop_stretch(frame, ROI_CENTER)),
        ("[stretch] 왼쪽 절반 → 640×480\n가로 2.67×, 세로 1.33× (왜곡 큼)\n오브젝트 가로로 늘어남",
            crop_stretch(frame, ROI_HALF_L)),
        ("[stretch] 오른쪽 절반 → 640×480\n동일 왜곡\n오브젝트 크게 보임 + 비율 깨짐",
            crop_stretch(frame, ROI_HALF_R)),
        ("비교: raw 원본 640×480\n(stretch 없음, 그대로)",
            frame),
    ]
    for ax, (title, img) in zip(axes[1], row1):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    # === row 2: letterbox 결과 (ImageNet mean fill) ===
    row2 = [
        ("[letterbox] roi-center → 640×480\n(비율 4:3 = 4:3, padding 0)",
            crop_letterbox(frame, ROI_CENTER)),
        ("[letterbox] 왼쪽 절반 → 640×480\n2:3 → 4:3 fit: 320×480 + 좌우 padding 160px\n오브젝트 그대로, padding 옆에",
            crop_letterbox(frame, ROI_HALF_L)),
        ("[letterbox] 오른쪽 절반 → 640×480\n동일 letterbox\npadding 색 = ImageNet mean (gray-blue)",
            crop_letterbox(frame, ROI_HALF_R)),
        ("padding 색 = BGR(103,116,123)\nImageNet 정규화 후 z=0 (neutral)\n검정 (z=-2)보다 학습 친화적",
            np.full((480, 640, 3), IMAGENET_MEAN_BGR, dtype=np.uint8)),
    ]
    for ax, (title, img) in zip(axes[2], row2):
        ax.imshow(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ax.set_title(title, fontsize=10)
        ax.axis("off")

    plt.tight_layout()
    out = SAMPLES / "explore_roi_v2.png"
    plt.savefig(out, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
