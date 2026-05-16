#!/usr/bin/env python3
"""사용자 설명용 그림 1장.

내용:
  (위) 3가지 데이터 흐름 비교 (offline / on-the-fly / inference)
  (중) ResNet18 feature ratio 0.735가 무엇인가 시각적 설명
  (아래) 전체 phase 진행도 (현재 위치)
"""
from __future__ import annotations
from pathlib import Path

import matplotlib
import matplotlib.font_manager as fm
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

SAMPLES = Path(__file__).resolve().parent

# 한글 폰트
for cand in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf"):
    if Path(cand).exists():
        fm.fontManager.addfont(cand)
        plt.rcParams["font.family"] = fm.FontProperties(fname=cand).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False


def draw_box(ax, x, y, w, h, text, color, fontsize=9, fontweight="normal"):
    ax.add_patch(mpatches.FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.012",
        linewidth=1.2, facecolor=color, edgecolor="#334155"))
    ax.text(x + w/2, y + h/2, text, ha="center", va="center",
            fontsize=fontsize, fontweight=fontweight, color="#0f172a", wrap=True)


def draw_arrow(ax, x1, y1, x2, y2, label=None, color="#475569"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.6))
    if label:
        ax.text((x1+x2)/2, (y1+y2)/2 + 0.012, label, ha="center", va="bottom",
                fontsize=8, color=color, style="italic")


