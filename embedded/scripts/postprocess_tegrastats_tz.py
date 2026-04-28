#!/usr/bin/env python3
"""S14P31D101-297 경로 1 — tegrastats timezone 버그 후처리 보정.

발견 경위 (2026-04-29 T3 dry-run 분석):
    bench_kv_cache.py 1차 측정 결과(`kv_cache_bench_20260429_002517.json`)에서
    `tegrastats_total_samples=2274` 정상이나 모든 윈도가 `samples=0`인 모순 발견.
    원인은 측정 스크립트의 `_parse_tegrastats()`가 tegrastats 로그의 LOCAL time
    timestamp(예: `04-29-2026 00:25:17`)를 `tzinfo=timezone.utc`로 강제 선언해
    `.timestamp()` 환산 시 KST 환경에서 9시간 오프셋이 발생, 측정 윈도(`time.time()`,
    UTC epoch) 와 매칭 실패.

Bug 패턴:
    >>> # 잘못된 코드
    >>> wall_ts = datetime.strptime(s, "%m-%d-%Y %H:%M:%S")\
    ...     .replace(tzinfo=timezone.utc).timestamp()
    >>> # naive datetime을 "UTC다"라고 강제 → KST 환경에서 9h 오프셋

    >>> # 올바른 코드 (본 스크립트 채택)
    >>> naive = datetime.strptime(s, "%m-%d-%Y %H:%M:%S")
    >>> wall_ts = time.mktime(naive.timetuple())   # LOCAL → UTC epoch

영향 범위 (회복 가능):
    - idle_window.tegrastats_summary
    - scenarios.*.tegrastats_window
    - scenarios.*.unload_window.tegrastats_summary
    - baseline_idle_mb / baseline_idle_std_mb / baseline_verdict
    - scenarios.*.verdict (재계산 결과 a2가 MARGINAL → FAIL 격상됨)

영향받지 않은 필드 (raw 무결성 보존):
    - 호출 메타데이터(prompt_eval_count, eval_count, *_duration*, wall_*, t_*_mono)
    - 시나리오 윈도 boundary timestamps
    - raw tegrastats 로그 자체

사용 예:
    python embedded/scripts/postprocess_tegrastats_tz.py \\
        --input embedded/results/kv_cache_bench_20260429_002517.json \\
        --output embedded/results/kv_cache_bench_20260429_002517_fixed.json

스크립트 fix 패치 (본 스크립트와 별도):
    embedded/scripts/bench_kv_cache.py `_parse_tegrastats()` 에 동일 수정 적용 완료.
    다음 측정부터는 raw JSON 자체가 정상.

본 스크립트는 buggy 1차 측정 데이터의 일회성 보정 및 timezone fix 패치 이전 데이터의
재현 가능 보정 도구. 향후 bench_kv_cache.py 정상 동작 시 불필요.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import time as _time
from datetime import datetime, timezone
from pathlib import Path

# 합격 기준 (bench_kv_cache.py 동기 — 변경 시 양쪽 같이 수정)
PASS_RAM_PEAK_MB_MAX = 6500
PASS_UNLOAD_BASELINE_DELTA_MB_MAX = 200
BASELINE_STD_MARGINAL_MB = 50

# tegrastats 정규식 (JetPack 6.2)
_TS_TIME_RE = re.compile(r"^(\d{2}-\d{2}-\d{4} \d{2}:\d{2}:\d{2})")
_TS_RAM_RE = re.compile(r"RAM\s+(\d+)/(\d+)MB")
_TS_SWAP_RE = re.compile(r"SWAP\s+(\d+)/(\d+)MB")
_TS_GR3D_RE = re.compile(r"GR3D_FREQ\s+(\d+)%")
_TS_TJ_RE = re.compile(r"tj@(\d+(?:\.\d+)?)C")


def parse_tegrastats_local(log_path: Path) -> list[dict]:
    """tegrastats LOCAL time → UTC epoch 변환하여 파싱."""
    samples: list[dict] = []
    if not log_path.exists():
        return samples
    for line in log_path.read_text(errors="replace").splitlines():
        m = _TS_TIME_RE.match(line)
        if not m:
            continue
        try:
            naive = datetime.strptime(m.group(1), "%m-%d-%Y %H:%M:%S")
            wall_ts = _time.mktime(naive.timetuple())
        except ValueError:
            continue
        ram = _TS_RAM_RE.search(line)
        swap = _TS_SWAP_RE.search(line)
        gr3d = _TS_GR3D_RE.search(line)
        tj = _TS_TJ_RE.search(line)
        samples.append({
            "wall_ts": wall_ts,
            "ram_used_mb": int(ram.group(1)) if ram else None,
            "ram_total_mb": int(ram.group(2)) if ram else None,
            "swap_used_mb": int(swap.group(1)) if swap else None,
            "gr3d_pct": int(gr3d.group(1)) if gr3d else None,
            "tj_c": float(tj.group(1)) if tj else None,
        })
    return samples


def slice_window(samples: list[dict], wall_start: float, wall_end: float) -> list[dict]:
    return [s for s in samples if wall_start <= s["wall_ts"] <= wall_end]


def summarize(samples: list[dict]) -> dict:
    if not samples:
        return {"samples": 0}
    rams = [s["ram_used_mb"] for s in samples if s["ram_used_mb"] is not None]
    gr3ds = [s["gr3d_pct"] for s in samples if s["gr3d_pct"] is not None]
    swaps = [s["swap_used_mb"] for s in samples if s["swap_used_mb"] is not None]
    tjs = [s["tj_c"] for s in samples if s["tj_c"] is not None]
    return {
        "samples": len(samples),
        "ram_used_peak_mb": max(rams) if rams else None,
        "ram_used_min_mb": min(rams) if rams else None,
        "ram_used_avg_mb": round(statistics.mean(rams)) if rams else None,
        "ram_used_std_mb": round(statistics.pstdev(rams), 1) if len(rams) > 1 else 0.0,
        "gr3d_peak_pct": max(gr3ds) if gr3ds else None,
        "gr3d_avg_pct": round(statistics.mean(gr3ds)) if gr3ds else None,
        "swap_peak_mb": max(swaps) if swaps else None,
        "tj_peak_c": max(tjs) if tjs else None,
    }


def verdict(scen: dict, baseline_idle_mb, baseline_idle_std_mb) -> str:
    teg = scen.get("tegrastats_window") or {}
    peak = teg.get("ram_used_peak_mb")
    unload_summary = (scen.get("unload_window") or {}).get("tegrastats_summary") or {}
    unload_avg = unload_summary.get("ram_used_avg_mb")
    flags: list[str] = []
    if peak is None:
        flags.append("NO_TEGRASTATS")
    elif peak >= PASS_RAM_PEAK_MB_MAX:
        flags.append(f"RAM_PEAK_FAIL({peak}MB)")
    if baseline_idle_mb is not None and unload_avg is not None:
        if unload_avg > baseline_idle_mb + PASS_UNLOAD_BASELINE_DELTA_MB_MAX:
            flags.append(
                f"UNLOAD_RESIDUAL_FAIL(unload_avg={unload_avg}MB, "
                f"baseline={baseline_idle_mb}MB)"
            )
    if (baseline_idle_std_mb is not None
            and baseline_idle_std_mb > BASELINE_STD_MARGINAL_MB):
        flags.append(f"MARGINAL_BASELINE(std={baseline_idle_std_mb}MB)")
    err_count = sum(1 for c in (scen.get("calls") or []) if c.get("error"))
    if err_count > 0:
        flags.append(f"CALL_ERROR_{err_count}")
    if not flags:
        return "PASS"
    if any(f.startswith(("RAM_PEAK_FAIL", "UNLOAD_RESIDUAL_FAIL")) for f in flags):
        return f"FAIL ({'; '.join(flags)})"
    return f"MARGINAL ({'; '.join(flags)})"


def parse_args():
    p = argparse.ArgumentParser(
        description="tegrastats timezone 버그 후처리 보정",
    )
    p.add_argument("--input", required=True,
                   help="원본 bench JSON (timezone bug 적용 상태)")
    p.add_argument("--output", required=True,
                   help="보정된 _fixed.json 저장 경로")
    p.add_argument("--tegrastats-log", default=None,
                   help="raw tegrastats 로그 (생략 시 input의 meta.tegrastats_log 사용)")
    return p.parse_args()


def main():
    args = parse_args()
    in_path = Path(args.input)
    out_path = Path(args.output)

    d = json.load(in_path.open())

    log_path = Path(args.tegrastats_log) if args.tegrastats_log else Path(
        d["meta"]["tegrastats_log"]
    )
    if not log_path.exists():
        raise SystemExit(f"tegrastats 로그 없음: {log_path}")

    all_samples = parse_tegrastats_local(log_path)

    # idle baseline 재계산
    idle_w = d["idle_window"]
    idle_samples = slice_window(all_samples,
                                idle_w["wall_start"], idle_w["wall_end"])
    idle_summary = summarize(idle_samples)
    idle_w["tegrastats_summary"] = idle_summary
    baseline_idle_mb = idle_summary.get("ram_used_avg_mb")
    baseline_idle_std_mb = idle_summary.get("ram_used_std_mb")
    d["baseline_idle_mb"] = baseline_idle_mb
    d["baseline_idle_std_mb"] = baseline_idle_std_mb
    d["baseline_verdict"] = (
        "MARGINAL_BASELINE"
        if (baseline_idle_std_mb is not None
            and baseline_idle_std_mb > BASELINE_STD_MARGINAL_MB)
        else "RELIABLE"
    )

    # 시나리오 윈도 재계산
    for sid, scen in d["scenarios"].items():
        scen_samples = slice_window(all_samples,
                                    scen["wall_start"], scen["wall_end"])
        scen["tegrastats_window"] = summarize(scen_samples)
        unload = scen.get("unload_window") or {}
        unload_samples = slice_window(all_samples,
                                      unload.get("wall_start", 0),
                                      unload.get("wall_end", 0))
        unload["tegrastats_summary"] = summarize(unload_samples)
        scen["unload_window"] = unload

    # verdict 재산출
    for sid, scen in d["scenarios"].items():
        scen["verdict"] = verdict(scen, baseline_idle_mb, baseline_idle_std_mb)

    # 메타: _postprocess 필드 (보강 2)
    d["meta"]["tegrastats_total_samples"] = len(all_samples)
    d["meta"]["_postprocess"] = {
        "script": "embedded/scripts/postprocess_tegrastats_tz.py",
        "applied_at": datetime.now(timezone.utc).isoformat(),
        "source": str(in_path),
        "tegrastats_log": str(log_path),
        "fixes": [
            "tegrastats wall-clock timezone: UTC 강제 → LOCAL→UTC epoch 변환 (mktime)",
            "idle_window.tegrastats_summary 재계산",
            "scenarios.*.tegrastats_window 재계산 (4 시나리오)",
            "scenarios.*.unload_window.tegrastats_summary 재계산 (4 시나리오)",
            "baseline_idle_mb / baseline_idle_std_mb / baseline_verdict 재산출",
            "scenarios.*.verdict 재산출 (a2: MARGINAL → FAIL 격상 등)",
        ],
        "raw_data_integrity": (
            "호출 메타데이터, 시나리오 윈도 boundary timestamps, "
            "raw tegrastats log 모두 영향받지 않음 (100% 재현 가능)"
        ),
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    print(f"[postprocess] saved: {out_path}")
    print(f"[postprocess] tegrastats samples: {len(all_samples)}")
    print(f"[postprocess] baseline: avg={baseline_idle_mb}MB ± std={baseline_idle_std_mb}")
    print(f"[postprocess] baseline_verdict: {d['baseline_verdict']}")
    for sid, scen in d["scenarios"].items():
        print(f"[postprocess] {sid} verdict: {scen.get('verdict')}")


if __name__ == "__main__":
    main()
