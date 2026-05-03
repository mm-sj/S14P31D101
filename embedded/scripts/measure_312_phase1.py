"""S14P31D101-312 Phase 1 베이스라인 측정 (1호기 wake 결함 진단).

운영 그대로의 환경(ALSA Mic Capture Volume = 현재값, main.py THRESHOLDS) 으로
거리별 인식률 / cross-trigger / 무음 FP 베이스라인을 수집한다.

Baseline measurement at production settings (ALSA gain & main.py thresholds untouched)
to capture distance-wise recognition rate, cross-trigger, silence FP.

사용 / Usage:
    cd embedded
    .venv/bin/python -m scripts.measure_312_phase1

측정 항목 / Items:
    [Phase 1-2 + 항목 7] 무음 5초 (RMS dBFS + jarvis/stop max FP score)
    [Phase 1-3 항목 1~6]
        1. 자비스 @ 10cm × 5
        2. 자비스 @ 30cm × 5
        3. 자비스 @ 50cm × 5
        4. 자비스 @ 1m × 5
        5. 멈춰 @ 1m × 5
        6. 멈춰 @ 30cm × 5

산출물 / Output:
    tasks/312_phase1_baseline.csv  — 시도별 raw (jarvis_score, stop_score, RMS, peak)
    tasks/312_phase1_baseline.md   — 요약 표 (진단/권고는 보고서에서 별도 추가)
"""
from __future__ import annotations

import csv
import sys
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

from voice.detector import MultiWakeWordDetector, _find_jabra_device

# main.py 와 동일 — 운영 기준
# Same as main.py — production reference
KEYWORD_MODELS = {"jarvis": "jarvis_ko.onnx", "stop": "stop_ko.onnx"}
THRESHOLDS = {"jarvis": 0.6, "stop": 0.85}

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280   # 80ms @ 16kHz, openWakeWord 표준
CAPTURE_SEC_PER_TRIAL = 3.0
NOISE_SEC = 5.0
COUNTDOWN_BEFORE_SPEAK = 3

# (label, distance_cm, n_trials)
TRIALS = [
    ("자비스", 10, 5),
    ("자비스", 30, 5),
    ("자비스", 50, 5),
    ("자비스", 100, 5),
    ("멈춰", 100, 5),
    ("멈춰", 30, 5),
]

THIS_FILE = Path(__file__).resolve()
EMBEDDED_DIR = THIS_FILE.parent.parent      # embedded/
REPO_ROOT = EMBEDDED_DIR.parent             # repo
CSV_PATH = REPO_ROOT / "tasks" / "312_phase1_baseline.csv"
MD_PATH = REPO_ROOT / "tasks" / "312_phase1_baseline.md"


# ---------- helpers ----------

def capture_chunks(duration_sec: float, device: int) -> list[np.ndarray]:
    """duration_sec 동안 마이크 캡처, int16 청크 리스트 반환.
    Capture mic for duration_sec, return list of int16 chunks."""
    queue: deque = deque()
    lock = threading.Lock()

    def cb(indata, frames, time_info, status):
        with lock:
            queue.append(indata[:, 0].copy())

    with sd.InputStream(
        device=device,
        channels=1,
        dtype="int16",
        samplerate=SAMPLE_RATE,
        blocksize=CHUNK_SAMPLES,
        callback=cb,
    ):
        time.sleep(duration_sec)
    with lock:
        return list(queue)


def measure_max_score(detector: MultiWakeWordDetector, chunks: list[np.ndarray]) -> dict[str, float]:
    """청크별 detector.predict 적용, 키워드별 max score 반환.
    Run detector.predict on each chunk, return per-keyword max score."""
    max_scores = {kw: 0.0 for kw in detector.keywords}
    for chunk in chunks:
        if chunk.size != CHUNK_SAMPLES:
            continue
        scores = detector.predict(chunk)
        for kw, sc in scores.items():
            if sc > max_scores[kw]:
                max_scores[kw] = sc
    return max_scores


def rms_dbfs_from_chunks(chunks: list[np.ndarray]) -> tuple[float, float]:
    """int16 청크 → (RMS dBFS, Peak dBFS)."""
    if not chunks:
        return float("-inf"), float("-inf")
    audio = np.concatenate(chunks).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(audio ** 2)))
    peak = float(np.max(np.abs(audio)))
    rms_db = 20 * np.log10(rms + 1e-10)
    peak_db = 20 * np.log10(peak + 1e-10)
    return rms_db, peak_db


def countdown(sec: int) -> None:
    for i in range(sec, 0, -1):
        print(f"    {i}...", flush=True)
        time.sleep(1)


def status(score: float, threshold: float) -> str:
    return "OK" if score >= threshold else "MISS"


def get_alsa_gain() -> str:
    """현재 Jabra mic gain 읽기 (보고용)."""
    import subprocess
    try:
        out = subprocess.check_output(
            ["amixer", "-c", "0", "sget", "Mic"],
            stderr=subprocess.DEVNULL, text=True,
        )
        for line in out.splitlines():
            if "Capture" in line and "[" in line:
                return line.strip()
        return "unknown"
    except Exception as e:
        return f"read failed: {e}"