def section_pipelines(ax):
    """위 섹션: 3가지 데이터 흐름 비교."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 4)
    ax.axis("off")
    ax.set_title("① 데이터 흐름 비교 — 학습 입력 vs 추론 입력이 얼마나 다른가",
                 fontsize=13, fontweight="bold", loc="left", pad=6)

    # Common: camera → AV1 record
    cam_col = "#fef3c7"
    av1_col = "#fecaca"
    cv2_col = "#bbf7d0"
    act_col = "#c7d2fe"

    # Row 1: offline (av1 2번)
    y = 3.0
    ax.text(0.05, y + 0.25, "(A) Offline pre-processed (현재 buds_left_la1_roi)",
            fontsize=10, fontweight="bold", color="#b91c1c")
    boxes_a = [
        (0.05, "카메라\nraw BGR", cam_col),
        (1.4,  "AV1 인코딩\n(record)", av1_col),
        (2.75, "AV1 디코딩\n→ BGR", av1_col),
        (4.1,  "ffmpeg\ncrop+scale", cv2_col),
        (5.45, "AV1 인코딩\n(processed) ★", av1_col),
        (6.95, "AV1 디코딩\n→ BGR", av1_col),
        (8.45, "ACT\n학습 입력", act_col),
    ]
    for x, t, c in boxes_a:
        draw_box(ax, x, y - 0.2, 1.25, 0.5, t, c, fontsize=8.2)
    for i in range(len(boxes_a) - 1):
        draw_arrow(ax, boxes_a[i][0] + 1.25, y + 0.05,
                   boxes_a[i+1][0],  y + 0.05)
    ax.text(5.45 + 0.625, y - 0.42, "★ AV1 인코딩이 2번 들어감 (추가 lossy round-trip)",
            ha="center", fontsize=8.5, color="#b91c1c", fontweight="bold")

    # Row 2: on-the-fly
    y = 1.7
    ax.text(0.05, y + 0.25, "(B) On-the-fly transform (Codex 권장, train script에서 적용)",
            fontsize=10, fontweight="bold", color="#15803d")
    boxes_b = [
        (0.05, "카메라\nraw BGR", cam_col),
        (1.4,  "AV1 인코딩\n(record)", av1_col),
        (2.75, "AV1 디코딩\n→ BGR", av1_col),
        (4.1,  "cv2.resize\ncrop+resize", cv2_col),
        (5.45, "ACT\n학습 입력", act_col),
    ]
    for x, t, c in boxes_b:
        draw_box(ax, x, y - 0.2, 1.25, 0.5, t, c, fontsize=8.2)
    for i in range(len(boxes_b) - 1):
        draw_arrow(ax, boxes_b[i][0] + 1.25, y + 0.05,
                   boxes_b[i+1][0],  y + 0.05)
    ax.text(2.75 + 0.625, y - 0.42, "AV1 1번만 (record 시)",
            ha="center", fontsize=8.5, color="#15803d", fontweight="bold")

    # Row 3: inference
    y = 0.4
    ax.text(0.05, y + 0.25, "(C) 실시간 추론 (실제 로봇 동작 시)",
            fontsize=10, fontweight="bold", color="#1d4ed8")
    boxes_c = [
        (0.05, "카메라\nraw BGR", cam_col),
        (1.4,  "cv2.resize\ncrop+resize", cv2_col),
        (2.75, "ACT\n추론 입력", act_col),
    ]
    for x, t, c in boxes_c:
        draw_box(ax, x, y - 0.2, 1.25, 0.5, t, c, fontsize=8.2)
    for i in range(len(boxes_c) - 1):
        draw_arrow(ax, boxes_c[i][0] + 1.25, y + 0.05,
                   boxes_c[i+1][0],  y + 0.05)
    ax.text(0.05 + 0.625, y - 0.42, "AV1 0번 (raw)",
            ha="center", fontsize=8.5, color="#1d4ed8", fontweight="bold")

    # 결론
    ax.text(7.0, 1.0,
            "→ 학습(A 또는 B)이\n   추론(C)와 다를수록\n   ACT 성능 ↓\n\n"
            "→ B가 C와 더 가까움\n   (AV1 round-trip 1회 차이)",
            ha="left", va="center", fontsize=10, color="#0f172a",
            bbox=dict(boxstyle="round,pad=0.5", fc="#fef9c3", ec="#854d0e", lw=1.2))


def section_ratio(ax):
    """중간 섹션: ratio 0.735의 의미."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 3)
    ax.axis("off")
    ax.set_title("② ResNet18 feature ratio 0.735가 무엇인가?",
                 fontsize=13, fontweight="bold", loc="left", pad=6)

    # 측정 방법 설명
    ax.text(0.05, 2.5,
            "측정 방법: 같은 원본 frame을 (A) offline 경로와 (B) on-the-fly 경로로 각각 처리 → "
            "두 결과를 ImageNet pretrained ResNet18(ACT의 vision backbone)에 통과 → "
            "그 출력 feature vector 간 거리 측정.",
            fontsize=9.5, color="#0f172a", wrap=True)

    # 시각화: 두 종류의 거리 비교
    # 자연 변동 baseline
    ax.add_patch(mpatches.FancyBboxPatch(
        (0.3, 0.6), 4.2, 1.4, boxstyle="round,pad=0.012",
        facecolor="#e2e8f0", edgecolor="#64748b", lw=1.2))
    ax.text(2.4, 1.85, "📊 baseline: 자연스러운 frame-간 거리",
            ha="center", fontsize=10.5, fontweight="bold", color="#334155")
    ax.text(2.4, 1.45,
            "= 같은 dataset 안의 다른 frame들 사이 ResNet18 feature L2\n"
            "  (예: episode 0의 0초 frame ↔ 10초 frame)",
            ha="center", fontsize=9, color="#475569")
    ax.text(2.4, 0.9, "측정값: 2.268", ha="center",
            fontsize=12, fontweight="bold", color="#1e293b")

    # 압축 차이
    ax.add_patch(mpatches.FancyBboxPatch(
        (5.5, 0.6), 4.2, 1.4, boxstyle="round,pad=0.012",
        facecolor="#fed7aa", edgecolor="#9a3412", lw=1.2))
    ax.text(7.6, 1.85, "🔍 압축으로 인한 거리",
            ha="center", fontsize=10.5, fontweight="bold", color="#9a3412")
    ax.text(7.6, 1.45,
            "= 같은 frame을 (A) offline vs (B) on-the-fly로 처리한\n"
            "  두 결과 사이 ResNet18 feature L2",
            ha="center", fontsize=9, color="#7c2d12")
    ax.text(7.6, 0.9, "측정값: 1.667", ha="center",
            fontsize=12, fontweight="bold", color="#7c2d12")

    # ratio
    ax.text(5.0, 0.25, "Ratio = 1.667 ÷ 2.268 = ",
            ha="right", va="center", fontsize=11, color="#0f172a")
    ax.text(5.0, 0.25, " 0.735",
            ha="left", va="center", fontsize=18, fontweight="bold", color="#dc2626")
    ax.text(7.5, 0.25,
            "= '압축 노이즈가 frame 자연 변동의 73.5% 수준'",
            ha="left", va="center", fontsize=10, color="#0f172a", style="italic")


