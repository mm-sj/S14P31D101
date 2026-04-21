"""llm.validation 단위 테스트 (S14P31D101-133).

실행:
  cd embedded
  uv run python -m unittest tests.llm.test_validation -v
"""

from __future__ import annotations

import unittest

from llm.validation import (
    FALLBACK_RESPONSE,
    extract_json_text,
    validate_response,
    validate_response_with_status,
)


class ExtractJsonText(unittest.TestCase):
    def test_bare_json(self):
        raw = '{"action":"speak_only","tts_text":"안녕하세요!","priority":1}'
        self.assertEqual(extract_json_text(raw), raw)

    def test_markdown_fenced_json(self):
        raw = '```json\n{"action":"home","arm":"both","priority":3}\n```'
        self.assertEqual(
            extract_json_text(raw),
            '{"action":"home","arm":"both","priority":3}',
        )

    def test_markdown_fenced_plain(self):
        raw = '여기 결과입니다:\n```\n{"action":"wave_hand"}\n```'
        self.assertEqual(extract_json_text(raw), '{"action":"wave_hand"}')

    def test_text_prefix_suffix(self):
        raw = '좋아요, 판단 결과는 {"action":"speak_only","priority":1} 입니다.'
        self.assertEqual(
            extract_json_text(raw),
            '{"action":"speak_only","priority":1}',
        )

    def test_missing_closing_brace(self):
        raw = '{"action":"home","arm":"both","priority":3'
        out = extract_json_text(raw)
        self.assertIsNotNone(out)
        self.assertTrue(out.endswith("}"))

    def test_empty_and_none(self):
        self.assertIsNone(extract_json_text(""))
        self.assertIsNone(extract_json_text("   "))
        self.assertIsNone(extract_json_text(None))  # type: ignore[arg-type]
        self.assertIsNone(extract_json_text("설명만 있고 JSON 없음"))

    def test_multiple_code_blocks_picks_last(self):
        raw = (
            '```json\n{"action":"speak_only"}\n```\n'
            '다시 생각해봤는데:\n```json\n{"action":"home","arm":"both"}\n```'
        )
        self.assertEqual(
            extract_json_text(raw),
            '{"action":"home","arm":"both"}',
        )


