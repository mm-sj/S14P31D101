"""edge-tts로 키워드를 여러 발음 변형으로 합성 → Zipformer ASR로 실제 BPE 토큰 시퀀스 수집.

목적: 외래어("자비스" = Jarvis) 처럼 모델이 표준 표기와 다르게 듣는 경우,
      모델이 실제로 출력하는 토큰 패턴을 수집하여 keywords.txt에 여러 변형을 등록한다.

사용법:
    uv run python scripts/collect_kws_tokens.py 자비스
    uv run python scripts/collect_kws_tokens.py 자비스 멈춰 취소
"""

import asyncio
import subprocess
import sys
import wave
from pathlib import Path

import edge_tts
import numpy as np
import sherpa_onnx

MODEL_DIR = Path("models/sherpa-onnx-streaming-zipformer-korean-2024-06-16")
OUT_DIR = Path("scripts/_kws_samples")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# 한국어 보이스 3종
VOICES = [
    "ko-KR-SunHiNeural",
    "ko-KR-InJoonNeural",
    "ko-KR-HyunsuMultilingualNeural",
]

# 발음 변형 (rate x pitch)
PROSODY = [
    {"rate": "+0%", "pitch": "+0Hz"},
    {"rate": "-15%", "pitch": "+0Hz"},
    {"rate": "+15%", "pitch": "+0Hz"},
    {"rate": "+0%", "pitch": "-20Hz"},
    {"rate": "+0%", "pitch": "+20Hz"},
]


async def synth_one(text: str, voice: str, rate: str, pitch: str, out_path: Path) -> None:
    """edge-tts로 MP3 생성."""
    com = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await com.save(str(out_path))


def mp3_to_wav_16k(mp3_path: Path, wav_path: Path) -> None:
    """MP3 → 16kHz mono s16 PCM WAV."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(mp3_path),
            "-ar", "16000", "-ac", "1", "-sample_fmt", "s16",
            str(wav_path),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == 16000
        data = wf.readframes(wf.getnframes())
        return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


async def synth_all(keyword: str) -> list[Path]:
    """모든 변형 합성 → 16kHz WAV 리스트 반환."""
    tasks = []
    out_paths: list[Path] = []
    for v in VOICES:
        for i, p in enumerate(PROSODY):
            stem = f"{keyword}_{v.split('-')[-1]}_p{i}"
            mp3 = OUT_DIR / f"{stem}.mp3"
            tasks.append(synth_one(keyword, v, p["rate"], p["pitch"], mp3))
            out_paths.append(mp3)

    await asyncio.gather(*tasks)

    # MP3 → WAV 변환 (병렬)
    wav_paths: list[Path] = []
    for mp3 in out_paths:
        wav = mp3.with_suffix(".wav")
        mp3_to_wav_16k(mp3, wav)
        wav_paths.append(wav)
    return wav_paths


def transcribe(recognizer: sherpa_onnx.OnlineRecognizer, wav_path: Path) -> tuple[str, list[str]]:
    """WAV를 ASR에 통과시켜 (text, tokens) 반환."""
    samples = load_wav(wav_path)
    stream = recognizer.create_stream()
    stream.accept_waveform(16000, samples)
    # 꼬리 패딩
    stream.accept_waveform(16000, np.zeros(int(0.5 * 16000), dtype=np.float32))
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    result = recognizer.get_result_all(stream)
    return result.text.strip(), list(result.tokens)


async def main() -> None:
    if len(sys.argv) < 2:
        print("사용법: uv run python scripts/collect_kws_tokens.py 자비스 [멈춰 ...]")
        sys.exit(1)

    keywords = sys.argv[1:]

    # ASR 로드 (스트리밍 transducer — KWS와 동일 모델)
    print("ASR 모델 로드 중...")
    recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
        encoder=str(MODEL_DIR / "encoder-epoch-99-avg-1.int8.onnx"),
        decoder=str(MODEL_DIR / "decoder-epoch-99-avg-1.onnx"),
        joiner=str(MODEL_DIR / "joiner-epoch-99-avg-1.int8.onnx"),
        tokens=str(MODEL_DIR / "tokens.txt"),
        num_threads=2,
        sample_rate=16000,
        feature_dim=80,
        provider="cpu",
    )
    print("ASR 로드 완료\n")

    all_patterns: dict[str, dict[tuple[str, ...], int]] = {}  # keyword -> {token_tuple: count}

    for keyword in keywords:
        print(f"{'='*60}")
        print(f"키워드: {keyword}")
        print(f"{'='*60}")
        print(f"edge-tts 합성 ({len(VOICES)} voices × {len(PROSODY)} prosody = {len(VOICES)*len(PROSODY)} samples)...")

        wavs = await synth_all(keyword)
        print(f"합성/변환 완료: {len(wavs)}개")
        print()
        print(f"{'샘플':<35} {'ASR 텍스트':<20} {'토큰'}")
        print("-" * 90)

        patterns: dict[tuple[str, ...], int] = {}
        for wav in wavs:
            text, tokens = transcribe(recognizer, wav)
            key = tuple(tokens) if tokens else ("",)
            patterns[key] = patterns.get(key, 0) + 1
            print(f"{wav.stem:<35} {text:<20} {' '.join(tokens)}")

        all_patterns[keyword] = patterns

        print()
        print(f"── {keyword} 유니크 토큰 패턴 ──")
        for toks, count in sorted(patterns.items(), key=lambda x: -x[1]):
            if toks == ("",):
                continue
            print(f"  x{count}: {' '.join(toks)}")
        print()

    # keywords.txt 제안 출력
    print(f"{'='*60}")
    print("keywords.txt 제안 (복사해서 붙여넣기)")
    print(f"{'='*60}")
    for keyword, patterns in all_patterns.items():
        # 2회 이상 나온 패턴만 (노이즈 제외)
        stable = [(toks, c) for toks, c in patterns.items() if c >= 2 and toks != ("",)]
        stable.sort(key=lambda x: -x[1])
        if not stable:
            # 없으면 1회라도 추가
            stable = [(toks, c) for toks, c in patterns.items() if toks != ("",)]
        for toks, count in stable:
            line = f"{' '.join(toks)} :4.0 #0.1 @{keyword}"
            print(f"  {line}")


if __name__ == "__main__":
    asyncio.run(main())
