"""마이크 입력을 여러 컨슈머에게 동시 분배하는 버스 (threading 기반).

sounddevice InputStream 콜백 스레드에서 publish가 호출되고,
구독자 스레드들(Sherpa, VAD 등)은 각자의 큐에서 블로킹 get()으로 소비합니다.

큐가 가득 차면 가장 오래된 청크부터 버립니다(실시간성 우선).
"""
from __future__ import annotations

import logging
import queue

logger = logging.getLogger("voice.audio_bus")


class AudioBus:
    """마이크 오디오 청크를 여러 구독자에게 분배합니다.

    사용 예시::

        bus = AudioBus()
        sherpa_q = bus.subscribe()
        vad_q = bus.subscribe()

        # sounddevice 콜백 (오디오 스레드)
        def on_audio(indata, frames, time_info, status):
            bus.publish(bytes(indata))

        # 컨슈머 (별도 스레드)
        def sherpa_loop():
            while not stop_event.is_set():
                try:
                    chunk = sherpa_q.get(timeout=0.1)
                except queue.Empty:
                    continue
                process(chunk)
    """

    def __init__(self, queue_size: int = 100) -> None:
        """
        Args:
            queue_size: 구독자 1명당 큐 최대 크기.
        """
        self._queues: list[queue.Queue[bytes]] = []
        self._queue_size = queue_size

    def subscribe(self) -> queue.Queue[bytes]:
        """새 구독 큐를 만들고 반환합니다."""
        q: queue.Queue[bytes] = queue.Queue(maxsize=self._queue_size)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[bytes]) -> None:
        """구독을 해제합니다."""
        if q in self._queues:
            self._queues.remove(q)

    def publish(self, chunk: bytes) -> None:
        """모든 구독자에게 청크를 전달합니다.

        큐가 가득 찬 구독자에게는 가장 오래된 청크를 버리고 새 청크를 넣습니다.
        sounddevice 콜백에서 직접 호출 가능(논블로킹).
        """
        queues = list(self._queues)  # 반복 중 변경 대비 스냅샷
        for q in queues:
            if q.full():
                try:
                    q.get_nowait()  # 오래된 것 폐기
                except queue.Empty:
                    pass
            try:
                q.put_nowait(chunk)
            except queue.Full:
                logger.warning("audio queue still full after drop, chunk lost")
