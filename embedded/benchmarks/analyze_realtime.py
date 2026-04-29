"""[S14P31D101-301] realtime_bench.py 결과 분석 + 리포트 생성.

가장 최신 cold/warm jsonl 자동 페어링:
    embedded/benchmarks/results/realtime_*_cold.jsonl
    embedded/benchmarks/results/realtime_*_warm.jsonl

워밍업(warmup=true) + 실패(error!=null) 자동 제외.
통계 표 + ASCII 막대 + 자동 결론을 stdout + embedded/docs/bottleneck_analysis_realtime.md 둘 다 출력.
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_RESULTS_DIR = Path(__file__).parent / "results"
DEFAULT_DOC_PATH = Path(__file__).parent.parent / "docs" / "bottleneck_analysis_realtime.md"


# ─────────────────────────────── 로딩 ───────────────────────────────


def load_jsonl(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """첫 줄 meta + 나머지 레코드 분리. meta에 'meta'=True 마커 있으면 메타로 인식."""
    meta: dict[str, Any] = {}
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if obj.get("meta") is True:
                meta = obj
            else:
                records.append(obj)
    return meta, records


def latest_by_mode(results_dir: Path) -> dict[str, Path]:
    """results 디렉토리에서 mode별 가장 최신 파일."""
    out: dict[str, Path] = {}
    if not results_dir.exists():
        return out
    for mode in ("cold", "warm"):
        candidates = sorted(
            results_dir.glob(f"realtime_*_{mode}.jsonl"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            out[mode] = candidates[0]
    return out


# ─────────────────────────────── 통계 ───────────────────────────────


def valid_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """warmup=true, error!=null, skipped_empty=true 제외."""
    return [
        r for r in records
        if not r.get("warmup")
        and not r.get("error")
        and not r.get("skipped_empty")
        and r.get("total_ms") is not None
    ]


def percentile(values: list[float], p: float) -> float:
    """p in [0,100]. statistics.quantiles는 표본이 너무 작으면 실패하므로 직접."""
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def stage_stats(records: list[dict[str, Any]], key: str) -> dict[str, float]:
    vals = [float(r[key]) for r in records if r.get(key) is not None]
    if not vals:
        return {"count": 0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "count": len(vals),
        "p50": percentile(vals, 50),
        "p95": percentile(vals, 95),
        "max": max(vals),
    }


def total_share(records: list[dict[str, Any]]) -> dict[str, float]:
    """단순 평균 비중 (각 stage 평균 / total 평균)."""
    if not records:
        return {"stt": 0.0, "llm": 0.0, "parse": 0.0}
    avg_stt = statistics.mean(float(r["stt_ms"]) for r in records)
    avg_llm = statistics.mean(float(r["llm_ms"]) for r in records)
    avg_parse = statistics.mean(float(r["llm_parse_ms"]) for r in records)
    avg_total = avg_stt + avg_llm + avg_parse
    if avg_total <= 0:
        return {"stt": 0.0, "llm": 0.0, "parse": 0.0}
    return {
        "stt": avg_stt / avg_total * 100,
        "llm": avg_llm / avg_total * 100,
        "parse": avg_parse / avg_total * 100,
    }


# ─────────────────────────────── 시각화/리포트 ───────────────────────────────


def ascii_bar(pct: float, width: int = 20) -> str:
    fill = max(0, min(width, round(pct / 100.0 * width)))
    return "█" * fill + "░" * (width - fill)


def fmt_stats_table(label: str, stats: dict[str, dict[str, float]], share: dict[str, float]) -> str:
    """plain text 통계 표 (md/stdout 공용 — code block 안에 들어감)."""
    lines = [f"[{label}]"]
    lines.append(f"  Stage  | count | p50 (ms)  | p95 (ms)  | max (ms)  | total 비중")
    lines.append(f"  -------+-------+-----------+-----------+-----------+-----------")
    for stage_key, stage_label, share_key in (
        ("stt_ms", "STT", "stt"),
        ("llm_ms", "LLM", "llm"),
        ("llm_parse_ms", "Parse", "parse"),
    ):
        s = stats[stage_key]
        lines.append(
            f"  {stage_label:<6} | {int(s['count']):>5} | "
            f"{s['p50']:>9.1f} | {s['p95']:>9.1f} | {s['max']:>9.1f} | "
            f"{share[share_key]:>6.1f}%"
        )
    return "\n".join(lines)


def fmt_bars(label: str, share: dict[str, float]) -> str:
    return (
        f"[{label}]\n"
        f"  STT   {ascii_bar(share['stt'])}  {share['stt']:>5.1f}%\n"
        f"  LLM   {ascii_bar(share['llm'])}  {share['llm']:>5.1f}%\n"
        f"  Parse {ascii_bar(share['parse'])}  {share['parse']:>5.1f}%"
    )


# ─────────────────────────────── 결론 분기 ───────────────────────────────


def decide_conclusion(
    cold_stats: dict[str, dict[str, float]] | None,
    warm_stats: dict[str, dict[str, float]] | None,
) -> tuple[str, list[str]]:
    """plan §3.3 분기 규칙.

    Returns (한 줄 결론, 보조 권고 리스트)
    """
    notes: list[str] = []

    # warm이 있으면 warm 기준으로 STT vs LLM 추론 비교 (cold는 로딩 포함)
    base = warm_stats or cold_stats
    if not base:
        return "데이터 부족 — 결론 도출 불가", []

    stt_p50 = base["stt_ms"]["p50"]
    llm_p50 = base["llm_ms"]["p50"]

    if stt_p50 >= llm_p50 * 1.5:
        primary = f"STT 티켓 우선 권장 (STT p50 {stt_p50:.0f}ms ≥ LLM(warm) p50 {llm_p50:.0f}ms × 1.5)"
    elif llm_p50 >= stt_p50 * 1.5:
        primary = f"LLM 추론 자체 개선 우선 권장 (LLM(warm) p50 {llm_p50:.0f}ms ≥ STT p50 {stt_p50:.0f}ms × 1.5) — 모델 교체/경량화/양자화"
    else:
        primary = f"둘 다 개선 필요 (STT p50 {stt_p50:.0f}ms / LLM(warm) p50 {llm_p50:.0f}ms 비율 1.5 미만)"

    # 로딩 오버헤드 분리
    if cold_stats and warm_stats:
        cold_llm_p50 = cold_stats["llm_ms"]["p50"]
        warm_llm_p50 = warm_stats["llm_ms"]["p50"]
        gap = cold_llm_p50 - warm_llm_p50
        if cold_llm_p50 > 0:
            gap_ratio = gap / cold_llm_p50 * 100
            notes.append(
                f"cold {cold_llm_p50/1000:.1f}s, warm {warm_llm_p50/1000:.1f}s → 격차 {gap/1000:.1f}s "
                f"({gap_ratio:.0f}%가 로딩 오버헤드)"
            )
            if gap >= 5000:
                notes.append(
                    "→ 로딩 오버헤드 우선 권장: KEEP_ALIVE/캐싱 전략 (예: ollama keep_alive 조정, GPU 시분할)"
                )
    elif cold_stats and not warm_stats:
        notes.append("warm 모드 측정 없음 — 로딩 오버헤드 분리 불가. --llm-warm 모드 추가 측정 권장.")

    return primary, notes


# ─────────────────────────────── 라벨 표 ───────────────────────────────


def fmt_label_table(records: list[dict[str, Any]]) -> str:
    """라벨 vs STT 결과 일치 감각 잡기."""
    if not records:
        return "(라벨 데이터 없음)"
    lines = ["| # | 라벨 | STT 결과 | 일치 |", "|---|---|---|---|"]
    for r in records:
        label = r.get("label") or ""
        stt_text = r.get("stt_text") or ""
        match = "○" if label and label.strip() == stt_text.strip() else ("·" if not label else "✗")
        lines.append(f"| {r.get('cycle')} | {label} | {stt_text} | {match} |")
    return "\n".join(lines)


# ─────────────────────────────── 리포트 빌드 ───────────────────────────────


def build_report(
    cold_path: Path | None, warm_path: Path | None,
) -> tuple[str, str]:
    """(stdout 출력용 텍스트, md 파일용 텍스트) 둘 다 반환."""
    sections_stdout: list[str] = []
    sections_md: list[str] = []

    sections_stdout.append("=" * 64)
    sections_stdout.append("S14P31D101-301 음성 파이프라인 e2e 병목 분석")
    sections_stdout.append("=" * 64)

    sections_md.append("# S14P31D101-301 음성 파이프라인 e2e 병목 분석")
    sections_md.append("")
    sections_md.append(f"> 생성: {datetime.now().isoformat(timespec='seconds')}")
    sections_md.append("")

    # 환경
    cold_meta, cold_records, cold_valid = {}, [], []
    warm_meta, warm_records, warm_valid = {}, [], []

    if cold_path:
        cold_meta, cold_records = load_jsonl(cold_path)
        cold_valid = valid_records(cold_records)
    if warm_path:
        warm_meta, warm_records = load_jsonl(warm_path)
        warm_valid = valid_records(warm_records)

    primary_meta = warm_meta or cold_meta
    sections_md.append("## 환경")
    sections_md.append("")
    if primary_meta:
        sections_md.append("```")
        sections_md.append(f"ticket      : {primary_meta.get('ticket')}")
        sections_md.append(f"started_at  : {primary_meta.get('started_at')}")
        sections_md.append(f"host        : {primary_meta.get('host')}")
        sections_md.append(f"model       : {primary_meta.get('model')}")
        sections_md.append(f"stt         : {primary_meta.get('stt')}")
        sections_md.append(f"prompt_hash : {primary_meta.get('prompt_hash')}")
        sections_md.append(f"git_commit  : {primary_meta.get('git_commit')}")
        sections_md.append("```")
    else:
        sections_md.append("(메타 정보 없음)")
    sections_md.append("")

    # 표본 수
    sections_md.append("## 표본 수")
    sections_md.append("")
    sections_md.append(f"- cold(KEEP_ALIVE=0): 총 {len(cold_records)} 사이클 / 유효 {len(cold_valid)} (워밍업·실패·빈발화 제외)")
    sections_md.append(f"- warm(--llm-warm)  : 총 {len(warm_records)} 사이클 / 유효 {len(warm_valid)}")
    sections_md.append("")

    # 통계
    cold_stats = warm_stats = None
    cold_share = warm_share = None
    if cold_valid:
        cold_stats = {
            "stt_ms": stage_stats(cold_valid, "stt_ms"),
            "llm_ms": stage_stats(cold_valid, "llm_ms"),
            "llm_parse_ms": stage_stats(cold_valid, "llm_parse_ms"),
        }
        cold_share = total_share(cold_valid)
    if warm_valid:
        warm_stats = {
            "stt_ms": stage_stats(warm_valid, "stt_ms"),
            "llm_ms": stage_stats(warm_valid, "llm_ms"),
            "llm_parse_ms": stage_stats(warm_valid, "llm_parse_ms"),
        }
        warm_share = total_share(warm_valid)

    sections_md.append("## 통계")
    sections_md.append("")
    sections_md.append("```")
    if cold_stats and cold_share:
        sections_md.append(fmt_stats_table("COLD (KEEP_ALIVE=0, 운영 실태)", cold_stats, cold_share))
    if warm_stats and warm_share:
        if cold_stats:
            sections_md.append("")
        sections_md.append(fmt_stats_table("WARM (keep_alive=5m, 순수 추론)", warm_stats, warm_share))
    if not cold_stats and not warm_stats:
        sections_md.append("(유효 표본 0)")
    sections_md.append("```")
    sections_md.append("")

    # ASCII 막대
    sections_md.append("## 비중 시각화")
    sections_md.append("")
    sections_md.append("```")
    if cold_share:
        sections_md.append(fmt_bars("COLD", cold_share))
    if warm_share:
        if cold_share:
            sections_md.append("")
        sections_md.append(fmt_bars("WARM", warm_share))
    sections_md.append("```")
    sections_md.append("")

    # 로딩 오버헤드 + 결론
    primary, notes = decide_conclusion(cold_stats, warm_stats)
    sections_md.append("## 로딩 오버헤드 분리 + 결론")
    sections_md.append("")
    for n in notes:
        sections_md.append(f"- {n}")
    sections_md.append("")
    sections_md.append(f"**결론**: {primary}")
    sections_md.append("")

    # 라벨 표
    sections_md.append("## 라벨 vs STT 결과 (감각 잡기용)")
    sections_md.append("")
    if cold_valid:
        sections_md.append("### cold")
        sections_md.append("")
        sections_md.append(fmt_label_table(cold_valid))
        sections_md.append("")
    if warm_valid:
        sections_md.append("### warm")
        sections_md.append("")
        sections_md.append(fmt_label_table(warm_valid))
        sections_md.append("")

    # 출처 파일
    sections_md.append("## 출처")
    sections_md.append("")
    if cold_path:
        sections_md.append(f"- cold: `{cold_path}`")
    if warm_path:
        sections_md.append(f"- warm: `{warm_path}`")
    sections_md.append("")

    md_text = "\n".join(sections_md)

    # stdout — md 그대로 출력 (마크다운이지만 가독성 OK)
    sections_stdout.append("")
    sections_stdout.append(md_text)
    stdout_text = "\n".join(sections_stdout)

    return stdout_text, md_text


# ─────────────────────────────── main ───────────────────────────────


def main() -> int:
    p = argparse.ArgumentParser(description="S14P31D101-301 realtime bench analyzer")
    p.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    p.add_argument("--cold", type=Path, default=None, help="cold jsonl 명시 (생략 시 최신 자동)")
    p.add_argument("--warm", type=Path, default=None, help="warm jsonl 명시 (생략 시 최신 자동)")
    p.add_argument("--doc-path", type=Path, default=DEFAULT_DOC_PATH,
                   help="md 출력 경로 (기본: embedded/docs/bottleneck_analysis_realtime.md)")
    args = p.parse_args()

    cold_path = args.cold
    warm_path = args.warm
    if cold_path is None or warm_path is None:
        latest = latest_by_mode(args.results_dir)
        if cold_path is None:
            cold_path = latest.get("cold")
        if warm_path is None:
            warm_path = latest.get("warm")

    if not cold_path and not warm_path:
        print(f"[error] {args.results_dir} 에 realtime_*_cold.jsonl / *_warm.jsonl 없음")
        return 1

    stdout_text, md_text = build_report(cold_path, warm_path)
    print(stdout_text)

    args.doc_path.parent.mkdir(parents=True, exist_ok=True)
    args.doc_path.write_text(md_text, encoding="utf-8")
    print(f"\n[saved] {args.doc_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