# ---------- main ----------

def main() -> int:
    print("=" * 72)
    print("  S14P31D101-312 Phase 1 베이스라인 측정")
    print("=" * 72)
    print(f"  CSV:        {CSV_PATH}")
    print(f"  MD:         {MD_PATH}")
    print(f"  THRESHOLDS: jarvis={THRESHOLDS['jarvis']} / stop={THRESHOLDS['stop']}  (main.py 운영값)")
    print(f"  ALSA gain:  {get_alsa_gain()}")
    print()

    print("[detector 로딩]")
    t0 = time.time()
    detector = MultiWakeWordDetector(
        keyword_models=KEYWORD_MODELS,
        thresholds=THRESHOLDS,
        cooldowns={"jarvis": 0.0, "stop": 0.0},   # 측정용: cooldown 무시 / measurement: ignore cooldown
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
            "rms_dbfs", "peak_dbfs", "note",
        ])

    rows: list[list] = []

    # ===== Phase 1-2 + 항목 7: 무음 5초 =====
    print("=" * 72)
    print("  [Phase 1-2 + 항목 7] 무음 5초 측정")
    print("=" * 72)
    print(f"  마이크에서 약 1m 떨어진 일반 작업 위치에서, {NOISE_SEC}초간 무발화 유지.")
    print(f"  (시연 환경에 가까운 소음 상태가 좋음)")
    input("  >>> 준비되면 Enter: ")
    print(f"  {COUNTDOWN_BEFORE_SPEAK}초 뒤 시작.")
    countdown(COUNTDOWN_BEFORE_SPEAK)
    print(f"  ★ 측정 중... ({NOISE_SEC:.0f}s)")

    chunks = capture_chunks(NOISE_SEC, device)
    rms_db, peak_db = rms_dbfs_from_chunks(chunks)
    max_scores = measure_max_score(detector, chunks)
    js, ss = max_scores["jarvis"], max_scores["stop"]
    js_st, ss_st = status(js, THRESHOLDS["jarvis"]), status(ss, THRESHOLDS["stop"])

    print(f"\n  RMS dBFS:  {rms_db:.2f}")
    print(f"  Peak dBFS: {peak_db:.2f}")
    print(f"  jarvis max score: {js:.4f}  [{js_st}]   (threshold {THRESHOLDS['jarvis']})")
    print(f"  stop   max score: {ss:.4f}  [{ss_st}]   (threshold {THRESHOLDS['stop']})")

    rows.append([
        "1-2/7", "무음", "", "",
        f"{js:.4f}", f"{ss:.4f}", js_st, ss_st,
        f"{rms_db:.2f}", f"{peak_db:.2f}", "noise baseline",
    ])

    # ===== Phase 1-3 항목 1~6 =====
    print()
    print("=" * 72)
    print("  [Phase 1-3] 거리별 인식률 측정 (항목 1~6)")
    print("=" * 72)

    for kw, dist_cm, n in TRIALS:
        target = "jarvis" if kw == "자비스" else "stop"
        thresh = THRESHOLDS[target]

        print(f"\n--- '{kw}' @ {dist_cm}cm × {n}회  (target={target}, threshold={thresh}) ---")
        print(f"  마이크에서 {dist_cm}cm 떨어진 위치로 이동, '{kw}' 를 {n}회 발화.")
        input("  >>> 준비되면 Enter: ")

        for trial in range(1, n + 1):
            print(f"\n  [{trial}/{n}] {COUNTDOWN_BEFORE_SPEAK}초 뒤 '{kw}' 라고 말하세요...")
            countdown(COUNTDOWN_BEFORE_SPEAK)
            print(f"  ★ 발화 ({CAPTURE_SEC_PER_TRIAL:.1f}s 캡처)")

            chunks = capture_chunks(CAPTURE_SEC_PER_TRIAL, device)
            rms_db, peak_db = rms_dbfs_from_chunks(chunks)
            ms = measure_max_score(detector, chunks)
            js, ss = ms["jarvis"], ms["stop"]
            js_st, ss_st = status(js, THRESHOLDS["jarvis"]), status(ss, THRESHOLDS["stop"])

            target_score = js if target == "jarvis" else ss
            target_st = js_st if target == "jarvis" else ss_st
            print(f"    {target} score={target_score:.4f} [{target_st}]   "
                  f"jarvis={js:.4f}  stop={ss:.4f}   "
                  f"rms={rms_db:.1f}dB peak={peak_db:.1f}dB")

            rows.append([
                "1-3", kw, dist_cm, trial,
                f"{js:.4f}", f"{ss:.4f}", js_st, ss_st,
                f"{rms_db:.2f}", f"{peak_db:.2f}",
                f"target={target}",
            ])

        # 그룹 요약 / per-group summary
        sub = [r for r in rows if r[1] == kw and r[2] == dist_cm]
        ok = sum(1 for r in sub
                 if (float(r[4]) if target == "jarvis" else float(r[5])) >= thresh)
        rate = ok / n * 100
        print(f"\n  >> '{kw}' @ {dist_cm}cm 인식률: {ok}/{n} = {rate:.0f}%")

        if kw == "자비스":
            cross = sum(1 for r in sub if float(r[5]) >= THRESHOLDS["stop"])
            if cross > 0:
                print(f"  >> ⚠ jarvis→stop cross-trigger: {cross}/{n}")

    # CSV 일괄 저장
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerows(rows)

    # ===== 최종 요약 + MD 작성 =====
    print()
    print("=" * 72)
    print("  최종 요약 / Final Summary")
    print("=" * 72)

    # 무음 행 별도 추출
    noise_row = rows[0]
    js_silence = float(noise_row[4])
    ss_silence = float(noise_row[5])
    rms_silence = float(noise_row[8])

    print(f"\n[무음 5초]")
    print(f"  RMS:               {rms_silence:.2f} dBFS")
    print(f"  jarvis FP max:     {js_silence:.4f}  (threshold {THRESHOLDS['jarvis']}) "
          f"{'⚠ FP' if js_silence >= THRESHOLDS['jarvis'] else 'OK'}")
    print(f"  stop FP max:       {ss_silence:.4f}  (threshold {THRESHOLDS['stop']}) "
          f"{'⚠ FP' if ss_silence >= THRESHOLDS['stop'] else 'OK'}")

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
        label = f"'{kw}' @ {dist_cm}cm"
        cross_disp = f"{cross}/{n}" if kw == "자비스" else "-"
        print(f"{label:<22}{n:>6}{ok:>6}{rate:>7.0f}%{cross_disp:>8}")
        summary.append((kw, dist_cm, n, ok, rate, cross, sub))

    # 합격 기준 자동 평가
    print()
    print("[합격 기준 (1m / 80%)]")
    for kw_check in ["자비스", "멈춰"]:
        s = next((x for x in summary if x[0] == kw_check and x[1] == 100), None)
        if s:
            mark = "✅" if s[4] >= 80 else "❌"
            print(f"  {mark} {kw_check} @ 1m: {s[4]:.0f}%  ({s[3]}/{s[2]})")

    # MD 작성 (사실 부분만, 진단/권고는 별도 보고서)
    write_summary_md(MD_PATH, summary, js_silence, ss_silence, rms_silence)

    print(f"\n[저장 완료]")
    print(f"  CSV: {CSV_PATH}")
    print(f"  MD:  {MD_PATH}")
    print()
    print("→ Claude Code 세션으로 돌아가서 위 두 파일 경로 알려주세요.")
    return 0


