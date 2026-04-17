"""전체 파이프라인 테스트 — 선응답 + LLM + 실제 TTS."""

import asyncio

from tts.cold_start_absorber import handle_command

CONTEXT = {
    "objects": [
        {"object_id": "obj_001", "name": "컵", "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05}},
    ],
    "posture": {"neck_angle": 15.0, "neck_duration_min": 5},
    "person": {"detected": True},
}


async def main():
    result = await handle_command("컵 치워줘", CONTEXT, "action")
    print("=== 결과 ===")
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
