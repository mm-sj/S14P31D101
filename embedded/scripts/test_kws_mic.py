"""S14P31D101-144 · Step 5 — 마이크 실시간 키워드 감지 테스트
콜백 기반 비동기 오디오 + 노이즈 게이트 + AGC
"""

import sherpa_onnx
import sounddevice as sd
import numpy as np
import time
import threading
from collections import deque

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"
KEYWORDS_FILE = "config/kws/keywords.txt"

TARGET_RATE = 16000
CHUNK_MS = 100

# ═══════════════════════════════════════════
# 디스코드 스타일 오디오 설정
# ═══════════════════════════════════════════
NOISE_GATE_RMS = 0.005
AGC_TARGET_RMS = 0.15
AGC_MAX_GAIN = 10.0
AGC_ATTACK = 0.1
AGC_RELEASE = 0.01
AGC_INIT_GAIN = 3.0          # 초기 게인

# ═══════════════════════════════════════════
# 마이크 장치 자동 선택
# ═══════════════════════════════════════════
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
        MIC_DEVICE = usb_device
        MIC_RATE = TARGET_RATE
        print(f"\n선택: [{MIC_DEVICE}] {usb_info['name']} (16kHz 네이티브)")
    else:
        if pulse_device is not None:
            MIC_DEVICE = pulse_device
            MIC_RATE = TARGET_RATE
            print(f"\n선택: [{MIC_DEVICE}] pulse (PulseAudio 리샘플링, USB→16kHz)")
        else:
            MIC_DEVICE = sd.default.device[0]
            MIC_RATE = TARGET_RATE
            print(f"\n선택: [{MIC_DEVICE}] default (시스템 리샘플링)")
else:
    MIC_DEVICE = sd.default.device[0]
    MIC_RATE = TARGET_RATE
    print(f"\n선택: [{MIC_DEVICE}] default")

SAMPLES_PER_READ = int(CHUNK_MS / 1000 * MIC_RATE)
print()

# ═══════════════════════════════════════════
# 모델 로드
# ═══════════════════════════════════════════
print("KeywordSpotter 로드 중...")
t0 = time.time()

kws = sherpa_onnx.KeywordSpotter(
    tokens=f"{MODEL_DIR}/tokens.txt",
    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1.int8.onnx",
    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1.onnx",
    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1.int8.onnx",
    num_threads=2,
    keywords_file=KEYWORDS_FILE,
    keywords_score=5.0,
    keywords_threshold=0.05,
    num_trailing_blanks=2,
    max_active_paths=8,
    provider="cpu",
)

print(f"로드 완료: {time.time() - t0:.2f}s")

print("\n=== keywords.txt ===")
with open(KEYWORDS_FILE, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line:
            print(f"  {line}")

print(f"\n=== 오디오 처리 설정 ===")
print(f"  노이즈 게이트: RMS < {NOISE_GATE_RMS}")
print(f"  AGC 타겟 RMS:  {AGC_TARGET_RMS}")
print(f"  AGC 최대 증폭: x{AGC_MAX_GAIN}")

# ═══════════════════════════════════════════
# 콜백 기반 비동기 오디오 수집
# ═══════════════════════════════════════════
audio_queue = deque(maxlen=50)  # 최대 5초분 (100ms x 50), 오래된건 자동 드롭
queue_lock = threading.Lock()


def audio_callback(indata, frames, time_info, status):
    """오디오 스레드 — 마이크 데이터를 큐에 넣기만 한다 (빠르게 반환)."""
    with queue_lock:
        audio_queue.append(indata[:, 0].copy())


print()
print("=" * 50)
print("키워드 감지 시작 (Ctrl+C 종료)")
print("키워드: 자비스 / 멈춰 / 취소")
print("=" * 50)

stream = kws.create_stream()
detections = []
chunk_count = 0
last_level_time = 0
current_gain = AGC_INIT_GAIN

try:
    with sd.InputStream(
        device=MIC_DEVICE,
        channels=1,
        dtype="float32",
        samplerate=MIC_RATE,
        blocksize=SAMPLES_PER_READ,
        callback=audio_callback,
    ):
        print(f"마이크 열림: device={MIC_DEVICE}, sr={MIC_RATE}, chunk={CHUNK_MS}ms (콜백 비동기)\n")

        while True:
            # 큐에서 청크 꺼내기
            chunk = None
            with queue_lock:
                if audio_queue:
                    chunk = audio_queue.popleft()

            if chunk is None:
                time.sleep(0.005)  # 큐 비었으면 5ms 대기
                continue

            raw = chunk
            chunk_count += 1
            rms = np.sqrt(np.mean(raw ** 2))

            # ── 노이즈 게이트 ──
            if rms < NOISE_GATE_RMS:
                samples = np.zeros_like(raw)
                gate_status = "GATE"
            else:
                # ── AGC ──
                if rms > 1e-6:
                    target_gain = min(AGC_TARGET_RMS / rms, AGC_MAX_GAIN)
                else:
                    target_gain = current_gain

                if target_gain > current_gain:
                    current_gain += (target_gain - current_gain) * AGC_ATTACK
                else:
                    current_gain += (target_gain - current_gain) * AGC_RELEASE

                samples = np.clip(raw * current_gain, -1.0, 1.0).astype(np.float32)
                gate_status = "OPEN"

            # 모델에 오디오 전달 (빠름 — 버퍼링만)
            stream.accept_waveform(TARGET_RATE, samples)

            # 디코딩 (여기가 무거움, 하지만 오디오 수신은 콜백이 계속 함)
            while kws.is_ready(stream):
                kws.decode_stream(stream)
                result = kws.get_result(stream)
                if result:
                    ts = time.strftime("%H:%M:%S")
                    print(f"\n>>> [{ts}] 감지: {result}  (gain={current_gain:.1f}x)\n")
                    detections.append((ts, result))
                    kws.reset_stream(stream)

            # 1초마다 상태 출력
            now = time.time()
            if now - last_level_time >= 1.0:
                out_rms = np.sqrt(np.mean(samples ** 2))
                out_peak = np.max(np.abs(samples))
                bar_len = int(min(out_peak, 1.0) * 40)
                bar = "#" * bar_len + "-" * (40 - bar_len)
                with queue_lock:
                    q_depth = len(audio_queue)
                print(
                    f"  [audio] chunk={chunk_count:>6d}  "
                    f"in={rms:.4f}  gain={current_gain:.1f}x  "
                    f"out={out_rms:.4f}  [{bar}]  "
                    f"{gate_status}  q={q_depth}",
                    flush=True,
                )
                last_level_time = now

except KeyboardInterrupt:
    print(f"\n종료. 총 {len(detections)}회 감지")
    for ts, kw in detections:
        print(f"  [{ts}] {kw}")
