"""Phase 3-B' 실험 실행: manipulation required 필드 축소 효과 측정.

Phase 3-B 결과(manipulation 1/13 = 7.7%, no_tool_call 11건)에 대한 가설:
    "Gemma 4 E4B가 5 required fields를 동시에 채우는 것을 어려워한다."

본 스크립트는 이 가설을 검증한다:
    - manipulation 6 tools만 사용 (Phase 3-B와 동일 범위)
    - required: 5개 → 3개 (target_object, tts_text, priority)
    - description: full(2~6줄) → 1줄로 축약
    → 두 변수가 동시에 바뀌므로 순수 원인 분리는 아님. 결과 해석 시 주의.
      (엄밀한 변수 통제는 후속 실험이 필요. 본 실험은 "개선되는지 여부"만
      빠르게 확인하는 단계.)

실행:
    cd embedded
    PYTHONUNBUFFERED=1 uv run python -m llm.run_phase3b_prime

결과:
    embedded/results/gemma4_e4b_phase3b_prime_minimal_<ts>.json
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from llm.test_action_mapping import _fmt_case_log, run_case_fc
from llm.tools_schema_minimal import MANIPULATION_TOOLS_MINIMAL

# ================================================================
# 설정
# ================================================================

FIXTURE = Path(__file__).parent / "fixtures" / "action_utterances.json"
RESULTS_DIR = Path(__file__).parent.parent / "results"  # embedded/results/

HOST = "192.168.100.155"
PORT = 11434
MODEL = "gemma4:e4b"
TIMEOUT = 30.0

MANIP_ACTIONS = {"pick_and_place", "push", "mount", "cover", "uncover", "pour"}

# Phase 3-B baseline (manipulation 카테고리 결과)
BASELINE_PHASE3B = {
    "correct": 1,
    "total": 13,
    "accuracy": 1 / 13,  # 0.0769...
    "fail_breakdown": {
        "no_tool_call": 11,
        "wrong_action": 1,
    },
}


def _timestamp_now() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _classify_failures(cases: list[dict[str, Any]]) -> dict[str, int]:
    """fail_reason별 카운트. 정답 case는 제외."""
    fail_types: dict[str, int] = {}
    for c in cases:
        if c.get("is_valid") and c.get("action_match"):
            continue
        reason = c.get("fail_reason", "unknown")
        fail_types[reason] = fail_types.get(reason, 0) + 1
    return fail_types


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    all_items = fixture["items"]
    items = [i for i in all_items if i.get("category") in MANIP_ACTIONS]

    url = f"http://{HOST}:{PORT}/api/chat"
    tools = MANIPULATION_TOOLS_MINIMAL

    print("=" * 90)
    print("Phase 3-B' — manipulation minimal fields")
    print("=" * 90)
    print(f"host         : {HOST}:{PORT}")
    print(f"model        : {MODEL}")
    print(f"tools        : {len(tools)} (manipulation only)")
    print(f"required     : target_object, tts_text, priority  (5 → 3)")
    print(f"description  : 1-line (축약)")
    print(f"fixture items: {len(items)}")
    print("=" * 90)
    print()

    cases: list[dict[str, Any]] = []
    for i, item in enumerate(items, 1):
        rec = run_case_fc(item, tools, url, MODEL, TIMEOUT)
        cases.append(rec)
        print(_fmt_case_log("manipulation", i, len(items), rec), flush=True)

    correct = sum(1 for r in cases if r.get("is_valid") and r.get("action_match"))
    total = len(cases)
    accuracy = correct / total if total else 0.0

    failure_breakdown = _classify_failures(cases)

    # ========================================
    # 비교 출력 (Phase 3-B baseline 대비)
    # ========================================

    baseline_acc = BASELINE_PHASE3B["accuracy"]
    delta_pp = (accuracy - baseline_acc) * 100

    print()
    print("=" * 90)
    print("Result")
    print("=" * 90)
    print(f"  Phase 3-B  (5 fields, full desc) : "
          f"{BASELINE_PHASE3B['correct']:2d}/{BASELINE_PHASE3B['total']:2d} "
          f"({baseline_acc*100:5.1f}%)")
    print(f"  Phase 3-B' (3 fields, short desc): "
          f"{correct:2d}/{total:2d} ({accuracy*100:5.1f}%)")
    print(f"  Delta                            : "
          f"{'+' if delta_pp >= 0 else ''}{delta_pp:.1f}pp")
    print()
    print("Failure breakdown (Phase 3-B'):")
    if failure_breakdown:
        for reason, count in sorted(failure_breakdown.items(), key=lambda x: -x[1]):
            print(f"  {reason:20s}: {count}")
    else:
        print("  (없음 — 전부 통과)")
    print()
    print("Failure breakdown (Phase 3-B baseline, 참고):")
    for reason, count in sorted(
        BASELINE_PHASE3B["fail_breakdown"].items(), key=lambda x: -x[1]
    ):
        print(f"  {reason:20s}: {count}")

    # ========================================
    # 해석 힌트
    # ========================================

    print()
    print("=" * 90)
    print("Interpretation hints (for human review)")
    print("=" * 90)
    if accuracy >= 0.40:
        print("  시나리오 A 계열 (≥40%): 가설 강하게 지지 — 필드 축소가 결정적.")
    elif accuracy >= 0.10:
        print("  시나리오 B 계열 (10~39%): 부분 개선. description 길이 등 다른")
        print("                            변수도 영향. 엄격한 분리 실험 필요.")
    else:
        print("  시나리오 C 계열 (<10%): 필드 축소만으론 해결 안 됨. Gemma의 "
              "manipulation 카테고리 자체 한계 의심.")

    # ========================================
    # 저장
    # ========================================

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS_DIR / f"gemma4_e4b_phase3b_prime_minimal_{_timestamp_now()}.json"

    result_json = {
        "experiment": "phase3b_prime_minimal_fields",
        "hypothesis": (
            "required 필드를 5→3개로 줄이면 manipulation 성공률 개선"
        ),
        "experimental_variables_changed": [
            "required_fields: 5 -> 3 (target_object, tts_text, priority만)",
            "description_length: full(2~6줄) -> 1-line 축약",
        ],
        "note": (
            "두 변수 동시 변경. Phase 3-B와 직접 비교 시 이 점 고려. "
            "Phase 3-A 실험 2에서 '짧은 desc + 12 tools' 조합도 실패한 "
            "사실을 참조하면, 필드 개수가 주요 변수일 가능성 높음. "
            "필드/desc를 각각 단독으로 바꾼 후속 실험(3-B'' 등)이 필요."
        ),
        "config": {
            "model": MODEL,
            "host": f"{HOST}:{PORT}",
            "timeout_sec": TIMEOUT,
            "tools": [t["function"]["name"] for t in tools],
            "required_fields": ["target_object", "tts_text", "priority"],
            "fixture": str(FIXTURE),
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        },
        "baseline_phase3b": BASELINE_PHASE3B,
        "result": {
            "correct": correct,
            "total": total,
            "accuracy": accuracy,
            "delta_pp_vs_baseline": delta_pp,
            "failure_breakdown": failure_breakdown,
            "cases": cases,
        },
    }

    out_path.write_text(
        json.dumps(result_json, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print()
    print(f"저장: {out_path}")

    return 0 if accuracy >= baseline_acc else 1


if __name__ == "__main__":
    raise SystemExit(main())
