"""S14P31D101-312 Phase 4 재측정 — E-2 cross-suppression 운영 시뮬.

본 Phase 4 측정(measure_312_phase4.py)은 detector.predict() raw score만
기록. E-2(voice_pipeline.py inline)는 운영에서만 작동 → 본 측정 결과
stop→jarvis 4/10는 raw level. 운영 영향은 별도 시뮬 필요.

본 스크립트는 발화 캡처를 청크 단위로 운영 흐름과 동일하게 시뮬:
    1. 청크별 detector.predict (운영 cooldown jarvis=1.5s, stop=0.0 적용)
    2. 청크별 E-2 적용 (같은 청크에 stop+jarvis 동시 트리거 시 jarvis 제거)
    3. E-2 적용 vs 미적용 트리거 카운트 비교
    4. raw 동시 청크 수 (jarvis ≥ 0.6 AND stop ≥ 0.85) 별도 기록
       → 같은 청크 cross 케이스 vs 시간차 케이스 분기 판정

측정 항목 (멈춰만, 자비스는 본 Phase 4 결과 사용):
    1. 멈춰 @ 1m × 5
    2. 멈춠 @ 30cm × 5

분기 (스크립트 자동 판정):
    A. E-2 후 jarvis trig 0/10 + 동시 청크 N>0
       → 같은 청크 cross 차단 검증 OK → Phase 5 MR
    B. E-2 후 0/10 + 동시 청크 0
       → 시간차도 같은 청크도 아님(애초에 운영 흐름에서 cross 안 일어남)
       → Phase 5 MR (현 상태로 안전)
    C. E-2 후 N>0
       → 시간차 cross 잔존 → 결정 4 P1 격상 권고

산출물:
    tasks/312_phase4_recheck.csv
    tasks/312_phase4_recheck.md (분기 자동 판정 + Phase 5 권고)
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from voice.detector import MultiWakeWordDetector, _find_jabra_device

from scripts.measure_312_phase1 import (
    KEYWORD_MODELS,
    THRESHOLDS,
    SAMPLE_RATE,
    CHUNK_SAMPLES,
    COUNTDOWN_BEFORE_SPEAK,
    CAPTURE_SEC_PER_TRIAL,
    capture_chunks,
    rms_dbfs_from_chunks,
    countdown,
    get_alsa_gain,
)

# 운영 cooldown (main.py와 동일)
COOLDOWNS = {"jarvis": 1.5, "stop": 0.0}

# 멈춰 발화만 — 자비스는 본 Phase 4 결과(80%)를 그대로 사용
TRIALS = [
    ("멈춤", 100, 5),
    ("멈춤", 30, 5),
]

THIS_FILE = Path(__file__).resolve()
EMBEDDED_DIR = THIS_FILE.parent.parent
REPO_ROOT = EMBEDDED_DIR.parent
CSV_PATH = REPO_ROOT / "tasks" / "312_phase4_recheck.csv"
MD_PATH = REPO_ROOT / "tasks" / "312_phase4_recheck.md"

CHUNK_SEC = CHUNK_SAMPLES / SAMPLE_RATE  # 0.08s


def simulate_operating_flow(
    chunks: list[np.ndarray],
    detector: MultiWakeWordDetector,
    apply_e2: bool,
) -> tuple[list[tuple[float, str, float]], int]:
    """운영 흐름 청크 단위 시뮬.

    detector.predict()로 raw score 한 번만 계산하고, threshold/cooldown/E-2를
    수동 적용 (detector.check_triggers는 내부 state를 변경하므로 직접 사용 안 함).

    cooldown은 청크 가상시간 (i * CHUNK_SEC) 기준. 운영의 time.time()과 동일 의미.
    last_trigger는 threshold 통과 시점에 갱신 (E-2로 트리거 출력이 차단되어도 갱신).
    이는 voice_pipeline.py의 흐름과 일치 (detector level cooldown은 E-2와 무관).

    Returns:
        triggers: [(chunk_time_sec, keyword, score), ...]
        simultaneous_chunks: jarvis ≥ 0.6 AND stop ≥ 0.85 raw 동시 충족 청크 수
    """
    last_trigger = {kw: -1e9 for kw in KEYWORD_MODELS}
    triggers: list[tuple[float, str, float]] = []
    simul = 0

    for i, chunk in enumerate(chunks):
        if chunk.size != CHUNK_SAMPLES:
            continue
        scores = detector.predict(chunk)
        t = i * CHUNK_SEC

        # raw 동시 청크 카운트
        if (scores["jarvis"] >= THRESHOLDS["jarvis"]
                and scores["stop"] >= THRESHOLDS["stop"]):
            simul += 1

        # threshold + cooldown 통과 키워드 추출 (운영 detector.check_triggers 동일)
        passed: list[tuple[str, float]] = []
        for kw, sc in scores.items():
            if sc < THRESHOLDS[kw]:
                continue
            if t - last_trigger[kw] <= COOLDOWNS[kw]:
                continue
            last_trigger[kw] = t  # E-2와 무관하게 detector level에서 cooldown 적용
            passed.append((kw, sc))

        # E-2 inline cross-suppression
        if apply_e2 and any(kw == "stop" for kw, _ in passed):
            passed = [(kw, sc) for kw, sc in passed if kw == "stop"]

        for kw, sc in passed:
            triggers.append((t, kw, sc))

    return triggers, simul


def main() -> int:
    print("=" * 72)
    print("  S14P31D101-312 Phase 4 재측정 (E-2 운영 시뮬)")
    print("=" * 72)
    print(f"  CSV: {CSV_PATH}")
    print(f"  MD:  {MD_PATH}")
    print(f"  THRESHOLDS: jarvis={THRESHOLDS['jarvis']} / stop={THRESHOLDS['stop']}")
    print(f"  COOLDOWNS:  jarvis={COOLDOWNS['jarvis']}s / stop={COOLDOWNS['stop']}s (운영값)")
    print(f"  ALSA gain:  {get_alsa_gain()}")
    print(f"  측정: 멈춤 1m × 5 + 멈춤 30cm × 5  (자비스는 본 Phase 4 결과 사용)")
    print()

    print("[detector 로딩]")
    t0 = time.time()
    detector = MultiWakeWordDetector(
        keyword_models=KEYWORD_MODELS,
        thresholds=THRESHOLDS,
        cooldowns={"jarvis": 0.0, "stop": 0.0},  # 시뮬 시 수동 cooldown 적용하므로 무시
    )
    print(f"  로드 완료 {time.time() - t0:.1f}s")

    device = _find_jabra_device()
    print(f"  마이크: device={device} ({sd.query_devices(device)['name']})\n")

    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "label", "distance_cm", "trial",
            "jarvis_max_raw", "stop_max_raw",
            "simultaneous_chunks",
            "jarvis_trig_no_e2", "stop_trig_no_e2",
            "jarvis_trig_with_e2", "stop_trig_with_e2",
            "rms_dbfs",
        ])

    rows: list[list] = []
    print("=" * 72)
    print("  멈춤 발화 측정 + 운영 시뮬")
    print("=" * 72)

    for kw, dist_cm, n in TRIALS:
        print(f"\n--- '{kw}' @ {dist_cm}cm × {n}회 ---")
        print(f"  마이크에서 {dist_cm}cm 위치, '{kw}' {n}회 발화.")
        input("  >>> 준비되면 Enter: ")

        for trial in range(1, n + 1):
            print(f"\n  [{trial}/{n}] {COUNTDOWN_BEFORE_SPEAK}초 뒤 '{kw}'...")
            countdown(COUNTDOWN_BEFORE_SPEAK)
            print(f"  ★ 발화 ({CAPTURE_SEC_PER_TRIAL:.1f}s 캡처)")

            chunks = capture_chunks(CAPTURE_SEC_PER_TRIAL, device)
            rms_db, _ = rms_dbfs_from_chunks(chunks)

            # raw max scores
            j_max, s_max = 0.0, 0.0
            for c in chunks:
                if c.size == CHUNK_SAMPLES:
                    sc = detector.predict(c)
                    if sc["jarvis"] > j_max:
                        j_max = sc["jarvis"]
                    if sc["stop"] > s_max:
                        s_max = sc["stop"]

            # 운영 시뮬
            no_e2_trigs, simul_chunks = simulate_operating_flow(
                chunks, detector, apply_e2=False
            )
            with_e2_trigs, _ = simulate_operating_flow(
                chunks, detector, apply_e2=True
            )

            no_e2_j = sum(1 for _, k, _ in no_e2_trigs if k == "jarvis")
            no_e2_s = sum(1 for _, k, _ in no_e2_trigs if k == "stop")
            e2_j = sum(1 for _, k, _ in with_e2_trigs if k == "jarvis")
            e2_s = sum(1 for _, k, _ in with_e2_trigs if k == "stop")

            print(f"    raw max: jarvis={j_max:.4f} stop={s_max:.4f}")
            print(f"    raw 동시 청크: {simul_chunks}  (jarvis≥0.6 AND stop≥0.85)")
            print(f"    no E-2 trig: jarvis={no_e2_j} stop={no_e2_s}")
            print(f"    w/  E-2 trig: jarvis={e2_j} stop={e2_s}")

            rows.append([
                kw, dist_cm, trial,
                f"{j_max:.4f}", f"{s_max:.4f}",
                simul_chunks,
                no_e2_j, no_e2_s,
                e2_j, e2_s,
                f"{rms_db:.2f}",
            ])

    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerows(rows)

    # ===== 분기 판정 =====
    no_e2_j_total = sum(r[6] for r in rows)
    e2_j_total = sum(r[8] for r in rows)
    simul_total = sum(r[5] for r in rows)
    blocked = no_e2_j_total - e2_j_total
    n_total = len(rows)

    print()
    print("=" * 72)
    print("  분기 판정")
    print("=" * 72)
    print(f"\n  멈춤 시도 총 {n_total}회")
    print(f"  no E-2 jarvis 트리거 합계:  {no_e2_j_total}")
    print(f"  with E-2 jarvis 트리거 합계: {e2_j_total}")
    print(f"  E-2 차단 효과:              {blocked} (no_e2 - e2)")
    print(f"  raw 동시 청크 수 합계:       {simul_total}")

    if e2_j_total == 0:
        if simul_total > 0:
            decision = "A"
            decision_text = (
                f"같은 청크 동시 트리거 {simul_total}회 → E-2 inline suppression "
                f"이 모두 차단 (jarvis 트리거 {blocked}건 → 0건)"
            )
            phase5 = "✅ Phase 5 MR 진입 가능"
            backlog4 = "결정 4 (KeywordRouter 통합) P2 유지"
        else:
            decision = "B"
            decision_text = (
                "raw 동시 청크 0 — threshold + cooldown 적용 후엔 cross 자체가 "
                "운영 흐름에서 일어나지 않음. E-2 적용 무관하게 안전."
            )
            phase5 = "✅ Phase 5 MR 진입 가능"
            backlog4 = "결정 4 (KeywordRouter 통합) P2 유지"
    else:
        decision = "C"
        decision_text = (
            f"E-2 적용 후에도 jarvis 트리거 {e2_j_total}건 잔존 → "
            f"같은 청크 동시 차단으로는 부족, 시간차 cross-trigger 케이스 존재"
        )
        phase5 = "❌ Phase 5 보류 (Phase 2.5 추가 검토)"
        backlog4 = "결정 4 P1 격상 (KeywordRouter 통합 시연 전 검토 / 시간 한계 시 stop threshold 0.85 → 0.9 임시 인상 옵션)"

    print(f"\n  [분기 {decision}]")
    print(f"  {decision_text}")
    print(f"  → Phase 5: {phase5}")
    print(f"  → 백로그:   {backlog4}")

    write_md(MD_PATH, rows, decision, decision_text, phase5, backlog4,
             no_e2_j_total, e2_j_total, blocked, simul_total)

    print(f"\n[저장 완료]")
    print(f"  CSV: {CSV_PATH}")
    print(f"  MD:  {MD_PATH}")
    print()
    print("→ Claude Code에서 결과 분석 + 분기에 따른 다음 단계.")
    return 0


def write_md(path, rows, decision, decision_text, phase5, backlog4,
             no_e2_total, e2_total, blocked, simul_total) -> None:
    lines = []
    lines.append("# S14P31D101-312 Phase 4 재측정 (E-2 운영 시뮬)")
    lines.append("")
    lines.append("- 측정: 멈춤 1m × 5 + 멈춤 30cm × 5  (자비스는 본 Phase 4 결과 사용)")
    lines.append("- 운영 cooldown 적용 (jarvis 1.5s, stop 0.0s)")
    lines.append("- E-2 시뮬: 청크별 stop 트리거 시 jarvis 제거 (voice_pipeline.py inline 동일 로직)")
    lines.append("- raw 동시 청크: jarvis ≥ 0.6 AND stop ≥ 0.85 동시 충족 청크 수")
    lines.append("")
    lines.append(f"## 분기 판정 — {decision}")
    lines.append("")
    lines.append(f"**{decision_text}**")
    lines.append("")
    lines.append("| 지표 | 값 |")
    lines.append("|---|---|")
    lines.append(f"| no E-2 jarvis 트리거 합계 | {no_e2_total} |")
    lines.append(f"| **with E-2 jarvis 트리거 합계** | **{e2_total}** |")
    lines.append(f"| E-2 차단 효과 | {blocked}건 |")
    lines.append(f"| raw 동시 청크 수 합계 | {simul_total} |")
    lines.append("")
    lines.append("### 후속")
    lines.append("")
    lines.append(f"- **Phase 5**: {phase5}")
    lines.append(f"- **백로그**: {backlog4}")
    lines.append("")

    lines.append("## 시도별 결과")
    lines.append("")
    lines.append("| 거리 | 시도 | jarvis_max | stop_max | 동시 청크 | no E-2 (j/s) | w/ E-2 (j/s) |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in rows:
        kw, dist, trial, jmax, smax, simul, nj, ns, ej, es, _ = r
        lines.append(f"| {dist}cm | {trial} | {jmax} | {smax} | {simul} | {nj}/{ns} | {ej}/{es} |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