def write_summary_md(path: Path, summary, js_silence: float, ss_silence: float, rms_silence: float) -> None:
    """요약 표만 작성. 진단/권고는 보고서(312_spike_diagnosis.md)에서 별도."""
    lines = []
    lines.append("# S14P31D101-312 Phase 1 베이스라인 측정 결과")
    lines.append("")
    lines.append(f"- 운영 THRESHOLDS: jarvis={THRESHOLDS['jarvis']} / stop={THRESHOLDS['stop']}")
    lines.append(f"- ALSA gain: {get_alsa_gain()}")
    lines.append(f"- 측정 방식: 운영 detector(`MultiWakeWordDetector`) 직접 호출, 청크별 max score")
    lines.append(f"- 발화당 캡처 시간: {CAPTURE_SEC_PER_TRIAL}s, 무음: {NOISE_SEC}s")
    lines.append("")
    lines.append("## 무음 5초 (FP 베이스라인)")
    lines.append("")
    lines.append("| 항목 | 값 | 판정 |")
    lines.append("|---|---|---|")
    lines.append(f"| RMS dBFS | {rms_silence:.2f} | - |")
    js_judge = "⚠ FP" if js_silence >= THRESHOLDS['jarvis'] else "OK"
    ss_judge = "⚠ FP" if ss_silence >= THRESHOLDS['stop'] else "OK"
    lines.append(f"| jarvis max score | {js_silence:.4f} (thr {THRESHOLDS['jarvis']}) | {js_judge} |")
    lines.append(f"| stop   max score | {ss_silence:.4f} (thr {THRESHOLDS['stop']}) | {ss_judge} |")
    lines.append("")
    lines.append("## 거리별 인식률")
    lines.append("")
    lines.append("| 키워드 | 거리 | 시도 | OK | 인식률 | jarvis→stop cross |")
    lines.append("|---|---|---|---|---|---|")
    for kw, dist_cm, n, ok, rate, cross, _ in summary:
        cross_disp = f"{cross}/{n}" if kw == "자비스" else "-"
        lines.append(f"| {kw} | {dist_cm}cm | {n} | {ok} | {rate:.0f}% | {cross_disp} |")
    lines.append("")
    lines.append("## 시도별 raw score (CSV)")
    lines.append("")
    lines.append("`tasks/312_phase1_baseline.csv` 참고.")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