def section_phases(ax):
    """아래 섹션: 전체 phase 진행도."""
    ax.set_xlim(0, 10); ax.set_ylim(0, 4)
    ax.axis("off")
    ax.set_title("③ 전체 단계 — 우리는 지금 어디?",
                 fontsize=13, fontweight="bold", loc="left", pad=6)

    phases = [
        ("Phase 0", "셋업 (Jira·워크트리·env)", "done", "2026-05-17"),
        ("Phase 1", "사전 점검 (YOLO 산출물 + dataset 구조 + 마스킹 전략 결정)", "done", ""),
        ("Phase 2", "ROI crop+resize + 분포 차이 측정 + on-the-fly wrapper + lab1to4 변환", "current", "지금 여기"),
        ("Phase 3", "Ablation 학습 (원본 / offline ROI / on-the-fly ROI / +jitter aug)", "todo", ""),
        ("Phase 4", "실시간 추론 wrapper + ffmpeg vs cv2.resize 픽셀 일치 측정", "todo", ""),
        ("Phase 5", "eval rollout 결과 정리 + MR", "todo", ""),
    ]
    status_color = {"done": "#86efac", "current": "#fde68a", "todo": "#e2e8f0"}
    status_icon  = {"done": "✓", "current": "▶", "todo": "○"}
    status_text  = {"done": "DONE", "current": "IN PROGRESS", "todo": "TODO"}

    y0 = 3.5
    h = 0.55
    gap = 0.05
    for i, (name, desc, st, note) in enumerate(phases):
        y = y0 - i * (h + gap)
        # row
        ax.add_patch(mpatches.FancyBboxPatch(
            (0.1, y - h/2), 9.8, h,
            boxstyle="round,pad=0.012",
            facecolor=status_color[st],
            edgecolor="#94a3b8" if st != "current" else "#b45309",
            lw=2.2 if st == "current" else 1.0))
        ax.text(0.25, y, f"{status_icon[st]}  {name}",
                ha="left", va="center", fontsize=10.5,
                fontweight="bold" if st == "current" else "normal",
                color="#0f172a")
        ax.text(1.8, y, desc, ha="left", va="center", fontsize=9.5,
                color="#1e293b",
                fontweight="bold" if st == "current" else "normal")
        ax.text(9.7, y, f"[{status_text[st]}]" + (f"  {note}" if note else ""),
                ha="right", va="center", fontsize=8.5,
                color="#475569", style="italic" if note else "normal")

    # Phase 2 안 상세
    ax.text(0.25, 0.05,
            "Phase 2 세부: 2a-2c ✓ offline 변환·validator   2d ✓ ROI 4:3 재선택   "
            "2e ✓ 분포 차이 측정 (PSNR 42 / SSIM 0.99 / feat ratio 0.735)   "
            "2f ✓ LeRobot ImageTransforms 조사   2g ▶ lab1to4 변환 (background)   2h ▶ on-the-fly wrapper 작성",
            ha="left", va="bottom", fontsize=8.5, color="#1e293b", wrap=True,
            bbox=dict(boxstyle="round,pad=0.4", fc="#fef9c3", ec="#a16207", lw=1.0))


def main():
    fig = plt.figure(figsize=(14, 14))
    gs = fig.add_gridspec(3, 1, height_ratios=[1.0, 0.8, 1.2], hspace=0.15)
    section_pipelines(fig.add_subplot(gs[0]))
    section_ratio(fig.add_subplot(gs[1]))
    section_phases(fig.add_subplot(gs[2]))
    fig.suptitle("S14P31D101-368 — Phase 2 정리: 데이터 흐름 / 측정값 / 진행도",
                 fontsize=15, fontweight="bold", y=0.995)
    out = SAMPLES / "explain_pipeline_and_ratio.png"
    plt.savefig(out, dpi=120, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"[saved] {out}")


if __name__ == "__main__":
    main()
