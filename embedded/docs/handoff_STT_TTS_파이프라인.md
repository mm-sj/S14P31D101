# Handoff — 음성 파이프라인 (STT / TTS) 인수인계

> 작성: 2026.04.29  
> 원작업자: 김현준  
> 인수자: 신재혁  
> 참조 티켓: S14P31D101-144 / 145 / 146 / 137

---

## TL;DR — 핵심만

```
마이크 → [Layer 1: openWakeWord] → "자비스" 감지
              ↓
         [Layer 2: faster-whisper] → "컵 치워줘" 전사
              ↓
         on_text 콜백 → ModeRouter → LLM / 모드전환
              ↓
         [TTS: edge-tts/Kokoro] → 스피커 재생
```

**채택 엔진**
- Layer 1 KWS: `openWakeWord` (ONNX, CPU)
- Layer 2 STT: `faster-whisper small int8` (CPU) → 정확도 80% 달성
- TTS: `edge-tts` (현재 프로덕션) / `Kokoro` (선응답 패턴용)

---

## 1. 최종 파일 구조

```
embedded/
├── voice/
│   ├── detector.py          # MultiWakeWordDetector — Layer 1 핵심
│   ├── router.py            # KeywordRouter (카테고리 + cross-suppression)
│   ├── stt_whisper.py       # WhisperSTT — Layer 2 채택 엔진
│   ├── stt.py               # StreamingSTT (sherpa, fallback 보존)
│   ├── voice_pipeline.py    # 마이크 fan-out 오케스트레이터
│   ├── state.py             # VoiceState / VoiceStateMachine
│   ├── audio_bus.py         # 오디오 버스
│   ├── models/openwakeword/ # .onnx 모델 7개 (아래 목록)
│   └── test_wake_live.py    # 라이브 마이크 테스트
│
├── tts/
│   ├── engine/
│   │   ├── engine.py        # edge-tts synthesize_to_file() — 프로덕션
│   │   └── player.py        # play_file()
│   └── test_full.py
│
├── pipeline/
│   └── coordinator.py       # 1호기 전체 오케스트레이터 (voice + LCD + WS)
│
└── main.py                  # 진입점 (argparse + 조립)
```

### openWakeWord 모델 목록 (`voice/models/openwakeword/`)

| 파일 | 키워드 | 카테고리 | threshold |
|------|--------|---------|-----------|
| `jarvis_ko.onnx` | 자비스 | WAKE | 0.6 |
| `stop_ko.onnx` | 멈춰 | E_STOP | 0.3 |
| `cancel_ko.onnx` | 취소 | CANCEL | 0.55 |
| `yes_ko.onnx` | 응 | APPROVE | 0.75 |
| `confirm_ko.onnx` | 네 | APPROVE | 0.75 |
| `melspectrogram.onnx` | — | 공용 전처리 | — |
| `embedding_model.onnx` | — | 공용 전처리 | — |

---

## 2. 핵심 결정 사항 (Why)

### Layer 1: sherpa-onnx → openWakeWord 교체 이유

Zipformer-Korean은 자연발화 대화(KsponSpeech) 학습 모델이라 외래어("자비스") + 고립 단어(2~3어절 명령)에서 감지율이 0~100% 극변 → openWakeWord로 전환. 상세: [144_Sherpa_ONNX_키워드감지.md](144_Sherpa_ONNX_키워드감지.md) §10

### Layer 2: sherpa → faster-whisper 교체 이유

4-run 비교에서 sherpa 최대 26.7% vs whisper 80.0% (CER 6.24%). 상세: [146_STT_Layer2.md](146_STT_Layer2.md) §5

### 알려진 트레이드오프

| 항목 | 값 | 비고 |
|------|-----|------|
| Whisper 전사 지연 | **4~5초** | endpoint 후 배치 처리 |
| 선응답 TTS 패턴으로 흡수 | "알겠어요, 확인 중이에요" | [13_Cold_Start_TTS_선응답.md](13_Cold_Start_TTS_선응답.md) |
| 1음절 키워드 FP (응/네) | threshold로 완전 차단 불가 | handler에서 대화상태로 필터링 권장 |
| Whisper 모델 로드 | ~20~30초 (캐시 후 빠름) | 프로세스 시작 시 1회만 |

---

## 3. 진입점 — 최소 작동 코드

