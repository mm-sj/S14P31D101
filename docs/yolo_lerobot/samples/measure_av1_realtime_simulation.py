#!/usr/bin/env python3
"""실시간 추론에서 av1 round-trip 시뮬레이션 cost 측정.

질문: 학습 영상이 av1 2번 압축됐다 → 추론도 똑같이 av1 2번 거치게 강제하면
      분포 차이가 사라지지 않을까?

이론적으로는 맞음. 실제 cost 측정:
  (a) 단일 frame av1 인코딩 latency (keyframe-only, no GOP)
  (b) 단일 frame av1 디코딩 latency
  (c) 30Hz budget (33.3ms) 내 가능한지

비교: cv2.resize on-the-fly = 0.33ms (Phase 2 측정).
"""
from __future__ import annotations
import io
import statistics
import time
from pathlib import Path

import av
import cv2
import numpy as np

OUT = Path(__file__).resolve().parent
MP4 = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
ROI = (80, 80, 480, 360)
TARGET_HW = (480, 640)


def read_one_frame() -> np.ndarray:
    with av.open(str(MP4)) as c:
        for fr in c.decode(c.streams.video[0]):
            return fr.to_ndarray(format="bgr24")


def cv2_crop_resize(frame: np.ndarray) -> np.ndarray:
    rx, ry, rw, rh = ROI
    return cv2.resize(frame[ry:ry+rh, rx:rx+rw],
                      (TARGET_HW[1], TARGET_HW[0]),
                      cv2.INTER_LINEAR)


def av1_roundtrip(frame: np.ndarray, codec: str = "libaom-av1",
                  crf: int = 30, cpu_used: int = 8) -> np.ndarray:
    """단일 frame을 av1로 인코딩 후 다시 디코딩 (in-memory)."""
    # Encode
    enc_buf = io.BytesIO()
    enc_container = av.open(enc_buf, mode="w", format="mp4")
    enc_stream = enc_container.add_stream(codec, rate=30)
    enc_stream.width = frame.shape[1]
    enc_stream.height = frame.shape[0]
    enc_stream.pix_fmt = "yuv420p"
    enc_stream.options = {"crf": str(crf), "cpu-used": str(cpu_used)}

    vf = av.VideoFrame.from_ndarray(frame, format="bgr24")
    for packet in enc_stream.encode(vf):
        enc_container.mux(packet)
    for packet in enc_stream.encode():
        enc_container.mux(packet)
    enc_container.close()

    # Decode
    enc_buf.seek(0)
    dec_container = av.open(enc_buf, mode="r")
    out = None
    for fr in dec_container.decode(dec_container.streams.video[0]):
        out = fr.to_ndarray(format="bgr24")
        break
    dec_container.close()
    return out


def h264_roundtrip(frame: np.ndarray) -> np.ndarray:
    """비교: h264 round-trip (더 빠른 codec)."""
    return av1_roundtrip(frame, codec="libx264", crf=23, cpu_used=8)


def bench(name: str, fn, *args, iters: int = 5):
    # warmup
    for _ in range(2):
        fn(*args)
    times = []
    for _ in range(iters):
        t = time.perf_counter()
        fn(*args)
        times.append((time.perf_counter() - t) * 1000)
    mean, med = statistics.mean(times), statistics.median(times)
    mn, mx = min(times), max(times)
    print(f"  {name:38s}: mean={mean:8.2f} ms  median={med:8.2f}  "
          f"min={mn:7.2f}  max={mx:7.2f}  (n={iters})")
    return mean


def main():
    frame = read_one_frame()
    print(f"frame {frame.shape}")
    print(f"30Hz budget: 33.33 ms / frame")
    print(f"20Hz budget: 50.00 ms / frame")
    print(f"15Hz budget: 66.67 ms / frame\n")
    print("[현재 후보 — Phase 2 측정]")
    bench("cv2 crop+resize (on-the-fly)", cv2_crop_resize, frame, iters=30)

    print("\n[추가 측정 — 실시간 av1 simulation]")
    bench("av1 round-trip (cpu-used=8, crf=30)", av1_roundtrip, frame, iters=5)
    print("\n[참고 — 더 빠른 codec h264]")
    bench("h264 round-trip (crf=23, fast)", h264_roundtrip, frame, iters=5)

    # 결과 결합한 후보 latency
    print("\n[학습-추론 분포 차이 vs 실시간 latency trade-off]")
    print("  옵션 (가) offline pre-processed + cv2 추론    : av1 학습 2번 / 추론 0번 → ratio 0.735")
    print("                                                 : 추론 latency 0.3 ms ✓")
    print("  옵션 (나) on-the-fly cv2 학습+추론           : av1 학습 1번 / 추론 0번 → ratio < 0.7 추정")
    print("                                                 : 추론 latency 0.3 ms ✓ (Codex 권장)")
    print("  옵션 (다) av1 simulation (학습=추론 강제 일치) : av1 학습 2번 / 추론 2번 → ratio ≈ 0")
    print("                                                 : 추론 latency = 위 측정값")


if __name__ == "__main__":
    main()
