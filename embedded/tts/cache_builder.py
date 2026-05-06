"""S14P31D101-327 옵션 B — 시연 직전 1회 실행으로 cache wav 채움.

manifest 읽어 각 텍스트를 edge-tts로 합성 → `<TTS_CACHE_DIR>/<hash>.mp3` 저장.

Idempotent: 이미 존재하는 hash 파일은 skip. 텍스트 변경 시 hash가 바뀌어 새 파일 생성
(이전 파일은 stale, 운영 영향 없음 — 정리는 별도 호출자가 결정).

운영 중에는 호출되지 않으며, 시연 직전(또는 manifest 갱신 시)에 다음으로 실행:
    cd embedded
    .venv/bin/python -m tts.cache_builder

ENV:
    TTS_CACHE_DIR — wav 저장 위치 (default: <repo>/embedded/tts/cache_demo)
"""

from __future__ import annotations

import asyncio
import logging
import sys

from tts.cache_manifest import all_entries, cache_dir
from tts.engine.engine import synthesize_to_file

logger = logging.getLogger("cache_builder")


async def build() -> tuple[int, int]:
    """매니페스트 전체를 사전 합성. (built, skipped) 쌍 반환."""
    target = cache_dir()
    target.mkdir(parents=True, exist_ok=True)

    built = 0
    skipped = 0
    for text, h in all_entries():
        path = target / f"{h}.mp3"
        if path.exists() and path.stat().st_size > 0:
            skipped += 1
            logger.info(f"skip  {h} {text!r}")
            continue
        logger.info(f"build {h} {text!r}")
        await synthesize_to_file(text, path)
        built += 1
    return built, skipped


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    target = cache_dir()
    logger.info(f"cache_dir: {target}")
    built, skipped = asyncio.run(build())
    logger.info(f"done — built={built} skipped={skipped} total={built + skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