```python
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT
from voice.voice_pipeline import VoicePipeline

detector = MultiWakeWordDetector(
    keyword_models={"jarvis": "jarvis_ko.onnx", "stop": "stop_ko.onnx"},
    thresholds={"jarvis": 0.6, "stop": 0.3},
    cooldowns={"jarvis": 1.5, "stop": 0.0},
)
stt = WhisperSTT(model_size="small", device="cpu", compute_type="int8", language="ko")

pipeline = VoicePipeline(
    detector=detector,
    stt=stt,
    on_text=lambda text: print("STT:", text),
    extra_handlers={"stop": lambda kw, score: print("E-STOP!")},
)
pipeline.run()  # 블로킹, Ctrl+C 종료
```

전체 프로덕션 배선은 [pipeline/coordinator.py](../pipeline/coordinator.py) 참조.

---

## 4. 하네스 엔지니어링 포인트

새 프로젝트에서 STT/TTS를 검증하려면 아래 세 경계에 하네스를 붙이면 돼요.

### 4-1. Layer 1 (KWS) 하네스

```python
# 마이크 대신 WAV 파일로 트리거 테스트
from voice.detector import MultiWakeWordDetector
import numpy as np, wave

detector = MultiWakeWordDetector(...)

def fake_callback(events):
    for kw, score in events:
        print(f"감지: {kw} ({score:.3f})")

# WAV → float32 변환 후 predict에 직접 주입
with wave.open("test_jarvis.wav", "rb") as wf:
    samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    samples_f32 = samples.astype(np.float32) / 32768.0

detector._model.predict(samples_f32.reshape(-1, 1))
```

실측 정확도 측정:
```bash
cd embedded && uv run python -m voice.test_wake_live
```

### 4-2. Layer 2 (STT) 하네스

```bash
# 15발화 정확도 측정 스크립트 (인터랙티브)
cd embedded && uv run python -m voice.test_stt_accuracy              # whisper
cd embedded && uv run python -m voice.test_stt_accuracy --backend=sherpa  # 비교
```

직접 WAV 전사:
```python
from voice.stt_whisper import WhisperSTT

stt = WhisperSTT(model_size="small", device="cpu", compute_type="int8", language="ko")

# WAV 파일 직접 전사 (세션 없이)
import numpy as np, wave
with wave.open("command.wav", "rb") as wf:
    samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    samples_f32 = samples.astype(np.float32) / 32768.0

result = stt._model.transcribe(samples_f32, language="ko", beam_size=5)
print("".join(s.text for s in result[0]))
```

### 4-3. TTS 하네스

```python
import asyncio
from pathlib import Path
from tts.engine.engine import synthesize_to_file
from tts.engine.player import play_file

async def test_tts():
    tmp = Path("/tmp/test.mp3")
    await synthesize_to_file("안녕하세요, 테스트입니다.", tmp)
    play_file(tmp)

asyncio.run(test_tts())
```

---

## 5. 의존성

```toml
# pyproject.toml에 이미 선언됨
"sherpa-onnx>=1.12.0"
"faster-whisper>=1.2.1"
"openwakeword"
"sounddevice"
"edge-tts"
```

```bash
cd embedded && uv sync  # 전체 설치
```

---

## 6. 미완성 / 후속 작업

| 항목 | 상태 | 위치 |
|------|------|------|
| 1음절 FP (응/네) Layer 2 흡수 | 미완 | 145 §7.2 권고 |
| Windows/Jetson 모델 경로 이원화 | 기술부채 | 145 §7.3 |
| Whisper GPU 빌드 (ctranslate2 aarch64) | 미완 | 146 §7.1 |
| 선응답 → 중간 응답 (cold start 중 5초마다) | 미완 | 13_Cold_Start §6 |
| KWS 장시간 threshold 재튜닝 | 미완 | 145 §8 |

---

## 7. 빠른 참조

| 궁금한 것 | 파일 |
|----------|------|
| KWS threshold/cooldown 실측값 | [145_Phase2_통합.md §4](145_Phase2_통합.md) |
| STT 4-run 비교 결과 | [146_STT_Layer2.md §5](146_STT_Layer2.md) |
| 왜 sherpa가 실패했는지 | [146_STT_Layer2.md §6](146_STT_Layer2.md) |
| cold start 흡수 패턴 | [13_Cold_Start_TTS_선응답.md](13_Cold_Start_TTS_선응답.md) |
| 음성 2계층 전체 구조 | [05_음성_STT_TTS.md](05_음성_STT_TTS.md) |
| coordinator 배선 | [pipeline/coordinator.py](../pipeline/coordinator.py) |
