"""선응답 메시지를 미리 MP3로 생성하여 cache/ 에 저장.

사용법:
    uv run python -m tts.generate_cache
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from pathlib import Path

from tts.engine.engine import synthesize_to_file
from tts.engine.pre_response import all_messages

CACHE_DIR = Path(__file__).parent / "cache"


def _cache_key(category: str, text: str) -> str:
    """카테고리_해시 형태의 파일명 생성."""
    h = hashlib.md5(text.encode()).hexdigest()[:8]
    return f"{category}_{h}"


async def generate_all() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    messages = all_messages()
    print(f"총 {len(messages)}개 선응답 메시지 생성 시작")

    # 매니페스트: 텍스트 → 파일명 매핑
    manifest: dict[str, str] = {}

    for i, (category, text) in enumerate(messages, 1):
        key = _cache_key(category, text)
        out_path = CACHE_DIR / f"{key}.mp3"

        if out_path.exists():
            print(f"  [{i}/{len(messages)}] SKIP (cached): {text}")
        else:
            t0 = time.monotonic()
            await synthesize_to_file(text, out_path)
            elapsed = time.monotonic() - t0
            print(f"  [{i}/{len(messages)}] {elapsed:.1f}s: {text}")

        manifest[text] = str(out_path)

    # 매니페스트 저장 (Python dict 형태)
    manifest_path = CACHE_DIR / "manifest.py"
    lines = ["# Auto-generated — do not edit\n", "CACHE = {\n"]
    for text, path in manifest.items():
        lines.append(f'    {text!r}: {path!r},\n')
    lines.append("}\n")
    manifest_path.write_text("".join(lines))

    print(f"\n완료! {len(messages)}개 파일 → {CACHE_DIR}")
    print(f"매니페스트: {manifest_path}")


if __name__ == "__main__":
    asyncio.run(generate_all())
