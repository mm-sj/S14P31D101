"""vision.perception_bus 단위 테스트.

실행:
    cd embedded
    uv run python -m unittest tests.vision.test_perception_bus -v
"""
from __future__ import annotations

import time
import unittest

from vision.perception_bus import PerceptionBus


class InitialState(unittest.TestCase):
    def test_latest_and_age_are_none_before_publish(self):
        bus = PerceptionBus()
        self.assertIsNone(bus.latest())
        self.assertIsNone(bus.latest(stale_after=1.0))
        self.assertIsNone(bus.age_seconds())


class Publish(unittest.TestCase):
    def test_latest_reflects_published_value(self):
        bus = PerceptionBus()
        payload = {"objects": [{"label": "cup", "score": 0.9}]}
        bus.publish(payload)

        self.assertEqual(bus.latest(), payload)

    def test_latest_returns_most_recent(self):
        bus = PerceptionBus()
        bus.publish({"v": 1})
        bus.publish({"v": 2})
        self.assertEqual(bus.latest(), {"v": 2})


class Staleness(unittest.TestCase):
    def test_within_stale_window_returns_value(self):
        bus = PerceptionBus()
        bus.publish({"v": 1})
        # 충분히 큰 stale_after는 살아있어야 함
        self.assertEqual(bus.latest(stale_after=5.0), {"v": 1})

    def test_exceeds_stale_window_returns_none(self):
        bus = PerceptionBus()
        bus.publish({"v": 1})
        time.sleep(0.05)
        self.assertIsNone(bus.latest(stale_after=0.01))


class Age(unittest.TestCase):
    def test_age_increases_after_publish(self):
        bus = PerceptionBus()
        bus.publish({"v": 1})
        a1 = bus.age_seconds()
        time.sleep(0.02)
        a2 = bus.age_seconds()

        self.assertIsNotNone(a1)
        self.assertIsNotNone(a2)
        self.assertGreaterEqual(a2, a1)
        self.assertGreater(a2, 0.0)


if __name__ == "__main__":
    unittest.main()
