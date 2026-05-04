"""S14P31D101-312 Phase 4 검증 측정 (Phase 2 픽스 적용 후).

Phase 1과 동일한 측정 방법론, 차이점:
    - 자비스 N: 5 → 10 (통계 신뢰도 ↑, bimodal 회수 패턴 관찰)
    - 멈춰 N: 5 유지 (베이스라인 100%, 회귀 체크용)
    - 미스 시 jarvis_score 분포를 카테고리화 (게인 효과 판정)

Same methodology as Phase 1, with N raised for jarvis (5 → 10) and
miss-score categorization for diagnostic insight.

전제 / Prerequisites:
    - mic gain 5/7 (main.py _set_mic_gain 호출 후 또는 amixer -c 0 sset Mic 5)
    - voice_pipeline.py inline stop→wake cross-suppression 적용된 빌드

사용 / Usage:
    cd embedded
    .venv/bin/python -m scripts.measure_312_phase4

산출물 / Output:
    tasks/312_phase4_validation.csv
    tasks/312_phase4_validation.md
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import sounddevice as sd

from voice.detector import MultiWakeWordDetector, _find_jabra_device

# Phase 1 스크립트의 측정 유틸 재사용 (코드 중복 방지)
from scripts.measure_312_phase1 import (
    KEYWORD_MODELS,
    THRESHOLDS,
    NOISE_SEC,
    COUNTDOWN_BEFORE_SPEAK,
    CAPTURE_SEC_PER_TRIAL,
    capture_chunks,
    measure_max_score,
    rms_dbfs_from_chunks,
    countdown,
    status,
    get_alsa_gain,
)

# (label, distance_cm, n_trials)  — 자비스만 N=10, 멈춰는 5 유지
TRIALS = [
    ("자비스", 10, 10),
    ("자비스", 30, 10),
    ("자비스", 50, 10),
    ("자비스", 100, 10),
    ("멈춰", 100, 5),
    ("멈춰", 30, 5),
]

THIS_FILE = Path(__file__).resolve()
EMBEDDED_DIR = THIS_FILE.parent.parent
REPO_ROOT = EMBEDDED_DIR.parent
CSV_PATH = REPO_ROOT / "tasks" / "312_phase4_validation.csv"
MD_PATH = REPO_ROOT / "tasks" / "312_phase4_validation.md"

# 합격 기준 (사용자 확정)
PASS_RATE = 80  # %
PASS_DIST_CM = 100

# 미스 score 카테고리 — 게인 효과 판정용
# - DEAD: 0~0.05 (모델이 발화 자체를 분류 못함, 게인 효과 무관)
# - WEAK: 0.05~0.30 (약한 매칭, 게인으로 회수 가능성 낮음)
# - BORDERLINE: 0.30~0.55 (threshold 인하로 회수 가능)
# - NEAR: 0.55~threshold (threshold 미세조정으로 회수 가능)
def categorize_miss(score: float, threshold: float) -> str:
    if score < 0.05:
        return "DEAD"
    if score < 0.30:
        return "WEAK"
    if score < 0.55:
        return "BORDERLINE"
    if score < threshold:
        return "NEAR"
    return "OK"


def main() -> int:
    print("=" * 72)
    print("  S14P31D101-312 Phase 4 검증 측정")
    print("=" * 72)
    print(f"  CSV:        {CSV_PATH}")
    print(f"  MD:         {MD_PATH}")
    print(f"  THRESHOLDS: jarvis={THRESHOLDS['jarvis']} / stop={THRESHOLDS['stop']}")
    print(f"  ALSA gain:  {get_alsa_gain()}   (5/7 = 0dB 권장)")
    print(f"  자비스 N=10 / 멈춰 N=5  (Phase 1: 자비스 N=5)")
    print()

    print("[detector 로딩]")
    t0 = time.time()
    detector = MultiWakeWordDetector(
        keyword_models=KEYWORD_MODELS,
        thresholds=THRESHOLDS,
        cooldowns={"jarvis": 0.0, "stop": 0.0},
    )
    print(f"  로드 완료 {time.time() - t0:.1f}s")

    device = _find_jabra_device()
    print(f"  마이크: device={device} ({sd.query_devices(device)['name']})")
    print()

    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "phase", "label", "distance_cm", "trial",
            "jarvis_score", "stop_score",
            "jarvis_status", "stop_status",
            "rms_dbfs", "peak_dbfs", "miss_category", "note",
        ])

    rows: list[list] = []

    # ===== 무음 5초 (FP 회귀 체크) =====
    print("=" * 72)
    print("  [무음 5초] FP 회귀 체크 (Phase 1 베이스라인 jarvis 0.0018)")
    print("=" * 72)
    print(f"  마이크에서 약 1m 떨어진 위치, {NOISE_SEC}초간 무발화.")
    input("  >>> 준비되면 Enter: ")
    countdown(COUNTDOWN_BEFORE_SPEAK)
    print(f"  ★ 측정 중... ({NOISE_SEC:.0f}s)")

    chunks = capture_chunks(NOISE_SEC, device)
    rms_db, peak_db = rms_dbfs_from_chunks(chunks)
    ms = measure_max_score(detector, chunks)
    js, ss = ms["jarvis"], ms["stop"]
    js_st, ss_st = status(js, THRESHOLDS["jarvis"]), status(ss, THRESHOLDS["stop"])

    print(f"\n  RMS dBFS:  {rms_db:.2f}")
    print(f"  jarvis max: {js:.4f}  [{js_st}]   (Phase 1: 0.0018)")
    print(f"  stop   max: {ss:.4f}  [{ss_st}]   (Phase 1: 0.0006)")

    rows.append([
        "noise", "무음", "", "",
        f"{js:.4f}", f"{ss:.4f}", js_st, ss_st,
        f"{rms_db:.2f}", f"{peak_db:.2f}", "-", "FP regression check",
    ])

    # ===== 거리별 인식률 =====
    print()
    print("=" * 72)
    print("  거리별 인식률 측정")
    print("=" * 72)

    for kw, dist_cm, n in TRIALS:
        target = "jarvis" if kw == "자비스" else "stop"
        thresh = THRESHOLDS[target]

        print(f"\n--- '{kw}' @ {dist_cm}cm × {n}회  (target={target}, thr={thresh}) ---")
        print(f"  마이크에서 {dist_cm}cm 위치로 이동, '{kw}' {n}회 발화.")
        input("  >>> 준비되면 Enter: ")

        for trial in range(1, n + 1):
            print(f"\n  [{trial}/{n}] {COUNTDOWN_BEFORE_SPEAK}초 뒤 '{kw}'...")
            countdown(COUNTDOWN_BEFORE_SPEAK)
            print(f"  ★ 발화 ({CAPTURE_SEC_PER_TRIAL:.1f}s 캡처)")

            chunks = capture_chunks(CAPTURE_SEC_PER_TRIAL, device)
            rms_db, peak_db = rms_dbfs_from_chunks(chunks)
            ms = measure_max_score(detector, chunks)
            js, ss = ms["jarvis"], ms["stop"]
            js_st, ss_st = status(js, THRESHOLDS["jarvis"]), status(ss, THRESHOLDS["stop"])

            target_score = js if target == "jarvis" else ss
            target_st = js_st if target == "jarvis" else ss_st
            cat = categorize_miss(target_score, thresh)
            print(f"    {target} score={target_score:.4f} [{target_st} / {cat}]   "
                  f"jarvis={js:.4f} stop={ss:.4f}   "
                  f"rms={rms_db:.1f}dB")

            rows.append([
                "1-3", kw, dist_cm, trial,
                f"{js:.4f}", f"{ss:.4f}", js_st, ss_st,
                f"{rms_db:.2f}", f"{peak_db:.2f}", cat,
                f"target={target}",
            ])

        # 그룹 요약
        sub = [r for r in rows if r[1] == kw and r[2] == dist_cm]
        ok = sum(1 for r in sub
                 if (float(r[4]) if target == "jarvis" else float(r[5])) >= thresh)
        rate = ok / n * 100
        print(f"\n  >> '{kw}' @ {dist_cm}cm 인식률: {ok}/{n} = {rate:.0f}%")

        if kw == "자비스":
            cross = sum(1 for r in sub if float(r[5]) >= THRESHOLDS["stop"])
            if cross > 0:
                print(f"  >> ⚠ jarvis→stop cross-trigger: {cross}/{n}")

    # CSV 저장
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerows(rows)

    # ===== 최종 요약 + 합격 기준 자동 평가 =====
    print()
    print("=" * 72)
    print("  최종 요약")
    print("=" * 72)

    noise_row = rows[0]
    js_silence = float(noise_row[4])
    ss_silence = float(noise_row[5])
    rms_silence = float(noise_row[8])

    print(f"\n[무음 FP 회귀]")
    js_pass = "✅" if js_silence < THRESHOLDS["jarvis"] else "❌"
    print(f"  {js_pass} jarvis FP: {js_silence:.4f}  (Phase 1: 0.0018, 합격 기준 < {THRESHOLDS['jarvis']})")
    print(f"  RMS:        {rms_silence:.2f} dBFS")

    print(f"\n[거리별 인식률]")
    print(f"{'항목':<22}{'시도':>6}{'OK':>6}{'%':>8}{'cross':>8}")
    print("-" * 55)

    summary = []
    for kw, dist_cm, n in TRIALS:
        target = "jarvis" if kw == "자비스" else "stop"
        thresh = THRESHOLDS[target]
        sub = [r for r in rows if r[1] == kw and r[2] == dist_cm]
        ok = sum(1 for r in sub
                 if (float(r[4]) if target == "jarvis" else float(r[5])) >= thresh)
        cross = (sum(1 for r in sub if float(r[5]) >= THRESHOLDS["stop"])
                 if kw == "자비스" else 0)
        rate = ok / n * 100
        cross_disp = f"{cross}/{n}" if kw == "자비스" else "-"
        print(f"{kw}@{dist_cm}cm{'':<10}{n:>6}{ok:>6}{rate:>7.0f}%{cross_disp:>8}")
        summary.append((kw, dist_cm, n, ok, rate, cross, sub))

    # 자비스 미스 score 분포
    print(f"\n[자비스 미스 score 분포]  (게인 효과 판정 / 데이터 재수집 트리거)")
    print(f"  카테고리: DEAD(0~0.05) / WEAK(0.05~0.30) / BORDERLINE(0.30~0.55) / NEAR(0.55~thr)")
    print(f"{'거리':<10}{'DEAD':>8}{'WEAK':>8}{'BORDERLINE':>14}{'NEAR':>8}")
    print("-" * 50)
    for kw, dist_cm, n, ok, rate, cross, sub in summary:
        if kw != "자비스":
            continue
        cats = {"DEAD": 0, "WEAK": 0, "BORDERLINE": 0, "NEAR": 0}
        for r in sub:
            c = r[10]
            if c in cats:
                cats[c] += 1
        print(f"{dist_cm}cm{'':<6}{cats['DEAD']:>8}{cats['WEAK']:>8}"
              f"{cats['BORDERLINE']:>14}{cats['NEAR']:>8}")

    # 합격 기준 평가
    print()
    print("=" * 72)
    print("  합격 기준 평가")
    print("=" * 72)

    pass_jarvis = next((s for s in summary if s[0] == "자비스" and s[1] == 100), None)
    pass_stop = next((s for s in summary if s[0] == "멈춰" and s[1] == 100), None)
    pass_stop_30 = next((s for s in summary if s[0] == "멈춰" and s[1] == 30), None)
    cross_total = sum(s[5] for s in summary if s[0] == "자비스")
    cross_n = sum(s[2] for s in summary if s[0] == "자비스")

    checks = []

    if pass_jarvis:
        ok = pass_jarvis[4] >= PASS_RATE
        checks.append(("자비스 1m ≥ 80%", ok, f"{pass_jarvis[4]:.0f}% ({pass_jarvis[3]}/{pass_jarvis[2]})"))
    fp_ok = js_silence < THRESHOLDS["jarvis"]
    checks.append(("무음 FP < jarvis thr", fp_ok, f"{js_silence:.4f}"))

    # stop→jarvis cross 검증 (멈춰 발화에서 jarvis 트리거)
    stop_to_wake = 0
    stop_to_wake_n = 0
    for s in summary:
        if s[0] == "멈춰":
            stop_to_wake_n += s[2]
            stop_to_wake += sum(1 for r in s[6] if float(r[4]) >= THRESHOLDS["jarvis"])
    checks.append(("stop→jarvis cross-trigger 0", stop_to_wake == 0,
                   f"{stop_to_wake}/{stop_to_wake_n}"))

    checks.append(("자비스→stop cross-trigger 0", cross_total == 0,
                   f"{cross_total}/{cross_n}"))

    if pass_stop:
        ok = pass_stop[4] >= PASS_RATE
        checks.append(("멈춰 1m ≥ 80%", ok, f"{pass_stop[4]:.0f}%"))
    if pass_stop_30:
        ok = pass_stop_30[4] >= PASS_RATE
        checks.append(("멈춰 30cm ≥ 80%", ok, f"{pass_stop_30[4]:.0f}%"))

    all_pass = all(c[1] for c in checks)
    for label, ok, val in checks:
        mark = "✅" if ok else "❌"
        print(f"  {mark} {label:<32} {val}")

    print()
    if all_pass:
        print("  ★ 합격: Phase 5 MR 작성 진행")
    else:
        print("  ★ 미달: 결정 트리에 따라 추가 픽스 필요")
        print("    - jarvis 1m < 80% → 게인 5→6 또는 threshold 0.6→0.4")
        print("    - stop→jarvis cross > 0 → KeywordRouter 통합 백로그 P1 격상")

    # MD 작성
    write_summary_md(MD_PATH, summary, js_silence, ss_silence, rms_silence,
                     stop_to_wake, stop_to_wake_n, cross_total, cross_n, all_pass, checks)

    print(f"\n[저장 완료]")
    print(f"  CSV: {CSV_PATH}")
    print(f"  MD:  {MD_PATH}")
    print()
    print("→ Claude Code 세션에서 결과 분석 + Phase 5 (MR) 결정.")
    return 0


def write_summary_md(path, summary, js_silence, ss_silence, rms_silence,
                     stop_to_wake, stop_to_wake_n, cross_total, cross_n,
                     all_pass, checks) -> None:
    lines = []
    lines.append("# S14P31D101-312 Phase 4 검증 결과")
    lines.append("")
    lines.append(f"- 운영 THRESHOLDS: jarvis={THRESHOLDS['jarvis']} / stop={THRESHOLDS['stop']}")
    lines.append(f"- ALSA gain: {get_alsa_gain()}  (Phase 1: 2/7 -9dB)")
    lines.append(f"- 변경: A 게인 영구화 + E-2 inline cross-suppression 적용 후")
    lines.append(f"- 자비스 N=10, 멈춰 N=5, 무음 1회")
    lines.append("")

    lines.append("## 합격 기준 평가")
    lines.append("")
    lines.append("| 항목 | 결과 | 판정 |")
    lines.append("|---|---|---|")
    for label, ok, val in checks:
        mark = "✅" if ok else "❌"
        lines.append(f"| {label} | {val} | {mark} |")
    lines.append("")
    lines.append(f"**최종**: {'✅ 합격 — Phase 5 진행' if all_pass else '❌ 미달 — 추가 픽스'}")
    lines.append("")

    lines.append("## 무음 FP 회귀")
    lines.append("")
    lines.append("| 항목 | Phase 1 | Phase 4 | 회귀 |")
    lines.append("|---|---|---|---|")
    lines.append(f"| jarvis max | 0.0018 | {js_silence:.4f} | "
                 f"{'✅ 안전' if js_silence < THRESHOLDS['jarvis'] else '❌ FP'} |")
    lines.append(f"| stop max | 0.0006 | {ss_silence:.4f} | "
                 f"{'✅ 안전' if ss_silence < THRESHOLDS['stop'] else '❌ FP'} |")
    lines.append(f"| RMS dBFS | -50.28 | {rms_silence:.2f} | - |")
    lines.append("")

    lines.append("## 거리별 인식률")
    lines.append("")
    lines.append("| 키워드 | 거리 | 시도 | OK | 인식률 | jarvis→stop cross |")
    lines.append("|---|---|---|---|---|---|")
    for kw, dist_cm, n, ok, rate, cross, _ in summary:
        cross_disp = f"{cross}/{n}" if kw == "자비스" else "-"
        lines.append(f"| {kw} | {dist_cm}cm | {n} | {ok} | {rate:.0f}% | {cross_disp} |")
    lines.append("")

    lines.append("## stop→jarvis cross-trigger (E-2 효과 검증)")
    lines.append("")
    lines.append(f"- Phase 1: 2/10")
    lines.append(f"- Phase 4: {stop_to_wake}/{stop_to_wake_n}")
    if stop_to_wake == 0:
        lines.append(f"- **판정**: ✅ E-2 inline suppression 효과 — 같은 청크 동시 트리거 차단 성공")
    else:
        lines.append(f"- **판정**: ⚠ 잔존 cross-trigger 발생. 시간차 cross-trigger 가능성")
        lines.append(f"  → KeywordRouter 운영 통합 백로그(결정 4) P1 격상 권고")
    lines.append("")

    lines.append("## 자비스 미스 score 분포 (게인 효과 판정)")
    lines.append("")
    lines.append("| 거리 | DEAD(0~0.05) | WEAK(0.05~0.30) | BORDERLINE(0.30~0.55) | NEAR(0.55~thr) |")
    lines.append("|---|---|---|---|---|")
    for kw, dist_cm, n, ok, rate, cross, sub in summary:
        if kw != "자비스":
            continue
        cats = {"DEAD": 0, "WEAK": 0, "BORDERLINE": 0, "NEAR": 0}
        for r in sub:
            c = r[10]
            if c in cats:
                cats[c] += 1
        lines.append(f"| {dist_cm}cm | {cats['DEAD']} | {cats['WEAK']} | "
                     f"{cats['BORDERLINE']} | {cats['NEAR']} |")
    lines.append("")
    lines.append("**판정 가이드**:")
    lines.append("- DEAD가 줄지 않음 → 게인 무효, 데이터 재수집 트랙(결정 5) P0 격상")
    lines.append("- DEAD → BORDERLINE/NEAR로 시프트 → threshold 인하 추가 픽스 가능")
    lines.append("- 미스 자체가 줄어듦 → A 효과 입증, 합격 시 시연 진행")
    lines.append("")

    lines.append("## 시도별 raw score")
    lines.append("")
    lines.append("`tasks/312_phase4_validation.csv` 참고.")
    lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
