"""tegrastats 라인 파싱 테스트.

실행:
    uv run python -m unittest tests.gpu.test_monitor_parser -v
"""
from __future__ import annotations

import unittest

from gpu.monitor import _GR3D_RE, _RAM_RE


SAMPLE_LINES = [
    "12-22-2025 RAM 2560/7620MB (lfb 8x4MB) SWAP 0/3810MB (cached 0MB) CPU [1%@1510,0%@1510] GR3D_FREQ 0% tj@49.0C",
    "12-22-2025 RAM 6255/7620MB (lfb 1x4MB) SWAP 0/3810MB (cached 0MB) CPU [12%@1510] GR3D_FREQ 99% tj@55.5C",
    "12-22-2025 RAM 1287/7620MB (lfb 9x4MB) SWAP 0/3810MB CPU [0%@729] GR3D_FREQ 0% tj@46.0C",
]


class TegrastatsRegex(unittest.TestCase):
    def test_ram_parse(self):
        m = _RAM_RE.search(SAMPLE_LINES[0])
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 2560)
        self.assertEqual(int(m.group(2)), 7620)

    def test_gr3d_parse(self):
        m = _GR3D_RE.search(SAMPLE_LINES[1])
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 99)

    def test_idle_line(self):
        ram = _RAM_RE.search(SAMPLE_LINES[2])
        gr = _GR3D_RE.search(SAMPLE_LINES[2])
        self.assertIsNotNone(ram)
        self.assertIsNotNone(gr)
        self.assertEqual(int(ram.group(1)), 1287)
        self.assertEqual(int(gr.group(1)), 0)


if __name__ == "__main__":
    unittest.main()
