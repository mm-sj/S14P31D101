"""명령 텍스트 → 로봇 액션 매핑 정확도 측정 (S14P31D101-135).

정답셋(`llm/fixtures/action_utterances.json`)의 각 항목을 OllamaReasoner로
호출하고, 응답을 llm.validation.validate_response로 정규화한 뒤 기대값과
비교한다. 139의 mode 측정(mode/test_accuracy.py)과 달리 LLM path 단독
측정이며, command + context(perception)까지 주입한다.

실행:
  cd embedded
  # 2호기 Ollama가 로컬일 때
  PYTHONUNBUFFERED=1 uv run python -m llm.test_action_mapping --host localhost

  # 다른 기기에서 2호기 Ollama를 원격 호출할 때
  PYTHONUNBUFFERED=1 uv run python -m llm.test_action_mapping --host 192.168.10.2

2호기에서 돌릴 때는 `sudo systemctl stop gdm3`과 `OLLAMA_KEEP_ALIVE=0`가
필요할 수 있다.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.reason import OllamaReasoner

FIXTURE = Path(__file__).parent / "fixtures" / "action_utterances.json"
TARGET_ACCURACY = 0.80


def _known_objects(context: dict[str, Any]) -> set[str]:
    return {o["object_id"] for o in context.get("objects", []) if "object_id" in o}


def _action_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    return got.get("action") == item["expected_action"]


def _target_ok(got: dict[str, Any], item: dict[str, Any]) -> bool:
    exp = item.get("expected_target")
    if exp is None:
        return True  # skip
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
    """action + target + arm + destination 모두 통과해야 PASS."""
    return (
        _action_ok(got, item)
        and _target_ok(got, item)
        and _arm_ok(got, item)
        and _destination_ok(got, item)
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.10.2", help="Ollama 호스트")
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--model", default="qwen2.5:7b-instruct-q4_K_M")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--fixture", default=str(FIXTURE))
    ap.add_argument("--out", default=None, help="결과 JSON 저장 경로 (선택)")
    args = ap.parse_args()

    data = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    items = data["items"]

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


if __name__ == "__main__":
    raise SystemExit(main())
