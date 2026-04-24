"""S14P31D101-144 · 하이브리드 키워드 감지
- KWS: 멈춰/취소 (빠른 직접 감지)
- ASR + Levenshtein 퍼지 매칭: 자비스 (외래어, 모델이 들쭉날쭉 인식)
- 공통: 콜백 비동기 오디오 + AGC + 노이즈 게이트
"""

import sherpa_onnx
import sounddevice as sd
import numpy as np
import time
import threading
import difflib
from collections import deque
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from network.client import JabisClient

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"
KWS_KEYWORDS_FILE = "config/kws/keywords.txt"

TARGET_RATE = 16000
CHUNK_MS = 100

# ═══════════════════════════════════════════
# 퍼지 매칭 대상 키워드 (KWS로 안 잡히는 외래어 등)
# ═══════════════════════════════════════════
FUZZY_KEYWORDS = {
    "자비스": {
        # 오늘 추가 관측: 자로수
        "variants": [
            "자비스", "자비세", "자디세", "자비쌤", "자두세", "자비시",
            "재비스", "저비스", "자존스", "자비우스", "자로수",
        ],
        "ratio_threshold": 0.55,  # 자로수(ratio 0.33~) 커버 위해 살짝 완화
        "min_len": 2,
        "max_len": 12,
        "substring_ok": True,
    },
    "멈춰": {
        # 관측 오인식 누적: 맘차/남창/남차/왕창/멍청/남자/범차/맘처럼
        "variants": [
            "멈춰", "멈쳐", "맘차", "맘춰", "남차", "남창", "왕창", "범쳐",
            "멍청", "남자", "멈자", "맘처럼", "범차",
        ],
        "ratio_threshold": 0.6,
        "min_len": 2,
        "max_len": 5,
        "substring_ok": False,
    },
    "취소": {
        # 관측 오인식 누적: 지수/주사/주소/취해서/주휴수
        "variants": ["취소", "취쇼", "쥐소", "취수", "주소", "지수", "주사", "주휴수"],
        "ratio_threshold": 0.55,
        "min_len": 2,
        "max_len": 5,
        "substring_ok": False,
    },
}

# ═══════════════════════════════════════════
# AGC 설정
# ═══════════════════════════════════════════
NOISE_GATE_RMS = 0.005
AGC_TARGET_RMS = 0.15
AGC_MAX_GAIN = 10.0
AGC_ATTACK = 0.1
AGC_RELEASE = 0.01
AGC_INIT_GAIN = 3.0

# ═══════════════════════════════════════════
# 마이크 장치 선택
# ═══════════════════════════════════════════
print("=== 오디오 장치 ===")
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
        MIC_RATE = TARGET_RATE
    elif pulse_device is not None:
        MIC_DEVICE = pulse_device
        MIC_RATE = TARGET_RATE
    else:
        MIC_DEVICE = sd.default.device[0]
        MIC_RATE = TARGET_RATE
else:
    MIC_DEVICE = sd.default.device[0]
    MIC_RATE = TARGET_RATE

mic_info = sd.query_devices(MIC_DEVICE)
print(f"선택: [{MIC_DEVICE}] {mic_info['name']}")

SAMPLES_PER_READ = int(CHUNK_MS / 1000 * MIC_RATE)

# ═══════════════════════════════════════════
# KWS 로드
# ═══════════════════════════════════════════
print("\nKWS 로드 중...")
t0 = time.time()
kws = sherpa_onnx.KeywordSpotter(
    tokens=f"{MODEL_DIR}/tokens.txt",
    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1.int8.onnx",
    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1.onnx",
    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1.int8.onnx",
    num_threads=2,
    keywords_file=KWS_KEYWORDS_FILE,
    keywords_score=5.0,
    keywords_threshold=0.05,
    num_trailing_blanks=2,
    max_active_paths=8,
    provider="cpu",
)
print(f"  KWS 로드 완료: {time.time() - t0:.2f}s")

# ═══════════════════════════════════════════
# ASR 로드 (퍼지 매칭용)
# ═══════════════════════════════════════════
print("\nASR 로드 중...")
t0 = time.time()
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
    rule1_min_trailing_silence=2.0,   # 2초 무음 → 발화 끝 (충분한 컨텍스트 확보)
    rule2_min_trailing_silence=1.2,
    rule3_min_utterance_length=8.0,
)
print(f"  ASR 로드 완료: {time.time() - t0:.2f}s")

print("\n=== keywords.txt (KWS) ===")
with open(KWS_KEYWORDS_FILE, encoding="utf-8") as f:
    for line in f:
        if line.strip():
            print(f"  {line.rstrip()}")

print("\n=== 퍼지 매칭 대상 (ASR) ===")
for kw, cfg in FUZZY_KEYWORDS.items():
    print(f"  {kw}: variants={cfg['variants']} ratio≥{cfg['ratio_threshold']}")


