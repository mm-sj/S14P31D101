"""수집된 posture_*.csv들을 사용자/자세별로 집계해 임계값 튜닝용 통계 출력.

사용법
------
# 현재 디렉터리에서 posture_*.csv 전부 읽음 (자동 trim 15프레임)
python analyze_posture.py

# 디렉터리 지정
python analyze_posture.py --csv-dir ../data

# trim 프레임 수 변경
python analyze_posture.py --trim-head 10 --trim-tail 15

설치 필요 패키지 없음 (Python 내장 csv, statistics 모듈만 사용).
"""

from __future__ import annotations

import argparse
import csv
import glob
import os
import statistics
from collections import defaultdict


def _to_float(s: str) -> float | None:
    if s == "" or s is None:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv-dir", default=".",
                        help="posture_*.csv 파일 위치 (기본: 현재 디렉터리)")
    parser.add_argument("--trim-head", type=int, default=10,
                        help="각 라벨 그룹 앞에서 버릴 프레임 수 (자세 설정 시간)")
    parser.add_argument("--trim-tail", type=int, default=15,
                        help="각 라벨 그룹 뒤에서 버릴 프레임 수 (전환 오염 방지)")
    parser.add_argument("--per-user", action="store_true",
                        help="사용자별로 따로 분포/임계값 산출 (개인차 진단용)")
    args = parser.parse_args()

    paths = sorted(glob.glob(os.path.join(args.csv_dir, "posture_*.csv")))
    if not paths:
        print(f"CSV 없음: {args.csv_dir}/posture_*.csv")
        return

    print(f"읽을 파일 {len(paths)}개:")
    for p in paths:
        print(f"  - {p}")
    print()

    # (user, pose_label) 키로 행 수집
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                user = row.get("user", "unknown")
                label = row.get("pose_label", "")
                if not label:
                    continue  # unlabeled 제외
                groups[(user, label)].append(row)

    if not groups:
        print("라벨된 행이 없음. --save 옵션 + 숫자 키로 라벨링 후 다시 수집하세요.")
        return

    # 집계 + 출력
    header = (
        f"{'user':<12} {'pose_label':<12} {'n':>5}  "
        f"{'pitch':>10}  {'cva_mp':>10}  {'cva_depth':>10}  "
        f"{'offset_cm':>10}"
    )
    print(header)
    print("-" * len(header))

    # 임계값 튜닝을 위해 정상/거북목 분포 별도 수집
    normal_stats = {"pitch": [], "cva_mp": [], "cva_depth": []}
    turtle_stats = {"pitch": [], "cva_mp": [], "cva_depth": []}

    for key in sorted(groups.keys()):
        user, label = key
        rows = groups[key]

        # head/tail trim
        if len(rows) > args.trim_head + args.trim_tail:
            rows = rows[args.trim_head: len(rows) - args.trim_tail]

        def med(col: str) -> float | None:
            vals = [v for v in (_to_float(r.get(col, "")) for r in rows) if v is not None]
            return statistics.median(vals) if vals else None

        pitch    = med("pitch_deg")
        cva_mp   = med("cva_mp_mean_deg")
        cva_d    = med("cva_mean_deg")
        offset_m = med("forward_offset_m")
        offset_cm = offset_m * 100 if offset_m is not None else None

        def fmt(v, suffix=""):
            return f"{v:+.1f}{suffix}" if v is not None else "---"

        print(
            f"{user:<12} {label:<12} {len(rows):>5}  "
            f"{fmt(pitch, '°'):>10}  {fmt(cva_mp, '°'):>10}  "
            f"{fmt(cva_d, '°'):>10}  {fmt(offset_cm, 'cm'):>10}"
        )

        # 임계값 튜닝용 bucket
        is_normal = label.startswith("normal")
        is_turtle = label.startswith("turtle")
        bucket = normal_stats if is_normal else (turtle_stats if is_turtle else None)
        if bucket is not None:
            if pitch is not None:    bucket["pitch"].append(abs(pitch))
            if cva_mp is not None:   bucket["cva_mp"].append(cva_mp)
            if cva_d is not None:    bucket["cva_depth"].append(cva_d)

    def summarize(name: str, vals: list[float]) -> str:
        if not vals:
            return f"{name}: (데이터 없음)"
        return (f"n={len(vals):>3}  "
                f"min={min(vals):+.1f}  median={statistics.median(vals):+.1f}  "
                f"max={max(vals):+.1f}")

    def recommend(metric: str, n_vals: list[float], t_vals: list[float]) -> str | None:
        if not n_vals or not t_vals:
            return None
        if metric == "pitch":
            normal_high = max(n_vals)
            turtle_low  = min(t_vals)
            warn_rec    = (normal_high + turtle_low) / 2
            return f"WARN > {warn_rec:.1f}°, TURTLE > {turtle_low:.1f}°"
        normal_low  = min(n_vals)
        turtle_high = max(t_vals)
        warn_rec    = (normal_low + turtle_high) / 2
        return f"WARN < {warn_rec:.1f}°, TURTLE < {turtle_high:.1f}°"

    def overlap_ratio(n_vals: list[float], t_vals: list[float]) -> float | None:
        """정상·거북 중앙값 차이 대비 각 분포 IQR의 비율.
        값이 작을수록 분리 잘 됨 (0에 가까우면 완벽 분리)."""
        if not n_vals or not t_vals:
            return None
        n_med = statistics.median(n_vals)
        t_med = statistics.median(t_vals)
        gap = abs(n_med - t_med)
        if gap < 1e-6:
            return float("inf")
        # 각 분포의 대략적 퍼짐 (max-min)
        n_span = max(n_vals) - min(n_vals)
        t_span = max(t_vals) - min(t_vals)
        return (n_span + t_span) / (2 * gap)

    # ── 전체 집계 ──
    print()
    print("=" * 60)
    print("전체 집계 (모든 사용자 합산)")
    print("=" * 60)
    for metric in ("pitch", "cva_mp", "cva_depth"):
        n_vals = normal_stats[metric]
        t_vals = turtle_stats[metric]
        print()
        print(f"[{metric}]")
        print(f"  정상: {summarize(metric, n_vals)}")
        print(f"  거북: {summarize(metric, t_vals)}")
        rec = recommend(metric, n_vals, t_vals)
        if rec:
            print(f"  추천: {rec}")
        ratio = overlap_ratio(n_vals, t_vals)
        if ratio is not None:
            tag = "🟢 분리 양호" if ratio < 1 else ("🟡 애매" if ratio < 3 else "🔴 심한 겹침")
            print(f"  분리도: {ratio:.2f} {tag}  (작을수록 좋음, <1이면 임계값 유효)")

    # ── Baseline delta 분석 (baseline 캘리브레이션 유효성 검증) ──
    print()
    print("=" * 60)
    print("Baseline delta 분석 (개인별 정상값 기준 변화량)")
    print("=" * 60)
    print("각 사용자의 정상(normal_*) 자세 중앙값을 개인 baseline으로 삼고,")
    print("거북목(turtle_*) 자세와의 차이(delta)가 얼마나 일관되는지 검증.")
    print()

    # 사용자별 baseline / turtle 중앙값 수집
    per_user_medians: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: {"normal": {}, "turtle": {}}
    )
    for key, rows in groups.items():
        user, label = key
        if len(rows) > args.trim_head + args.trim_tail:
            rows = rows[args.trim_head: len(rows) - args.trim_tail]
        category = "normal" if label.startswith("normal") else (
            "turtle" if label.startswith("turtle") else None
        )
        if category is None:
            continue
        for metric_col, metric_name in (
            ("pitch_deg", "pitch"),
            ("cva_mp_mean_deg", "cva_mp"),
            ("cva_mean_deg", "cva_depth"),
        ):
            vals = [v for v in (_to_float(r.get(metric_col, "")) for r in rows) if v is not None]
            if not vals:
                continue
            vals_abs = [abs(v) for v in vals] if metric_name == "pitch" else vals
            per_user_medians[user][category].setdefault(metric_name, []).extend(vals_abs)

    # 각 사용자의 정상/거북 중앙값 계산
    user_baselines: dict[str, dict[str, float]] = {}
    user_turtle_meds: dict[str, dict[str, float]] = {}
    for user in per_user_medians:
        user_baselines[user] = {}
        user_turtle_meds[user] = {}
        for metric in ("pitch", "cva_mp", "cva_depth"):
            n_vals = per_user_medians[user]["normal"].get(metric, [])
            t_vals = per_user_medians[user]["turtle"].get(metric, [])
            if n_vals:
                user_baselines[user][metric] = statistics.median(n_vals)
            if t_vals:
                user_turtle_meds[user][metric] = statistics.median(t_vals)

    # 사용자별 delta 표
    header2 = (
        f"{'user':<12} {'metric':<10} {'baseline':>10} "
        f"{'turtle_med':>12} {'delta':>8}"
    )
    print(header2)
    print("-" * len(header2))
    # delta = 거북목 진행 방향으로의 변화량 (양수가 "나빠짐")
    # pitch: 커지면 나쁨 → delta = turtle − baseline
    # cva:   작아지면 나쁨 → delta = baseline − turtle
    deltas: dict[str, list[float]] = {"pitch": [], "cva_mp": [], "cva_depth": []}
    for user in sorted(user_baselines.keys()):
        for metric in ("pitch", "cva_mp", "cva_depth"):
            base = user_baselines[user].get(metric)
            turt = user_turtle_meds[user].get(metric)
            if base is None or turt is None:
                continue
            if metric == "pitch":
                delta = turt - base
            else:
                delta = base - turt
            deltas[metric].append(delta)
            print(
                f"{user:<12} {metric:<10} {base:>9.1f}° "
                f"{turt:>11.1f}° {delta:>+7.1f}°"
            )
        print()

    # delta 집계 + 공통 임계값 추천
    print()
    print("delta 집계 (모든 사용자)")
    print("-" * 40)
    for metric in ("pitch", "cva_mp", "cva_depth"):
        vals = deltas[metric]
        if not vals:
            continue
        print(
            f"  [{metric}]  n={len(vals)}  "
            f"min={min(vals):+.1f}  median={statistics.median(vals):+.1f}  "
            f"max={max(vals):+.1f}"
        )
        # 추천: 가장 약한 사용자도 걸리도록 min - 여유 1° 근처
        turtle_thresh = min(vals) - 1
        warn_thresh = turtle_thresh / 2
        print(
            f"    → delta 임계값 추천: "
            f"WARN={warn_thresh:+.1f}°, TURTLE={turtle_thresh:+.1f}°"
        )

    # 일관성 체크
    print()
    print("일관성 (delta 편차 / delta 중앙값 — 작을수록 공통 임계값 유효)")
    print("-" * 40)
    for metric in ("pitch", "cva_mp", "cva_depth"):
        vals = deltas[metric]
        if len(vals) < 2:
            continue
        stdev = statistics.stdev(vals)
        med = abs(statistics.median(vals))
        if med < 1e-6:
            continue
        cv = stdev / med
        tag = "🟢 일관" if cv < 0.3 else ("🟡 적당" if cv < 0.6 else "🔴 편차 큼")
        print(f"  [{metric}]  stdev={stdev:.1f}  median={med:.1f}  ratio={cv:.2f} {tag}")

    # ── per-user 분석 ──
    if args.per_user:
        print()
        print("=" * 60)
        print("사용자별 분석 (개인차 진단)")
        print("=" * 60)

        # 사용자별 bucket
        per_user_stats: dict[str, dict[str, dict[str, list[float]]]] = defaultdict(
            lambda: {"normal": {"pitch": [], "cva_mp": [], "cva_depth": []},
                     "turtle": {"pitch": [], "cva_mp": [], "cva_depth": []}}
        )

        for key, rows in groups.items():
            user, label = key
            if len(rows) > args.trim_head + args.trim_tail:
                rows = rows[args.trim_head: len(rows) - args.trim_tail]

            def med(col: str) -> float | None:
                vals = [v for v in (_to_float(r.get(col, "")) for r in rows) if v is not None]
                return statistics.median(vals) if vals else None

            pitch    = med("pitch_deg")
            cva_mp   = med("cva_mp_mean_deg")
            cva_d    = med("cva_mean_deg")

            category = "normal" if label.startswith("normal") else (
                "turtle" if label.startswith("turtle") else None
            )
            if category is None:
                continue
            bucket = per_user_stats[user][category]
            if pitch is not None:  bucket["pitch"].append(abs(pitch))
            if cva_mp is not None: bucket["cva_mp"].append(cva_mp)
            if cva_d is not None:  bucket["cva_depth"].append(cva_d)

        for user in sorted(per_user_stats.keys()):
            print()
            print(f"──── {user} ────")
            for metric in ("pitch", "cva_mp", "cva_depth"):
                n_vals = per_user_stats[user]["normal"][metric]
                t_vals = per_user_stats[user]["turtle"][metric]
                print(f"  [{metric}]")
                print(f"    정상: {summarize(metric, n_vals)}")
                print(f"    거북: {summarize(metric, t_vals)}")
                rec = recommend(metric, n_vals, t_vals)
                if rec:
                    print(f"    추천: {rec}")
                ratio = overlap_ratio(n_vals, t_vals)
                if ratio is not None:
                    tag = "🟢" if ratio < 1 else ("🟡" if ratio < 3 else "🔴")
                    print(f"    분리도: {ratio:.2f} {tag}")


if __name__ == "__main__":
    main()
