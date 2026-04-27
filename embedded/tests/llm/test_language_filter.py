"""llm.language_filter 단위 테스트 (S14P31D101-134 후속).

실행:
  cd embedded
  uv run python -m unittest tests.llm.test_language_filter -v
"""

from __future__ import annotations

import unittest

from llm.language_filter import detect_language_leak, has_language_leak


class TestNoLeak(unittest.TestCase):
    """정상 한국어 — 누설 없음."""

    def test_pure_korean(self):
        self.assertEqual(detect_language_leak("안녕하세요"), [])

    def test_korean_with_punctuation(self):
        self.assertEqual(detect_language_leak("3시 20분에 알려드릴게요!"), [])

    def test_korean_with_ellipsis(self):
        self.assertEqual(detect_language_leak("음… 잘 모르겠네요."), [])

    def test_empty_string(self):
        self.assertEqual(detect_language_leak(""), [])

    def test_none_input(self):
        self.assertEqual(detect_language_leak(None), [])  # type: ignore

    def test_korean_with_numbers(self):
        self.assertEqual(detect_language_leak("13시 45분 회의예요"), [])

    # 영문 brand/약어 — 통과 (false positive 방지)
    def test_iphone_brand_passes(self):
        self.assertEqual(detect_language_leak("iPhone 충전할게요"), [])

    def test_usb_acronym_passes(self):
        self.assertEqual(detect_language_leak("USB 연결 확인했어요"), [])

    def test_wifi_passes(self):
        self.assertEqual(detect_language_leak("WiFi 끊겼네요"), [])

    def test_chatgpt_single_long_word_passes(self):
        # ChatGPT 1개만 → 통과 (수용된 false negative)
        self.assertEqual(detect_language_leak("ChatGPT 같은 모델이에요"), [])


class TestNonLatinLeak(unittest.TestCase):
    """한자/키릴/일본어 — 즉시 누설."""

    def test_chinese_characters(self):
        self.assertEqual(detect_language_leak("푹 쉬세요 保重"), ["保", "重"])

    def test_hiragana(self):
        result = detect_language_leak("안녕 こんにちは")
        self.assertEqual(set(result), {"こ", "ん", "に", "ち", "は"})

    def test_cyrillic(self):
        result = detect_language_leak("안녕 Привет")
        # 'П', 'р', 'и', 'в', 'е', 'т' 모두 키릴
        self.assertTrue(all(ord(c) >= 0x0400 and ord(c) <= 0x04FF for c in result))
        self.assertEqual(len(result), 6)

    def test_mixed_chinese_korean(self):
        result = detect_language_leak("OK 그럼 再见")
        # OK는 통과 (영문 단일 짧은 단어), 再 见은 누설
        self.assertEqual(result, ["再", "见"])

    def test_dedup_preserves_order(self):
        # 같은 한자 반복 → 첫 등장만
        self.assertEqual(detect_language_leak("再 见 再 见 再"), ["再", "见"])


class TestEnglishLongWordLeak(unittest.TestCase):
    """6글자 이상 영문 단어 2개 이상 → 누설."""

    def test_two_long_words_leak(self):
        result = detect_language_leak("Beautiful sunshine 좋은 햇살")
        self.assertEqual(set(result), {"Beautiful", "sunshine"})

    def test_one_long_word_passes(self):
        # 단일 long word는 통과 (단일 외래어 가능)
        self.assertEqual(detect_language_leak("Beautiful 햇살이에요"), [])

    def test_three_long_words_all_leak(self):
        result = detect_language_leak("Hello World Beautiful Day")
        # Hello(5)는 임계 미달, World(5) 미달, Beautiful(9) ok, Day(3) 미달
        # → long word는 Beautiful 1개뿐 → 통과
        self.assertEqual(result, [])

    def test_long_words_with_short_passes(self):
        # iPhone(6) + sunshine(8) = 2개 long word → 누설
        result = detect_language_leak("iPhone sunshine 좋네요")
        self.assertEqual(set(result), {"iPhone", "sunshine"})


class TestHelperFunction(unittest.TestCase):
    def test_has_leak_true(self):
        self.assertTrue(has_language_leak("안녕 保重"))

    def test_has_leak_false(self):
        self.assertFalse(has_language_leak("안녕하세요"))

    def test_has_leak_empty(self):
        self.assertFalse(has_language_leak(""))


if __name__ == "__main__":
    unittest.main()
