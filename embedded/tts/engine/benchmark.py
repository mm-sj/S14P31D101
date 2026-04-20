"""선응답 재생 벤치마크 — 캐시 로드 → 재생 완료까지 시간 측정."""

import time
from tts.engine.pre_response import pick_pre_response_cached
from tts.engine.player import play_file

CATEGORIES = ["default", "greeting", "action"]
ROUNDS = 2

print("=" * 50)
print("선응답 재생 벤치마크")
print("=" * 50)

times = []
for cat in CATEGORIES:
    for r in range(ROUNDS):
        text, path = pick_pre_response_cached(cat)
        t0 = time.monotonic()
        play_file(path)
        elapsed = time.monotonic() - t0
        times.append(elapsed)
        print(f"[{cat}/{r+1}] {elapsed:.3f}s — {text}")

print("=" * 50)
print(f"평균 재생 시간: {sum(times)/len(times):.3f}s")
print(f"최소: {min(times):.3f}s / 최대: {max(times):.3f}s")
