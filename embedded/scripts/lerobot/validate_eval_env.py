#!/usr/bin/env python3
"""eval_*.env 정합성 검사.

embedded/config/lerobot/ 의 eval_*.env 파일들에 대해:
  - filename 의 ep / dataset 메타데이터
  - POLICY_REPO_ID 안의 ep / dataset
  - EVAL_DATASET_PREFIX 안의 ep / dataset
이 셋이 일치하는지 확인. 어긋나면 "어떤 모델이 실행될지" 추적이 어려워짐.

운영 안전 가드:
  - 41_upload_selected.sh 가 잘못된 template 으로 fallback 하면 새 eval env 가
    오염된 채로 생성됨 — validator 로 사전 차단.
  - 32_run_policy.sh / policy_daemon.py 가 POLICY_REPO_ID 를 그대로 사용하므로
    파일명·repo·prefix 가 일관되어야 운영자가 실수 안 함.

사용:
    uv run python embedded/scripts/lerobot/validate_eval_env.py
    uv run python embedded/scripts/lerobot/validate_eval_env.py --strict
    uv run python embedded/scripts/lerobot/validate_eval_env.py --json

exit code:
    0  모든 파일 PASS
    1  하나 이상의 ERROR
    2  WARN 만 있음 (시드 템플릿 패턴 등)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]  # embedded/
EVAL_DIR = ROOT_DIR / "config" / "lerobot"

# 점검 대상 디렉토리 — daemon(production/) + CLI 32(root) 양쪽 모두 검사
# daemon 은 production/eval_*.env 만 로드 (policy_daemon.py:99-106)
# CLI 32 는 root eval_*.env 만 로드 (32_run_policy.sh:32)
SCAN_DIRS = [EVAL_DIR, EVAL_DIR / "production"]

# 가이드·대표 파일 — 정합성 검사 면제
SKIP_FILES = {
    "eval.env",
    "eval.env.example",
    "eval_TEMPLATE_both.env",
    "eval_bimanual.env",
    "eval_buds_left.env",
}

# 시드 템플릿 마커 (주석에 명시되면 강제 ERROR 안 함)
SEED_MARKERS = ("시드 템플릿",)

# 통합 profile 마커 (POLICY_REPO_ID 를 env override 로 받음)
PROFILE_MARKERS = ("통합 profile",)

EP_RE = re.compile(r"_ep(\d+)_")


@dataclass
class CheckResult:
    file: str
    severity: str  # PASS / WARN / ERROR
    issues: list[str] = field(default_factory=list)
    fname_ep: str | None = None
    policy_ep: str | None = None
    prefix_ep: str | None = None
    policy_repo: str | None = None
    eval_prefix: str | None = None
    is_seed: bool = False
    is_profile: bool = False


def parse_env(path: Path) -> tuple[dict[str, str], bool, bool]:
    """key=value 파싱 + 시드 템플릿·통합 profile 마커 감지."""
    values: dict[str, str] = {}
    is_seed = False
    is_profile = False
    for line in path.read_text(errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if any(m in s for m in SEED_MARKERS):
                is_seed = True
            if any(m in s for m in PROFILE_MARKERS):
                is_profile = True
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            values[k.strip()] = v.strip()
    return values, is_seed, is_profile


def extract_ep(repo_or_prefix: str | None) -> str | None:
    if not repo_or_prefix:
        return None
    m = EP_RE.search(repo_or_prefix)
    return m.group(1) if m else None


def check_file(path: Path) -> CheckResult:
    values, is_seed, is_profile = parse_env(path)
    fname = path.name
    fname_base = fname[len("eval_"):-len(".env")]
    fname_ep = extract_ep(f"_ep{m.group(1)}_" if (m := EP_RE.search(fname_base)) else None)

    policy_repo = values.get("POLICY_REPO_ID")
    eval_prefix = values.get("EVAL_DATASET_PREFIX")
    policy_ep = extract_ep(policy_repo)
    prefix_ep = extract_ep(eval_prefix)

    res = CheckResult(
        file=fname,
        severity="PASS",
        fname_ep=fname_ep,
        policy_ep=policy_ep,
        prefix_ep=prefix_ep,
        policy_repo=policy_repo,
        eval_prefix=eval_prefix,
        is_seed=is_seed,
        is_profile=is_profile,
    )

    # 1. POLICY_REPO_ID 누락 → 통합 profile 이면 INFO, 아니면 ERROR
    if not policy_repo:
        if is_profile:
            res.severity = "PASS"
            res.issues.append("[profile] POLICY_REPO_ID 는 명령줄 env override 가정")
        else:
            res.severity = "ERROR"
            res.issues.append("POLICY_REPO_ID 누락 — eval 실행 불가")
        return res

    # 2. ep 불일치 검사
    eps_present = {k: v for k, v in {
        "filename": fname_ep, "policy": policy_ep, "prefix": prefix_ep,
    }.items() if v}
    if len(set(eps_present.values())) > 1:
        msg = (f"ep 불일치: filename={fname_ep} policy={policy_ep} prefix={prefix_ep}")
        if is_seed:
            res.severity = "WARN"
            res.issues.append(f"시드 템플릿: {msg}")
        else:
            res.severity = "ERROR"
            res.issues.append(msg)

    # 3. dataset 부분 일치 (POLICY_REPO_ID의 ssafy-d101/<dataset>... vs filename)
    if policy_repo:
        m_repo = re.match(r"[^/]+/([^_]+(?:_[a-z][a-z0-9]+)*)_act_", policy_repo)
        m_file = re.match(r"([^_]+(?:_[a-z][a-z0-9]+)*)_act_", fname_base)
        if m_repo and m_file and m_repo.group(1) != m_file.group(1):
            issue = f"dataset 불일치: filename='{m_file.group(1)}' policy_repo='{m_repo.group(1)}'"
            if res.severity == "PASS":
                res.severity = "WARN" if is_seed else "ERROR"
            res.issues.append(issue)

    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="eval_*.env 정합성 검사")
    ap.add_argument("--strict", action="store_true",
                    help="시드 템플릿도 ERROR 로 취급")
    ap.add_argument("--json", action="store_true",
                    help="결과를 JSON 으로 출력")
    ap.add_argument("--quiet", action="store_true",
                    help="ERROR 만 출력 (PASS/WARN 숨김)")
    args = ap.parse_args()

    if not EVAL_DIR.is_dir():
        print(f"[fatal] EVAL_DIR not found: {EVAL_DIR}", file=sys.stderr)
        return 2

    results: list[CheckResult] = []
    for scan_dir in SCAN_DIRS:
        if not scan_dir.is_dir():
            continue
        for env_file in sorted(scan_dir.glob("eval_*.env")):
            if env_file.name in SKIP_FILES:
                continue
            res = check_file(env_file)
            # daemon 이 쓰는 production/ 파일은 파일 식별자에 prefix 추가
            if scan_dir != EVAL_DIR:
                res.file = f"{scan_dir.name}/{res.file}"
            if args.strict and res.severity == "WARN":
                res.severity = "ERROR"
            results.append(res)

    n_err = sum(1 for r in results if r.severity == "ERROR")
    n_warn = sum(1 for r in results if r.severity == "WARN")
    n_pass = sum(1 for r in results if r.severity == "PASS")

    if args.json:
        out = [
            {
                "file": r.file, "severity": r.severity,
                "issues": r.issues, "is_seed": r.is_seed,
                "fname_ep": r.fname_ep, "policy_ep": r.policy_ep,
                "prefix_ep": r.prefix_ep,
                "policy_repo": r.policy_repo, "eval_prefix": r.eval_prefix,
            }
            for r in results
        ]
        print(json.dumps({
            "summary": {"total": len(results), "pass": n_pass,
                        "warn": n_warn, "error": n_err},
            "results": out,
        }, ensure_ascii=False, indent=2))
    else:
        for r in results:
            if args.quiet and r.severity == "PASS":
                continue
            if args.quiet and r.severity == "WARN":
                continue
            marker = {"PASS": "✅", "WARN": "⚠️ ", "ERROR": "❌"}[r.severity]
            print(f"{marker} {r.severity:6} {r.file}")
            for issue in r.issues:
                print(f"          {issue}")
        print()
        print(f"=== Summary: {len(results)} files | "
              f"PASS={n_pass} WARN={n_warn} ERROR={n_err} ===")

    if n_err:
        return 1
    if n_warn:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
