#!/usr/bin/env python3
"""Codec 기초 + Jetson Orin Nano 상황 + 우리 프로젝트 흐름 한 장."""
from __future__ import annotations
from pathlib import Path

import matplotlib.font_manager as fm
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt

SAMPLES = Path(__file__).resolve().parent

for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False


def box(ax, x, y, w, h, text, fc, ec="#334155", fs=9.5, fw="normal"):
    ax.add_patch(mpatches.FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.012",
        linewidth=1.2, facecolor=fc, edgecolor=ec))
    ax.text(x + w/2, y + h/2, text, ha="center", va="center",
            fontsize=fs, fontweight=fw, color="#0f172a", wrap=True)


def arrow(ax, x1, y1, x2, y2, label=None, color="#475569"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.8))
    if label:
        ax.text((x1+x2)/2, (y1+y2)/2 + 0.018, label, ha="center", va="bottom",
                fontsize=8.5, color=color, style="italic")


def sec_encoding(ax):
    """① 인코딩/디코딩 = 압축/풀기."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 2.2); ax.axis("off")
    ax.set_title("① 인코딩/디코딩 = 압축/풀기", fontsize=13, fontweight="bold", loc="left", pad=4)

    # raw frame box
    box(ax, 0.2, 0.8, 1.8, 0.8,
        "카메라 raw\n(픽셀)\n\n480×640×3×30fps\n= 27 MB/초", "#fef3c7", fs=8.5)
    arrow(ax, 2.05, 1.2, 3.55, 1.2, "인코딩 (encoding)\n= 압축", color="#dc2626")
    box(ax, 3.6, 0.8, 2.4, 0.8,
        "압축된 영상 파일\n(mp4)\n\nAV1 codec ≈ 0.3-1 MB/초\n(약 30-90배 작음)", "#fee2e2", fs=8.5)
    arrow(ax, 6.05, 1.2, 7.55, 1.2, "디코딩 (decoding)\n= 풀기", color="#15803d")
    box(ax, 7.6, 0.8, 1.8, 0.8,
        "다시 픽셀\n(거의 원본)\n\n약간 손상\n(lossy)", "#dcfce7", fs=8.5)

    ax.text(5.0, 0.25,
            "★ 압축은 lossy (손실). 풀어도 원본과 미세하게 달라짐. 이게 0.735의 본질.",
            ha="center", fontsize=10, fontweight="bold", color="#9a3412",
            bbox=dict(boxstyle="round,pad=0.4", fc="#fef3c7", ec="#9a3412", lw=1.2))


def sec_codecs(ax):
    """② AV1 vs H.264 비교 표."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 2.4); ax.axis("off")
    ax.set_title("② 압축 방법(codec) 종류 — 누가 만들었나, 왜 만들었나",
                 fontsize=13, fontweight="bold", loc="left", pad=4)

    headers = ["Codec", "만든 곳", "시점", "압축률", "Jetson HW 인코더", "Jetson HW 디코더"]
    rows = [
        ["H.264", "ITU-T+ISO/IEC", "2003", "보통", "✓ 있음", "✓ 있음"],
        ["H.265", "ITU-T+ISO/IEC", "2013", "H.264보다 50%↑", "✓ 있음", "✓ 있음"],
        ["AV1", "AOMedia\n(Google·Netflix·MS)", "2018", "가장 효율적\n(라이선스 무료)", "✗ 없음 ★", "✓ 있음"],
    ]
    col_w = [1.0, 2.0, 1.0, 2.0, 2.0, 2.0]
    x0 = 0.0
    row_h = 0.42
    y_top = 2.0
    # header
    x = x0
    for i, h in enumerate(headers):
        ax.add_patch(mpatches.Rectangle((x, y_top), col_w[i], row_h,
                                          fc="#1e293b", ec="white", lw=0.5))
        ax.text(x + col_w[i]/2, y_top + row_h/2, h, ha="center", va="center",
                color="white", fontsize=9, fontweight="bold")
        x += col_w[i]
    # rows
    for ri, row in enumerate(rows):
        x = x0
        is_av1 = ri == 2
        for ci, cell in enumerate(row):
            fc = "#fef3c7" if is_av1 else ("#f8fafc" if ri % 2 == 0 else "white")
            ax.add_patch(mpatches.Rectangle((x, y_top - (ri+1)*row_h),
                                              col_w[ci], row_h,
                                              fc=fc, ec="#cbd5e1", lw=0.5))
            ax.text(x + col_w[ci]/2, y_top - (ri+0.5)*row_h, cell,
                    ha="center", va="center", fontsize=8.5,
                    fontweight="bold" if is_av1 else "normal", color="#0f172a")
            x += col_w[ci]

    ax.text(5.0, 0.2,
            "★ Jetson Orin Nano는 AV1 디코딩만 됨. AV1 녹화는 불가능. "
            "녹화하려면 H.264나 H.265 써야 함. (현재 우리 dataset은 노트북에서 AV1로 녹화됨 — OK)",
            ha="center", fontsize=9.5, color="#1e3a8a",
            bbox=dict(boxstyle="round,pad=0.4", fc="#dbeafe", ec="#1d4ed8", lw=1.0))


