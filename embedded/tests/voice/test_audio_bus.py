"""voice.audio_bus 단위 테스트.

실행:
    cd embedded
    uv run python -m unittest tests.voice.test_audio_bus -v
"""
from __future__ import annotations

import queue
import unittest

from voice.audio_bus import AudioBus


class FanOut(unittest.TestCase):
    def test_two_subscribers_receive_same_chunk(self):
        bus = AudioBus()
        q1 = bus.subscribe()
        q2 = bus.subscribe()

        bus.publish(b"chunk-A")
        bus.publish(b"chunk-B")

        self.assertEqual(q1.get_nowait(), b"chunk-A")
        self.assertEqual(q1.get_nowait(), b"chunk-B")
        self.assertEqual(q2.get_nowait(), b"chunk-A")
        self.assertEqual(q2.get_nowait(), b"chunk-B")


class Overflow(unittest.TestCase):
    def test_oldest_chunk_dropped_when_queue_full(self):
        bus = AudioBus(queue_size=3)
        q = bus.subscribe()

        bus.publish(b"1")
        bus.publish(b"2")
        bus.publish(b"3")
        bus.publish(b"4")  # 큐 가득 → "1" 폐기 후 "4" 삽입

        remaining: list[bytes] = []
        while True:
            try:
                remaining.append(q.get_nowait())
            except queue.Empty:
                break

        self.assertEqual(remaining, [b"2", b"3", b"4"])


class Unsubscribe(unittest.TestCase):
    def test_no_chunks_after_unsubscribe(self):
        bus = AudioBus()
        q = bus.subscribe()

        bus.publish(b"before")
        bus.unsubscribe(q)
        bus.publish(b"after")

        self.assertEqual(q.get_nowait(), b"before")
        with self.assertRaises(queue.Empty):
            q.get_nowait()


class NoSubscribers(unittest.TestCase):
    def test_publish_with_no_subscribers_is_noop(self):
        bus = AudioBus()
        # 예외 없이 통과해야 함
        bus.publish(b"orphan")


if __name__ == "__main__":
    unittest.main()