class ValidateResponse(unittest.TestCase):
    # 정상 경로 — 12액션 전 범위에서 스키마 통과
    def test_valid_pick_and_place(self):
        raw = (
            '{"action":"pick_and_place","target_object":"obj_001",'
            '"arm":"left","destination":"home","tts_text":"컵 정리할게요!","priority":3}'
        )
        out = validate_response(raw)
        self.assertEqual(out["action"], "pick_and_place")
        self.assertEqual(out["target_object"], "obj_001")
        self.assertEqual(out["arm"], "left")
        self.assertEqual(out["priority"], 3)

    def test_valid_mode_switch_all_destinations(self):
        for dest in ["focus", "outing", "movie", "game"]:
            with self.subTest(destination=dest):
                raw = (
                    f'{{"action":"mode_switch","target_object":null,"arm":null,'
                    f'"destination":"{dest}","tts_text":"{dest} 모드로 전환할게요!","priority":2}}'
                )
                out = validate_response(raw)
                self.assertEqual(out["action"], "mode_switch")
                self.assertEqual(out["destination"], dest)

    # 오염 입력 — 추출기 동작
    def test_markdown_wrapped_input_parses(self):
        raw = '```json\n{"action":"speak_only","tts_text":"네!","priority":1}\n```'
        out = validate_response(raw)
        self.assertEqual(out["action"], "speak_only")
        self.assertEqual(out["tts_text"], "네!")

    def test_text_prefix_input_parses(self):
        raw = (
            '판단 결과입니다:\n'
            '{"action":"wave_hand","target_object":null,"arm":"right",'
            '"destination":null,"tts_text":"안녕하세요!","priority":1}'
        )
        out = validate_response(raw)
        self.assertEqual(out["action"], "wave_hand")
        self.assertEqual(out["arm"], "right")

    def test_missing_closing_brace_recovered(self):
        raw = '{"action":"home","target_object":null,"arm":"both","destination":null,"tts_text":"홈 포지션!","priority":3'
        out = validate_response(raw)
        self.assertEqual(out["action"], "home")
        self.assertEqual(out["arm"], "both")

    # 실패 → fallback
    def test_invalid_action_falls_back(self):
        raw = '{"action":"fly_to_moon","tts_text":"가즈아","priority":1}'
        out = validate_response(raw)
        self.assertEqual(out, dict(FALLBACK_RESPONSE))

    def test_mode_switch_invalid_destination_falls_back(self):
        raw = (
            '{"action":"mode_switch","target_object":null,"arm":null,'
            '"destination":"sleep","tts_text":"수면 모드!","priority":2}'
        )
        out = validate_response(raw)
        self.assertEqual(out, dict(FALLBACK_RESPONSE))

    def test_unparseable_text_falls_back(self):
        out = validate_response("판단 결과는 pick_and_place 입니다.")
        self.assertEqual(out, dict(FALLBACK_RESPONSE))

    def test_empty_input_falls_back(self):
        self.assertEqual(validate_response(""), dict(FALLBACK_RESPONSE))
        self.assertEqual(validate_response("   "), dict(FALLBACK_RESPONSE))

    def test_json_not_object_falls_back(self):
        raw = '["pick_and_place", "obj_001"]'
        out = validate_response(raw)
        self.assertEqual(out, dict(FALLBACK_RESPONSE))

    # clamp 동작 — fallback 가지 않고 정규화
    def test_invalid_arm_clamped_to_none(self):
        raw = (
            '{"action":"pick_and_place","target_object":"obj_001","arm":"middle",'
            '"destination":"home","tts_text":"옮길게요!","priority":3}'
        )
        out = validate_response(raw)
        self.assertEqual(out["action"], "pick_and_place")
        self.assertIsNone(out["arm"])

    def test_priority_out_of_range_clamped_to_one(self):
        for bad in [0, 9, 99, -1, None, "3"]:
            with self.subTest(priority=bad):
                raw = (
                    f'{{"action":"speak_only","target_object":null,"arm":null,'
                    f'"destination":null,"tts_text":"응!","priority":{bad!r}}}'.replace("'", '"')
                )
                out = validate_response(raw)
                self.assertEqual(out["action"], "speak_only")
                self.assertEqual(out["priority"], 1)

    def test_missing_optional_fields_defaulted(self):
        raw = '{"action":"home","arm":"both","priority":3,"tts_text":"홈으로!"}'
        out = validate_response(raw)
        self.assertEqual(out["action"], "home")
        self.assertIsNone(out["target_object"])
        self.assertIsNone(out["destination"])

    def test_non_string_tts_text_coerced_to_empty(self):
        raw = '{"action":"home","arm":"both","tts_text":null,"priority":3}'
        out = validate_response(raw)
        self.assertEqual(out["tts_text"], "")

    # known_objects 검증
    def test_unknown_target_for_action_falls_back(self):
        raw = (
            '{"action":"pick_and_place","target_object":"obj_ghost","arm":"left",'
            '"destination":"home","tts_text":"옮길게요","priority":3}'
        )
        out = validate_response(raw, known_objects={"obj_001", "obj_002"})
        self.assertEqual(out, dict(FALLBACK_RESPONSE))

    def test_unknown_target_for_targetless_action_normalized_to_none(self):
        raw = (
            '{"action":"speak_only","target_object":"obj_ghost","arm":null,'
            '"destination":null,"tts_text":"네","priority":1}'
        )
        out = validate_response(raw, known_objects={"obj_001"})
        self.assertEqual(out["action"], "speak_only")
        self.assertIsNone(out["target_object"])

    def test_known_target_passes(self):
        raw = (
            '{"action":"pick_and_place","target_object":"obj_001","arm":"left",'
            '"destination":"home","tts_text":"옮길게요","priority":3}'
        )
        out = validate_response(raw, known_objects={"obj_001", "obj_002"})
        self.assertEqual(out["target_object"], "obj_001")


class ValidateResponseWithStatus(unittest.TestCase):
    """S14P31D101-134: reason.py retry 판단용 (dict, is_valid) 튜플 API."""

    def test_valid_input_returns_true(self):
        raw = '{"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"네!","priority":1}'
        obj, is_valid = validate_response_with_status(raw)
        self.assertTrue(is_valid)
        self.assertEqual(obj["action"], "speak_only")

    def test_invalid_input_returns_false_and_fallback(self):
        obj, is_valid = validate_response_with_status("not json at all")
        self.assertFalse(is_valid)
        self.assertEqual(obj, dict(FALLBACK_RESPONSE))

    def test_invalid_action_returns_false(self):
        raw = '{"action":"fly_to_moon","tts_text":"go","priority":1}'
        obj, is_valid = validate_response_with_status(raw)
        self.assertFalse(is_valid)
        self.assertEqual(obj, dict(FALLBACK_RESPONSE))

    def test_clamp_does_not_flip_is_valid(self):
        raw = '{"action":"speak_only","arm":"middle","priority":99,"tts_text":"응","target_object":null,"destination":null}'
        obj, is_valid = validate_response_with_status(raw)
        self.assertTrue(is_valid)
        self.assertIsNone(obj["arm"])
        self.assertEqual(obj["priority"], 1)


if __name__ == "__main__":
    unittest.main()