# ═══════════════════════════════════════════
# 퍼지 매칭 함수
# ═══════════════════════════════════════════
def fuzzy_match(text: str) -> tuple[str, float, str] | None:
    """ASR 텍스트가 어떤 키워드에 근접한지 반환. (keyword, ratio, matched_variant) or None"""
    text = text.strip()
    # 구두점/공백 제거한 순수 음소 비교용
    text_clean = "".join(c for c in text if c.isalnum())
    if not text_clean:
        return None

    best_kw = None
    best_ratio = 0.0
    best_variant = ""

    for kw, cfg in FUZZY_KEYWORDS.items():
        if len(text_clean) < cfg["min_len"]:
            continue
        if len(text_clean) > cfg.get("max_len", 999):
            continue  # 너무 긴 발화는 스킵 (위양성 방지)
        substring_ok = cfg.get("substring_ok", False)

        for variant in cfg["variants"]:
            if substring_ok and variant in text_clean:
                ratio = 1.0
            else:
                ratio = difflib.SequenceMatcher(None, text_clean, variant).ratio()
            if ratio > best_ratio and ratio >= cfg["ratio_threshold"]:
                best_ratio = ratio
                best_kw = kw
                best_variant = variant

    return (best_kw, best_ratio, best_variant) if best_kw else None


# ═══════════════════════════════════════════
# 오디오 콜백 (비동기)
# ═══════════════════════════════════════════
audio_queue = deque(maxlen=50)
queue_lock = threading.Lock()


def audio_callback(indata, frames, time_info, status):
    with queue_lock:
        audio_queue.append(indata[:, 0].copy())


print()
print("=" * 50)
print("하이브리드 키워드 감지 시작 (Ctrl+C 종료)")
print("KWS: 멈춰 / 취소 (즉시, 직접 토큰 매칭)")
print("ASR+퍼지: 자비스 / 멈춰 / 취소 (발화 끝난 후, 퍼지)")
print("=" * 50)

kws_stream = kws.create_stream()
asr_stream = recognizer.create_stream()

detections = []
chunk_count = 0
last_level_time = 0
current_gain = AGC_INIT_GAIN
last_asr_partial = ""

ws_client = JabisClient()
ws_client.start()

try:
    with sd.InputStream(
        device=MIC_DEVICE,
        channels=1,
        dtype="float32",
        samplerate=MIC_RATE,
        blocksize=SAMPLES_PER_READ,
        callback=audio_callback,
    ):
        print(f"마이크 열림 (device={MIC_DEVICE}, sr={MIC_RATE})\n")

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

            # 노이즈 게이트 + AGC
            if rms < NOISE_GATE_RMS:
                samples = np.zeros_like(raw)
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
                samples = np.clip(raw * current_gain, -1.0, 1.0).astype(np.float32)
                gate_status = "OPEN"

            # KWS 처리
            kws_stream.accept_waveform(TARGET_RATE, samples)
            while kws.is_ready(kws_stream):
                kws.decode_stream(kws_stream)
                result = kws.get_result(kws_stream)
                if result:
                    ts = time.strftime("%H:%M:%S")
                    print(f"[{ts}] [KWS] 감지: {result}  (gain={current_gain:.1f}x)", flush=True)
                    detections.append((ts, "KWS", result, 1.0))
                    if result == "멈춰":
                        ws_client.send_estop(reason="[KWS Direct] 멈춰 키워드 감지됨")
                    kws.reset_stream(kws_stream)

            # ASR 처리 (퍼지 매칭용)
            asr_stream.accept_waveform(TARGET_RATE, samples)
            while recognizer.is_ready(asr_stream):
                recognizer.decode_stream(asr_stream)

            # 발화 끝 감지 시 최종 텍스트로 퍼지 매칭
            if recognizer.is_endpoint(asr_stream):
                final = recognizer.get_result(asr_stream).strip()
                if final:
                    match = fuzzy_match(final)
                    ts = time.strftime("%H:%M:%S")
                    if match:
                        kw, ratio, variant = match
                        print(f"[{ts}] [FUZZY] 감지: {kw} (텍스트='{final}', 매칭='{variant}', ratio={ratio:.2f})", flush=True)
                        detections.append((ts, "FUZZY", kw, ratio))
                        if kw == "멈춰":
                            ws_client.send_estop(reason=f"[FUZZY ASR] 멈춰 감지 (원문: '{final}')")
                    else:
                        print(f"[{ts}] [ASR] 최종: '{final}' (매칭 없음)", flush=True)
                recognizer.reset(asr_stream)

            # 2초마다 상태 (간결하게)
            now = time.time()
            if now - last_level_time >= 2.0:
                peak = np.max(np.abs(samples))
                bar_len = int(min(peak, 1.0) * 20)
                bar = "#" * bar_len + "-" * (20 - bar_len)
                with queue_lock:
                    q_depth = len(audio_queue)
                print(
                    f"  [audio] c={chunk_count}  gain={current_gain:.1f}x  "
                    f"[{bar}]  {gate_status}  q={q_depth}",
                    flush=True,
                )
                last_level_time = now

except KeyboardInterrupt:
    print(f"\n\n종료. 총 {len(detections)}회 감지")
    kws_count = sum(1 for _, src, _, _ in detections if src == "KWS")
    fuzzy_count = sum(1 for _, src, _, _ in detections if src == "FUZZY")
    print(f"  KWS: {kws_count}회  |  FUZZY: {fuzzy_count}회")
    for ts, src, kw, score in detections:
        print(f"  [{ts}] [{src}] {kw}  ({score:.2f})")