def sec_our_flow(ax):
    """③ 우리 프로젝트 흐름 — 어디서 어떻게 codec 거치나."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 4); ax.axis("off")
    ax.set_title("③ 우리 프로젝트 — 어디서 어떻게 codec 거치는가",
                 fontsize=13, fontweight="bold", loc="left", pad=4)

    cam = "#fef3c7"
    av1 = "#fecaca"
    cv2c = "#bbf7d0"
    act = "#c7d2fe"

    # Row 1: 녹화 (record)
    y = 3.2
    ax.text(0.05, y + 0.3, "[녹화] 노트북 + 로봇 + 카메라",
            fontsize=10, fontweight="bold", color="#0f172a")
    box(ax, 0.1, y - 0.2, 1.4, 0.5, "카메라\nraw 픽셀", cam, fs=8)
    arrow(ax, 1.5, y + 0.05, 2.8, y + 0.05)
    box(ax, 2.8, y - 0.2, 1.6, 0.5, "AV1 인코딩\n(노트북 CPU)", av1, fs=8)
    arrow(ax, 4.4, y + 0.05, 5.5, y + 0.05)
    box(ax, 5.5, y - 0.2, 2.0, 0.5, "*.mp4 저장\n(AV1 압축됨)", av1, fs=8)
    ax.text(8.0, y - 0.45, "→ 이미 완료\n  (buds_left_la1 등)",
            fontsize=8.5, color="#15803d", fontweight="bold")

    # Row 2: 학습 — offline (av1×2)
    y = 2.3
    ax.text(0.05, y + 0.3, "[학습 옵션 A] offline pre-processed (현재 background로 만든 *_roi)",
            fontsize=10, fontweight="bold", color="#b91c1c")
    box(ax, 0.1, y - 0.2, 1.6, 0.5, "AV1 mp4\n(녹화본)", av1, fs=8)
    arrow(ax, 1.7, y + 0.05, 2.7, y + 0.05)
    box(ax, 2.7, y - 0.2, 1.6, 0.5, "AV1 디코딩\n→ ffmpeg crop", cv2c, fs=8)
    arrow(ax, 4.3, y + 0.05, 5.3, y + 0.05)
    box(ax, 5.3, y - 0.2, 1.6, 0.5, "AV1 인코딩\n(*_roi mp4)", av1, fs=8)
    arrow(ax, 6.9, y + 0.05, 7.9, y + 0.05)
    box(ax, 7.9, y - 0.2, 1.4, 0.5, "AV1 디코딩\n→ ACT 학습", act, fs=8)
    ax.text(5.0, y - 0.45, "★ AV1 손상 2번 — 추론과 가장 멀어짐 (ratio 0.735)",
            ha="center", fontsize=8.5, color="#b91c1c", fontweight="bold")

    # Row 3: 학습 — on-the-fly (av1×1)
    y = 1.4
    ax.text(0.05, y + 0.3, "[학습 옵션 B] on-the-fly (Codex 권장)",
            fontsize=10, fontweight="bold", color="#15803d")
    box(ax, 0.1, y - 0.2, 1.6, 0.5, "AV1 mp4\n(녹화본)", av1, fs=8)
    arrow(ax, 1.7, y + 0.05, 2.7, y + 0.05)
    box(ax, 2.7, y - 0.2, 1.6, 0.5, "AV1 디코딩\n→ 메모리에서", cv2c, fs=8)
    arrow(ax, 4.3, y + 0.05, 5.3, y + 0.05)
    box(ax, 5.3, y - 0.2, 1.6, 0.5, "cv2.resize\n(crop+resize)", cv2c, fs=8)
    arrow(ax, 6.9, y + 0.05, 7.9, y + 0.05)
    box(ax, 7.9, y - 0.2, 1.4, 0.5, "ACT 학습", act, fs=8)
    ax.text(5.0, y - 0.45, "AV1 손상 1번 — 추론과 더 가까움",
            ha="center", fontsize=8.5, color="#15803d", fontweight="bold")

    # Row 4: 추론 (Jetson)
    y = 0.45
    ax.text(0.05, y + 0.3, "[추론] Jetson Orin Nano (실제 로봇 동작)",
            fontsize=10, fontweight="bold", color="#1d4ed8")
    box(ax, 0.1, y - 0.2, 1.4, 0.5, "카메라\nraw 픽셀", cam, fs=8)
    arrow(ax, 1.5, y + 0.05, 2.5, y + 0.05)
    box(ax, 2.5, y - 0.2, 1.6, 0.5, "cv2.resize\n(crop+resize)", cv2c, fs=8)
    arrow(ax, 4.1, y + 0.05, 5.1, y + 0.05)
    box(ax, 5.1, y - 0.2, 1.4, 0.5, "ACT 추론", act, fs=8)
    ax.text(7.0, y - 0.05,
            "AV1 손상 0번 — 카메라 raw 직접\n(codec 자체 안 거침)",
            fontsize=8.5, color="#1d4ed8", fontweight="bold")


def main():
    fig = plt.figure(figsize=(15, 12))
    gs = fig.add_gridspec(3, 1, height_ratios=[0.7, 1.0, 1.6], hspace=0.15)
    sec_encoding(fig.add_subplot(gs[0]))
    sec_codecs(fig.add_subplot(gs[1]))
    sec_our_flow(fig.add_subplot(gs[2]))
    fig.suptitle("Codec 기초 + Jetson Orin Nano 상황 + 우리 프로젝트 흐름",
                 fontsize=15, fontweight="bold", y=0.995)
    out = SAMPLES / "explain_codec_basics.png"
    plt.savefig(out, dpi=120, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
