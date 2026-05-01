"""명령 텍스트 → 로봇 액션 매핑 정확도 측정 (S14P31D101-135).

Phase 3-B 확장:
- 기존 Qwen JSON 모드 벤치(`baseline` 서브커맨드)는 그대로 보존.
- Gemma 4 Function Calling 벤치(`fc` 서브커맨드) 신설. 12 tools 한꺼번에
  주면 Gemma가 hallucination(가상 tool 호출, enum 위반)을 내는 이슈가
  Phase 3-A Smoke Test에서 확인됨. 본 벤치는 카테고리별로 tools를
  2~6개로 좁혔을 때의 정확도 변화를 측정한다 (docs/07_phase3_plan.md §D).

실행:
  cd embedded

  # Phase 3-B Function Calling (기본, 갤럭시북)
  PYTHONUNBUFFERED=1 uv run python -m llm.test_action_mapping
  PYTHONUNBUFFERED=1 uv run python -m llm.test_action_mapping fc --host 192.168.100.155

  # Qwen 베이스라인 (기존 경로, Jetson 2호기 — default 192.168.100.230)
  PYTHONUNBUFFERED=1 uv run python -m llm.test_action_mapping baseline --host 192.168.100.230
  # 또는 LLM_HOST 환경변수로 default override 가능
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.reason import OllamaReasoner
from llm.tools_schema import DESKMATE_TOOLS
from llm.validation import VALID_ACTIONS

FIXTURE = Path(__file__).parent / "fixtures" / "action_utterances.json"
TARGET_ACCURACY = 0.80

# Phase 3-B: 12종을 4 카테고리로 분할. 각 카테고리별로 tools를 좁혀
# Gemma가 hallucination 없이 스키마를 따르는지 측정한다.
ACTION_CATEGORIES: dict[str, set[str]] = {
    "manipulation": {"pick_and_place", "push", "mount", "cover", "uncover", "pour"},
    "gesture":      {"tap", "home", "wave_hand", "fold_towel"},
    "speak":        {"speak_only"},
    "mode":         {"mode_switch"},
}

_all_cat_actions: set[str] = set()
for _s in ACTION_CATEGORIES.values():
    _all_cat_actions |= _s
assert _all_cat_actions == VALID_ACTIONS, (
    f"ACTION_CATEGORIES 커버리지 불일치: "
    f"누락={VALID_ACTIONS - _all_cat_actions}, "
    f"초과={_all_cat_actions - VALID_ACTIONS}"
)

FC_SYSTEM_PROMPT = (
    "당신은 Jabis 로봇의 판단 엔진입니다. 사용자 명령과 상황에 맞는 "
    "함수를 정확히 하나만 호출하세요. 함수 외 텍스트 응답은 금지합니다."
)


# ================================================================
# 공통 평가 헬퍼 (baseline · fc 양쪽에서 사용)
# ================================================================

def _known_objects(context: dict[str, Any]) -> set[str]:
    return {o["object_id"] for o in context.get("objects", []) if "object_id" in o}


def _action_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    return got.get("action") == item["expected_action"]


def _target_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    exp = item.get("expected_target")
    if exp is None:
        return True
    return got.get("target_object") == exp


def _arm_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    exp = item.get("expected_arm")
    if exp is None:
        return True
    return got.get("arm") == exp


def _destination_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    exp = item.get("expected_destination")
    if exp is None:
        return True
    return got.get("destination") == exp


def _overall_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    return (
        _action_ok(got, item)
        and _target_ok(got, item)
        and _arm_ok(got, item)
        and _destination_ok(got, item)
    )


# ================================================================
# Phase 3-B: Function Calling 벤치
# ================================================================

def format_context(ctx: dict[str, Any]) -> str:
    """fixture의 context dict → Gemma가 읽기 쉬운 짧은 한국어 상황 서술.

    POC 수준 간소화. 완전 SSoT 어댑터는 Phase 3-C에서.
    """
    parts: list[str] = []

    objects = ctx.get("objects", [])
    if objects:
        obj_desc: list[str] = []
        for o in objects:
            flags: list[str] = []
            f = o.get("flags", {}) or {}
            if f.get("heavy"):
                flags.append("heavy")
            if f.get("fragile"):
                flags.append("fragile")
            if f.get("protected"):
                flags.append("protected")
            if o.get("is_displaced"):
                flags.append("displaced")
            flag_s = f"[{','.join(flags)}]" if flags else ""
            obj_desc.append(
                f"{o.get('object_id','?')}({o.get('name','')}){flag_s}"
            )
        parts.append(f"책상 상황: {', '.join(obj_desc)}")
    else:
        parts.append("책상 상황: 물체 없음")

    posture = ctx.get("posture", {}) or {}
    if posture.get("neck_angle") is not None:
        neck_angle = posture["neck_angle"]
        neck_dur = posture.get("neck_duration_min")
        parts.append(
            f"자세: neck_angle={neck_angle}"
            + (f" (지속 {neck_dur}분)" if neck_dur is not None else "")
        )

    drowsy = ctx.get("drowsy", {}) or {}
    if drowsy.get("is_drowsy"):
        parts.append("상태: 졸음 감지됨 (is_drowsy=true)")

    mode = ctx.get("mode")
    if mode:
        parts.append(f"현재 모드: {mode}")

    return "\n".join(parts)


def run_case_fc(
    item: dict[str, Any],
    tools: list[dict[str, Any]],
    url: str,
    model: str,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """단일 fixture item을 FC 모드로 실행하고 결과 dict 반환.

    HTTP 실패는 case 단위로 격리 — duration=0, fail_reason을 기록하고
    반환. 상위(run_by_category)는 다음 case 계속 진행.

    결과에는 항상 is_valid(우리 tools 내 tool인지)와 action_match(정답인지)
    두 플래그가 모두 기록된다. 최종 정답은 둘 다 True여야 한다.
    """
    context_text = format_context(item["context"])
    user_text = item.get("text")
    if user_text:
        user_block = f"{context_text}\n\n사용자 명령: {user_text!r}"
    else:
        user_block = f"{context_text}\n\n사용자 명령: (없음 — 자율 트리거)"

    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": FC_SYSTEM_PROMPT},
            {"role": "user", "content": user_block},
        ],
        "tools": tools,
        "think": False,
        "stream": False,
        "options": {"temperature": 0.1},
    }

    valid_names = {t["function"]["name"] for t in tools}
    expected_action = item["expected_action"]

    t0 = time.monotonic()
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        return {
            "id": item["id"],
            "text": user_text,
            "expected_action": expected_action,
            "got_action": None,
            "got_args": None,
            "is_valid": False,
            "action_match": False,
            "duration_sec": 0.0,
            "eval_count": 0,
            "fail_reason": f"http_error: {e.__class__.__name__}: {e}",
        }

    dt = time.monotonic() - t0
    eval_count = int(data.get("eval_count", 0))

    msg = data.get("message", {}) or {}
    tool_calls = msg.get("tool_calls") or []

    if not tool_calls:
        raw = (msg.get("content") or "")[:200]
        return {
            "id": item["id"],
            "text": user_text,
            "expected_action": expected_action,
            "got_action": None,
            "got_args": None,
            "is_valid": False,
            "action_match": False,
            "duration_sec": dt,
            "eval_count": eval_count,
            "fail_reason": "no_tool_call",
            "raw_content": raw,
        }

    tc = tool_calls[0]
    fn = tc.get("function", {}) or {}
    got_action = fn.get("name")
    got_args = fn.get("arguments")

    # is_valid: 우리가 준 tools 중 하나를 골랐는가 (hallucination 탐지)
    is_valid = got_action in valid_names
    # action_match: 정답과 일치하는가 (is_valid=True여도 False일 수 있음)
    action_match = got_action == expected_action

    rec: dict[str, Any] = {
        "id": item["id"],
        "text": user_text,
        "expected_action": expected_action,
        "got_action": got_action,
        "got_args": got_args,
        "is_valid": is_valid,
        "action_match": action_match,
        "duration_sec": dt,
        "eval_count": eval_count,
    }
    if not is_valid:
        rec["fail_reason"] = "hallucinated_tool"
    elif not action_match:
        rec["fail_reason"] = "wrong_action"
    return rec


def _timestamp_now() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _default_out_path() -> Path:
    return Path("results") / f"gemma4_e4b_phase3_by_category_{_timestamp_now()}.json"


def _fmt_case_log(category: str, idx: int, total: int, rec: dict[str, Any]) -> str:
    ok = bool(rec.get("is_valid") and rec.get("action_match"))
    mark = "✓" if ok else "✗"
    text = rec.get("text") or "<autonomous>"
    text_disp = (text[:20] + "…") if len(text) > 21 else text
    got = rec.get("got_action") or "(none)"
    dt = rec.get("duration_sec", 0.0)
    extra = ""
    if rec.get("fail_reason"):
        extra = f"  [{rec['fail_reason']}]"
    return (
        f"[{category:12s} {idx:2d}/{total:2d}] {rec['id']:4s} "
        f"{text_disp!r:24s} → {got:16s} {mark} ({dt:4.1f}s){extra}"
    )


def run_by_category(
    fixture_path: str,
    host: str,
    port: int,
    model: str,
    timeout: float,
    out_path: Path,
) -> dict[str, Any]:
    """카테고리별로 tools를 필터링해 FC 벤치 실행. 결과 JSON 저장."""
    fixture = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
    all_items = fixture["items"]
    url = f"http://{host}:{port}/api/chat"

    print("=" * 90)
    print(f"[Phase 3-B FC] model={model}  host={host}:{port}  timeout={timeout}s")
    print(f"fixture : {fixture_path}  total items={len(all_items)}")
    print(f"output  : {out_path}")
    print("=" * 90)

    result: dict[str, Any] = {
        "model": model,
        "mode": "function_calling",
        "host": f"{host}:{port}",
        "fixture": str(fixture_path),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "categories": {},
    }

    t_start = time.monotonic()
    total_items = 0
    total_correct = 0

    for category, action_set in ACTION_CATEGORIES.items():
        items = [i for i in all_items if i.get("category") in action_set]
        tools = [t for t in DESKMATE_TOOLS if t["function"]["name"] in action_set]

        print(
            f"\n=== Category: {category}  "
            f"(items={len(items)}, tools={len(tools)}) ==="
        )

        cat_cases: list[dict[str, Any]] = []
        for i, item in enumerate(items, 1):
            rec = run_case_fc(item, tools, url, model, timeout)
            cat_cases.append(rec)
            print(_fmt_case_log(category, i, len(items), rec), flush=True)

        correct = sum(
            1 for r in cat_cases if r.get("is_valid") and r.get("action_match")
        )
        cat_total = len(cat_cases)
        acc = correct / cat_total if cat_total else 0.0

        result["categories"][category] = {
            "item_count": cat_total,
            "tool_count": len(tools),
            "tools": sorted(action_set),
            "correct": correct,
            "accuracy": acc,
            "cases": cat_cases,
        }

        total_items += cat_total
        total_correct += correct

    elapsed = time.monotonic() - t_start
    overall_acc = total_correct / total_items if total_items else 0.0
    result["total"] = total_items
    result["correct"] = total_correct
    result["overall_accuracy"] = overall_acc
    result["elapsed_sec"] = elapsed

    print()
    print("=" * 90)
    print("Summary")
    print("=" * 90)
    for cat, data in result["categories"].items():
        print(
            f"  {cat:14s} {data['correct']:2d}/{data['item_count']:2d} "
            f"({data['accuracy']*100:5.1f}%)  tools={data['tool_count']}"
        )
    print(
        f"  {'OVERALL':14s} {total_correct:2d}/{total_items:2d} "
        f"({overall_acc*100:5.1f}%)   elapsed={elapsed:.1f}s"
    )

    passed = overall_acc >= TARGET_ACCURACY
    status = "타겟 통과" if passed else "타겟 미달"
    print(f"\n{TARGET_ACCURACY*100:.0f}% 타겟: {status} ({overall_acc*100:.1f}%)")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"결과 저장: {out_path}")

    return result


def main_fc(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Phase 3-B FC by-category 벤치")
    ap.add_argument(
        "--host", default="192.168.100.155",
        help="Ollama 호스트 (기본: 192.168.100.155 - 갤럭시북, Gemma 4 E4B)",
    )
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--model", default="gemma4:e4b")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--fixture", default=str(FIXTURE))
    ap.add_argument(
        "--out", default=None,
        help="결과 JSON 경로 (기본: results/gemma4_e4b_phase3_by_category_<ts>.json)",
    )
    args = ap.parse_args(argv)

    out_path = Path(args.out) if args.out else _default_out_path()
    result = run_by_category(
        fixture_path=args.fixture,
        host=args.host,
        port=args.port,
        model=args.model,
        timeout=args.timeout,
        out_path=out_path,
    )
    return 0 if result["overall_accuracy"] >= TARGET_ACCURACY else 1


# ================================================================
# 기존 Qwen JSON 모드 베이스라인 (보존)
# ================================================================

def main_baseline(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Qwen JSON-mode baseline 벤치")
    ap.add_argument(
        "--host", default=os.getenv("LLM_HOST", "192.168.100.230"),
        help="Ollama 호스트 (env: LLM_HOST, 기본: 192.168.100.230 - Jetson 2호기)",
    )
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--model", default="qwen2.5:7b-instruct-q4_K_M")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--fixture", default=str(FIXTURE))
    ap.add_argument("--out", default=None, help="결과 JSON 저장 경로 (선택)")
    ap.add_argument(
        "--think", choices=["default", "false", "true"], default="default",
        help="페이로드 think 옵션 (S14P31D101-302). default=미주입(운영 동작), false/true=명시 주입",
    )
    args = ap.parse_args(argv)

    data = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    items = data["items"]

    think_arg: Optional[bool] = None if args.think == "default" else (args.think == "true")

    reasoner = OllamaReasoner(
        host=args.host,
        port=args.port,
        model=args.model,
        timeout=args.timeout,
        system_prompt=SYSTEM_PROMPT_V3,
    )

    print("=" * 90)
    print(f"host     : {args.host}:{args.port}  model={args.model}")
    print(f"fixture  : {args.fixture}")
    print(f"total    : {len(items)}건  (target {TARGET_ACCURACY*100:.0f}%)")
    print(f"think    : {args.think}")
    print("=" * 90)

    results: list[dict[str, Any]] = []
    t0 = time.monotonic()
    for idx, item in enumerate(items, 1):
        known = _known_objects(item["context"])
        t_i = time.monotonic()
        got = reasoner.reason(
            command_text=item.get("text"),
            context=item["context"],
            known_objects=known if known else None,
            think=think_arg,
        )
        dt = time.monotonic() - t_i

        ok_action = _action_ok(got, item)
        ok_target = _target_ok(got, item)
        ok_arm = _arm_ok(got, item)
        ok_dest = _destination_ok(got, item)
        ok_all = ok_action and ok_target and ok_arm and ok_dest

        results.append({
            "item": item,
            "got": got,
            "dt_ms": int(dt * 1000),
            "ok_action": ok_action,
            "ok_target": ok_target,
            "ok_arm": ok_arm,
            "ok_destination": ok_dest,
            "ok_all": ok_all,
        })

        mark = "PASS" if ok_all else "FAIL"
        text_preview = (item.get("text") or "<autonomous>")[:28]
        flags = []
        if not ok_action: flags.append(f"action({got.get('action')})")
        if not ok_target: flags.append(f"target({got.get('target_object')})")
        if not ok_arm: flags.append(f"arm({got.get('arm')})")
        if not ok_dest: flags.append(f"dest({got.get('destination')})")
        flag_s = " ".join(flags)
        print(
            f"[{idx:2d}/{len(items)}] [{mark}] {item['id']:4s} {item['category']:14s} "
            f"exp={item['expected_action']:14s} got={got.get('action'):14s} "
            f"{dt*1000:6.0f}ms | {text_preview}"
            + (f"  | ✗ {flag_s}" if flag_s else ""),
            flush=True,
        )
        tts = (got.get("tts_text") or "").replace("\n", " ").strip()
        if len(tts) > 80:
            tts = tts[:80] + "…"
        print(f"           → tts: {tts!r}", flush=True)

    total = len(results)
    ok_all = sum(1 for r in results if r["ok_all"])
    ok_action_only = sum(1 for r in results if r["ok_action"])
    ok_target = sum(1 for r in results if r["ok_target"])
    ok_arm = sum(1 for r in results if r["ok_arm"])
    ok_dest = sum(1 for r in results if r["ok_destination"])

    print()
    print(f"실행 시간     : {time.monotonic() - t0:.1f}s")
    print(f"action 정확도 : {ok_action_only}/{total} = {ok_action_only/total*100:.1f}%")
    print(f"target 정확도 : {ok_target}/{total} = {ok_target/total*100:.1f}%")
    print(f"arm 정확도    : {ok_arm}/{total} = {ok_arm/total*100:.1f}%")
    print(f"destination   : {ok_dest}/{total} = {ok_dest/total*100:.1f}%")
    print(f"전체 정답률   : {ok_all}/{total} = {ok_all/total*100:.1f}%")

    by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in results:
        cat = r["item"]["category"]
        by_cat[cat][1] += 1
        if r["ok_all"]:
            by_cat[cat][0] += 1
    print("\n카테고리별 (action+target+arm+destination 모두 통과):")
    for cat in sorted(by_cat.keys()):
        ok_c, tot_c = by_cat[cat]
        pct = ok_c / tot_c * 100 if tot_c else 0
        print(f"  {cat:14s}: {ok_c:2d}/{tot_c:2d} = {pct:5.1f}%")

    fails = [r for r in results if not r["ok_all"]]
    if fails:
        print(f"\n실패 케이스 ({len(fails)}건):")
        for r in fails:
            it = r["item"]
            text = it.get("text") or "<autonomous>"
            reasons = []
            if not r["ok_action"]: reasons.append(f"action={r['got'].get('action')}")
            if not r["ok_target"]: reasons.append(f"target={r['got'].get('target_object')}")
            if not r["ok_arm"]: reasons.append(f"arm={r['got'].get('arm')}")
            if not r["ok_destination"]: reasons.append(f"dest={r['got'].get('destination')}")
            print(f"  [{it['id']}] ({it['category']}) {text!r}")
            print(f"    expected: action={it['expected_action']}"
                  + (f" target={it['expected_target']}" if it.get("expected_target") else "")
                  + (f" arm={it['expected_arm']}" if it.get("expected_arm") else "")
                  + (f" dest={it.get('expected_destination')}" if it.get("expected_destination") else ""))
            print(f"    got     : {', '.join(reasons)}")

    passed_target = ok_all / total >= TARGET_ACCURACY
    status = "타겟 통과" if passed_target else "타겟 미달"
    print(f"\n{TARGET_ACCURACY*100:.0f}% 타겟: {status} ({ok_all/total*100:.1f}%)")

    if args.out:
        Path(args.out).write_text(
            json.dumps({
                "host": args.host,
                "model": args.model,
                "total": total,
                "accuracy_overall": ok_all / total,
                "accuracy_action": ok_action_only / total,
                "results": results,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n결과 저장: {args.out}")

    return 0 if passed_target else 1


# ================================================================
# 엔트리 — subcommand 라우팅
# ================================================================

def main(argv: Optional[list[str]] = None) -> int:
    """Subcommand router.

    `fc`       — Phase 3-B Function Calling 벤치 (기본, 갤럭시북 Gemma 4).
    `baseline` — 기존 Qwen JSON 모드 벤치 (Jetson 2호기).

    인자 없이 실행하거나 첫 인자가 플래그(`--host` 등)이면 `fc`로 라우팅.
    """
    if argv is None:
        argv = sys.argv[1:]

    if not argv or argv[0].startswith("-"):
        return main_fc(argv)

    sub = argv[0]
    rest = argv[1:]
    if sub == "fc":
        return main_fc(rest)
    if sub == "baseline":
        return main_baseline(rest)
    print(
        f"error: unknown subcommand {sub!r} (use 'fc' or 'baseline')",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
