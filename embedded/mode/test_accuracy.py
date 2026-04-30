"""139 모드 라우터 정확도 측정.

각 발화를 독립 평가한다. 초기 ModeState를 expected와 다른 모드로 세팅한 뒤
router.route(text)를 호출, mode_changed + 최종 mode가 expected와 일치하는지 본다.

실행:
  # 오프라인 (keyword path만, LLM 호출 없음)
  uv run python -m mode.test_accuracy --offline

  # 온라인 (Tier 2/3은 2호기 Ollama 호출 — default 192.168.100.230)
  uv run python -m mode.test_accuracy --host 192.168.100.230
  # 또는 LLM_HOST 환경변수로 default override 가능

온라인 실행 시 2호기 GUI 토글(sudo systemctl stop gdm3) + OLLAMA_KEEP_ALIVE=0
이 필요할 수 있다.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from llm.prompt_v3 import SYSTEM_PROMPT_V3
from llm.reason import OllamaReasoner
from mode.router import ModeRouter, RouteResult
from mode.state import ModeState

FIXTURE = Path(__file__).parent / "fixtures" / "mode_utterances.json"


def _pick_initial(expected: Optional[str]) -> str:
    """expected와 다른 모드로 초기화해, '이미 같은 모드' 이슈를 피한다."""
    if expected is None:
        return "focus"
    return "outing" if expected != "outing" else "focus"


def _is_correct(res: RouteResult, expected: Optional[str]) -> bool:
    if expected is None:
        return res.mode_changed is False
    return res.mode_changed is True and res.mode == expected


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="LLM 호출 없이 keyword path만 측정")
    ap.add_argument("--host", default=os.getenv("LLM_HOST", "192.168.100.230"),
                    help="Ollama 2호기 호스트 (env: LLM_HOST)")
    ap.add_argument("--fixture", default=str(FIXTURE))
    args = ap.parse_args()

    data = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    items = data["items"]

    reasoner = None if args.offline else OllamaReasoner(host=args.host, system_prompt=SYSTEM_PROMPT_V3)

    print("=" * 78)
    print(f"mode   : {'offline (keyword only)' if args.offline else f'online (ollama @ {args.host})'}")
    print(f"fixture: {args.fixture}")
    print(f"총 {len(items)}건")
    print("=" * 78)

    results: list[tuple[dict, RouteResult, bool, float]] = []
    t0 = time.monotonic()
    for idx, item in enumerate(items, 1):
        state = ModeState(initial=_pick_initial(item["expected_mode"]))
        router = ModeRouter(reasoner=reasoner, mode_state=state)

        t_i = time.monotonic()
        res = router.route(item["text"])
        dt = time.monotonic() - t_i
        ok = _is_correct(res, item["expected_mode"])
        results.append((item, res, ok, dt))

        mark = "PASS" if ok else "FAIL"
        exp = item["expected_mode"] or "None"
        got_mode = res.mode if res.mode_changed else "None"
        print(
            f"[{idx:2d}/{len(items)}] [{mark}] {item['id']:4s} path={res.path:8s} tier={res.tier} "
            f"| exp={exp:7s} got={got_mode:7s} action={res.action:13s} "
            f"{dt*1000:6.0f}ms | {item['text']}",
            flush=True,
        )
        tts = (res.tts_text or "").replace("\n", " ").strip()
        if len(tts) > 100:
            tts = tts[:100] + "…"
        print(f"           → tts: {tts!r}", flush=True)

    ok_count = sum(1 for _, _, ok, _ in results if ok)
    total = len(results)

    print()
    print(f"실행 시간: {time.monotonic() - t0:.1f}s")
    print(f"전체 정답률: {ok_count}/{total} = {ok_count/total*100:.1f}%")

    by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for item, _, ok, _ in results:
        by_cat[item["category"]][1] += 1
        if ok:
            by_cat[item["category"]][0] += 1
    print("\n카테고리별:")
    for cat in ["focus", "outing", "movie", "game", "negative"]:
        ok_c, tot_c = by_cat[cat]
        pct = ok_c / tot_c * 100 if tot_c else 0
        print(f"  {cat:10s}: {ok_c:2d}/{tot_c:2d} = {pct:5.1f}%")

    by_path: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for _, res, ok, _ in results:
        by_path[res.path][1] += 1
        if ok:
            by_path[res.path][0] += 1
    print("\n경로별 (router가 실제로 탄 path):")
    for p in ["keyword", "llm"]:
        ok_p, tot_p = by_path[p]
        pct = ok_p / tot_p * 100 if tot_p else 0
        print(f"  {p:10s}: {ok_p:2d}/{tot_p:2d} = {pct:5.1f}%")

    target = 0.85
    status = "타겟 통과" if ok_count / total >= target else "타겟 미달"
    print(f"\n85% 타겟: {status} ({ok_count/total*100:.1f}%)")
    return 0 if ok_count / total >= target else 1


if __name__ == "__main__":
    raise SystemExit(main())
