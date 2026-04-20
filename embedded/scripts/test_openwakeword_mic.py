"""S14P31D101-144 · openwakeword 버전 실시간 키워드 감지 테스트

test_kws_mic.py (sherpa-onnx KeywordSpotter)와 비교용.

특징:
    - openwakeword는 raw audio에 대해 robust하도록 증강 학습됨
    - Noise gate/AGC는 **기본 비활성화** (모델이 감지 실패 원인이 됨)
    - sherpa와 공정 비교용 전처리는 --preprocess 옵션으로 켤 수 있음

사용:
    uv run python scripts/test_openwakeword_mic.py                 # raw audio (권장)
    uv run python scripts/test_openwakeword_mic.py --preprocess    # noise gate + AGC
    uv run python scripts/test_openwakeword_mic.py --threshold 0.5 # 엄격한 감지
"""

import argparse
import sys
import time
import threading
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

MODEL_DIR = Path("voice/models/openwakeword")
JARVIS_MODEL = MODEL_DIR / "jarvis_ko.onnx"
MELSPEC_MODEL = MODEL_DIR / "melspectrogram.onnx"
EMBEDDING_MODEL = MODEL_DIR / "embedding_model.onnx"

TARGET_RATE = 16000
CHUNK_MS = 80  # openwakeword 내부 표준 1280 samples @ 16kHz
COOLDOWN = 1.5

# Discord 스타일 전처리 (--preprocess 시에만 사용)
NOISE_GATE_RMS = 0.005
AGC_TARGET_RMS = 0.15
AGC_MAX_GAIN = 10.0
AGC_ATTACK = 0.1
AGC_RELEASE = 0.01
AGC_INIT_GAIN = 3.0


def pick_device():
    """USB/Jabra 자동 선택. test_kws_mic.py와 동일 로직."""
    print("=== 오디오 장치 목록 ===")
    devices = sd.query_devices()
    usb_device = None
    pulse_device = None
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            marker = ""
            if "usb" in d["name"].lower() or "jabra" in d["name"].lower():
                usb_device = i
                marker = " <<< USB"
            if d["name"].startswith("pulse"):
                pulse_device = i
            if i == sd.default.device[0]:
                marker = marker or " (default)"
            print(f"  [{i}] {d['name']}  (in={d['max_input_channels']}ch, sr={d['default_samplerate']:.0f}){marker}")

    if usb_device is not None:
        usb_info = sd.query_devices(usb_device)
        if int(usb_info["default_samplerate"]) == TARGET_RATE:
            print(f"\n선택: [{usb_device}] {usb_info['name']} (16kHz 네이티브)")
            return usb_device
        if pulse_device is not None:
            print(f"\n선택: [{pulse_device}] pulse (PulseAudio 리샘플링)")
            return pulse_device
    default = sd.default.device[0]
    print(f"\n선택: [{default}] default")
    return default


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold", type=float, default=0.3)
    parser.add_argument("--preprocess", action="store_true",
                        help="Discord 스타일 noise gate + AGC 적용 (sherpa와 공정 비교용)")
    parser.add_argument("--device", type=int, default=None)
    args = parser.parse_args()

    mic_device = args.device if args.device is not None else pick_device()
    samples_per_read = int(CHUNK_MS / 1000 * TARGET_RATE)
    print()

    # 모델 로드
    print("openWakeWord 모델 로드 중...")
    t0 = time.time()
    from openwakeword import Model
    model = Model(
        wakeword_models=[str(JARVIS_MODEL)],
        inference_framework="onnx",
        melspec_model_path=str(MELSPEC_MODEL),
        embedding_model_path=str(EMBEDDING_MODEL),
    )
    print(f"로드 완료: {time.time() - t0:.2f}s")

    print("\n=== 감지 설정 ===")
    print(f"  모델:     {JARVIS_MODEL}")
    print(f"  임계값:   {args.threshold}")
    print(f"  Cooldown: {COOLDOWN}s")
    print(f"  전처리:   {'noise gate + AGC' if args.preprocess else '없음 (raw audio)'}")

    # 콜백 비동기 오디오 수집
    audio_queue = deque(maxlen=50)
    queue_lock = threading.Lock()

    def audio_callback(indata, frames, time_info, status):
        with queue_lock:
            audio_queue.append(indata[:, 0].copy())

    print()
    print("=" * 50)
    print("키워드 감지 시작 (Ctrl+C 종료)")
    print("키워드: 자비스")
    print("=" * 50)

    detections = []
    chunk_count = 0
    last_level_time = 0
    last_trigger_time = 0
    current_gain = AGC_INIT_GAIN

    try:
        with sd.InputStream(
            device=mic_device,
            channels=1,
            dtype="float32",
            samplerate=TARGET_RATE,
            blocksize=samples_per_read,
            callback=audio_callback,
        ):
            print(f"마이크 열림: device={mic_device}, sr={TARGET_RATE}, chunk={CHUNK_MS}ms\n")

            while True:
                chunk = None
                with queue_lock:
                    if audio_queue:
                        chunk = audio_queue.popleft()
                if chunk is None:
                    time.sleep(0.005)
                    continue

                raw = chunk
                chunk_count += 1
                rms = np.sqrt(np.mean(raw ** 2))
                gate_status = "RAW"

                # ── 선택적 전처리 ──
                if args.preprocess:
                    if rms < NOISE_GATE_RMS:
                        processed = np.zeros_like(raw)
                        gate_status = "GATE"
                    else:
                        if rms > 1e-6:
                            target_gain = min(AGC_TARGET_RMS / rms, AGC_MAX_GAIN)
                        else:
                            target_gain = current_gain
                        if target_gain > current_gain:
                            current_gain += (target_gain - current_gain) * AGC_ATTACK
                        else:
                            current_gain += (target_gain - current_gain) * AGC_RELEASE
                        processed = np.clip(raw * current_gain, -1.0, 1.0).astype(np.float32)
                        gate_status = "OPEN"
                else:
                    processed = raw  # openwakeword는 raw audio에 robust

                # float32 → int16
                samples_int16 = (processed * 32767).astype(np.int16)

                scores = model.predict(samples_int16)
                score = float(list(scores.values())[0])

                now = time.time()
                if score >= args.threshold and (now - last_trigger_time) > COOLDOWN:
                    last_trigger_time = now
                    ts = time.strftime("%H:%M:%S")
                    extra = f"  gain={current_gain:.1f}x" if args.preprocess else ""
                    print(f"\n>>> [{ts}] 감지: 자비스 (score={score:.3f}{extra})\n")
                    detections.append((ts, score))

                # 1초마다 상태 출력
                if now - last_level_time >= 1.0:
                    out_rms = np.sqrt(np.mean(processed ** 2))
                    out_peak = np.max(np.abs(processed))
                    bar_len = int(min(out_peak, 1.0) * 40)
                    bar = "#" * bar_len + "-" * (40 - bar_len)
                    with queue_lock:
                        q_depth = len(audio_queue)
                    gain_str = f"gain={current_gain:.1f}x  " if args.preprocess else ""
                    print(
                        f"  [audio] chunk={chunk_count:>6d}  "
                        f"in={rms:.4f}  {gain_str}"
                        f"out={out_rms:.4f}  score={score:.2f}  "
                        f"[{bar}]  {gate_status}  q={q_depth}",
                        flush=True,
                    )
                    last_level_time = now

    except KeyboardInterrupt:
        print(f"\n종료. 총 {len(detections)}회 감지")
        for ts, score in detections:
            print(f"  [{ts}] 자비스 (score={score:.3f})")


if __name__ == "__main__":
    main()
