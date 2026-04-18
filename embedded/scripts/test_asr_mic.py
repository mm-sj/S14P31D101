"""모델이 실제로 무엇을 인식하는지 확인하는 ASR 디버그 도구.
마이크에 말하면 모델이 인식한 텍스트를 실시간으로 출력한다.
KWS와 동일한 AGC + 노이즈 게이트 적용.
"""

import sherpa_onnx
import sounddevice as sd
import numpy as np
import time
import threading
from collections import deque

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"
TARGET_RATE = 16000
CHUNK_MS = 100

# AGC 설정 (KWS와 동일)
NOISE_GATE_RMS = 0.005
AGC_TARGET_RMS = 0.15
AGC_MAX_GAIN = 10.0
AGC_ATTACK = 0.1
AGC_RELEASE = 0.01
AGC_INIT_GAIN = 3.0

# 마이크 선택 (USB 우선)
devices = sd.query_devices()
usb_device = None
pulse_device = None
for i, d in enumerate(devices):
    if d["max_input_channels"] > 0:
        if "usb" in d["name"].lower() or "jabra" in d["name"].lower():
            usb_device = i
        if d["name"].startswith("pulse"):
            pulse_device = i

if usb_device is not None:
    usb_info = sd.query_devices(usb_device)
    if int(usb_info["default_samplerate"]) == TARGET_RATE:
        MIC_DEVICE = usb_device
    elif pulse_device is not None:
        MIC_DEVICE = pulse_device
    else:
        MIC_DEVICE = sd.default.device[0]
else:
    MIC_DEVICE = sd.default.device[0]

mic_info = sd.query_devices(MIC_DEVICE)
print(f"마이크: [{MIC_DEVICE}] {mic_info['name']}")

# 스트리밍 ASR 생성 (같은 모델)
print("ASR 로드 중...")
recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1.int8.onnx",
    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1.onnx",
    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1.int8.onnx",
    tokens=f"{MODEL_DIR}/tokens.txt",
    num_threads=2,
    sample_rate=TARGET_RATE,
    feature_dim=80,
    provider="cpu",
    enable_endpoint_detection=True,
    rule1_min_trailing_silence=1.2,
    rule2_min_trailing_silence=0.8,
    rule3_min_utterance_length=5.0,
)

print("ASR 로드 완료")
print("=" * 50)
print("말하면 모델이 인식한 텍스트가 출력됩니다 (Ctrl+C 종료)")
print("'자비스', '멈춰', '취소' 등을 또박또박 말해보세요")
print("=" * 50)

SAMPLES_PER_READ = int(CHUNK_MS / 1000 * TARGET_RATE)

audio_queue = deque(maxlen=50)
queue_lock = threading.Lock()


def audio_callback(indata, frames, time_info, status):
    with queue_lock:
        audio_queue.append(indata[:, 0].copy())


current_gain = AGC_INIT_GAIN
asr_stream = recognizer.create_stream()
last_text = ""
segment_idx = 0

try:
    with sd.InputStream(
        device=MIC_DEVICE,
        channels=1,
        dtype="float32",
        samplerate=TARGET_RATE,
        blocksize=SAMPLES_PER_READ,
        callback=audio_callback,
    ):
        print(f"마이크 열림 (콜백 비동기)\n")

        while True:
            chunk = None
            with queue_lock:
                if audio_queue:
                    chunk = audio_queue.popleft()

            if chunk is None:
                time.sleep(0.005)
                continue

            raw = chunk
            rms = np.sqrt(np.mean(raw ** 2))

            # 노이즈 게이트 + AGC
            if rms < NOISE_GATE_RMS:
                samples = np.zeros_like(raw)
            else:
                if rms > 1e-6:
                    target_gain = min(AGC_TARGET_RMS / rms, AGC_MAX_GAIN)
                else:
                    target_gain = current_gain
                if target_gain > current_gain:
                    current_gain += (target_gain - current_gain) * AGC_ATTACK
                else:
                    current_gain += (target_gain - current_gain) * AGC_RELEASE
                samples = np.clip(raw * current_gain, -1.0, 1.0).astype(np.float32)

            asr_stream.accept_waveform(TARGET_RATE, samples)

            while recognizer.is_ready(asr_stream):
                recognizer.decode_stream(asr_stream)

            # 부분 결과 (타이핑 중처럼 실시간 표시)
            text = recognizer.get_result(asr_stream).strip()
            if text and text != last_text:
                print(f"\r  [{segment_idx}] 인식 중: {text}    ", end="", flush=True)
                last_text = text

            # 발화 끝 감지 (endpoint)
            if recognizer.is_endpoint(asr_stream):
                text = recognizer.get_result(asr_stream).strip()
                if text:
                    print(f"\r  [{segment_idx}] 최종: {text}                    ")
                    segment_idx += 1
                    last_text = ""
                recognizer.reset(asr_stream)

except KeyboardInterrupt:
    # 마지막 남은 텍스트
    text = recognizer.get_result(asr_stream).strip()
    if text:
        print(f"\r  [{segment_idx}] 최종: {text}                    ")
    print("\n종료")
