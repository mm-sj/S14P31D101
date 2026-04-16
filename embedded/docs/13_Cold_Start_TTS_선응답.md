# 13. Cold Start 흡수 — TTS 선응답 구현 가이드

담당: **김현준** | 티켓: S14P31D101-137

## 0. 배경

| 지표 | 값 | 출처 |
|---|---|---|
| Cold start (load) | **13.0s** | 131 final |
| Cold total | **20.9s** | 131 final |
| Warm total | **7.2s** | 131 final |
| 사용자 체감 대기 | **20.9s (무응답)** | 현재 |

> 사용자가 "컵 치워줘"라고 말한 뒤 **21초간 무응답** → 체감 품질 치명적.
> Kokoro TTS로 **0.3~0.5초 내 선응답**을 출력하면 체감 대기를 크게 줄일 수 있다.

## 1. 목표

```
AS-IS: 사용자 발화 ──── 21초 무응답 ──── "컵 정리할게요!"
TO-BE: 사용자 발화 ─ 0.5초 ─ "알겠어요, 확인 중이에요" ─ 20초 ─ "컵 정리할게요!"
```

- cold start 시 TTS 선응답 출력
- 사용자 체감 대기 시간 50% 이상 감소 (21초 무응답 → 0.5초 내 첫 응답)
- 선응답 → 실제 응답 자연스러운 전환

## 2. 아키텍처

### 2-1. 배치: 1호기 (Vision Jetson)

| 이유 | 설명 |
|---|---|
| RAM 여유 | 2호기는 Ollama 피크 5885MB/7607MB로 빡빡. 1호기는 LLM 미실행 |
| GPU 충돌 없음 | Kokoro는 CPU 전용. 1호기 GPU(비전)와 독립 |
| 설계 일치 | 아키텍처 문서에서 TTS는 1호기 담당 (스피커 USB3) |
| 즉시 재생 | 1호기가 STT 완료 → 2호기 전송과 동시에 선응답 재생 가능 |

### 2-2. 시퀀스 다이어그램

```
사용자        1호기                         2호기
  │            │                            │
  │ "컵 치워줘" │                            │
  ├───────────►│                            │
  │            │ [Whisper] STT 완료          │
  │            │                            │
  │            │ ┌──────────────────┐        │
  │            │ │ 동시 실행 (asyncio) │       │
  │            │ │                  │        │
  │            │ │ A) TTS 선응답     │        │
  │ 🔊 "확인   │ │    재생 (~0.5s)   │        │
  │  중이에요"  │ │                  │        │
  │◄───────────│ │ B) stt_command   │        │
  │            │ │    전송           ├───────►│
  │            │ └──────────────────┘        │
  │            │                            │ [Ollama cold start 13s]
  │            │                            │ [LLM 추론 ~7s]
  │            │                            │
  │            │  request: tts_play          │
  │            │◄───────────────────────────┤
  │            │                            │
  │            │ [Kokoro] 실제 응답 TTS       │
  │ 🔊 "컵     │                            │
  │ 정리할게요" │                            │
  │◄───────────│                            │
```

## 3. Kokoro TTS 설치

### 3-1. 1호기에 설치

```bash
cd /home/gunho/S14P31D101/embedded

# Kokoro 설치 (CPU 전용, aarch64 호환)
uv add kokoro

# 한국어 음성 모델 다운로드 (첫 실행 시 자동 다운로드되지만 미리 받아두기)
python -c "from kokoro import KPipeline; KPipeline(lang_code='k')"
```

### 3-2. 오디오 출력 확인

```bash
# 스피커 연결 확인 (USB3)
aplay -l

# 테스트 (사운드 출력 확인)
speaker-test -t wav -c 2 -D hw:1,0

# ALSA 기본 출력 장치 설정 (필요 시)
echo 'defaults.pcm.card 1' >> ~/.asoundrc
echo 'defaults.ctl.card 1' >> ~/.asoundrc
```

### 3-3. 의존성 요약

| 패키지 | 용도 | 크기 | 메모리 |
|---|---|---|---|
| kokoro | TTS 엔진 | ~82M params | ~200MB RAM (CPU) |
| sounddevice | 오디오 재생 | 수 MB | 무시 가능 |

> 1호기 RAM 기준 충분히 여유 있음 (비전 파이프라인과 병행 가능)

## 4. 구현

### 4-1. 디렉터리 구조

```
embedded/tts/
├── __init__.py
├── engine.py          # Kokoro TTS 엔진 래퍼
├── pre_response.py    # 선응답 메시지 풀 + 선택 로직
└── player.py          # 오디오 재생 (sounddevice)
```

### 4-2. TTS 엔진 래퍼 — `engine.py`

```python
import numpy as np
from kokoro import KPipeline

class TtsEngine:
    """Kokoro TTS 싱글턴 래퍼. 첫 호출 시 모델 로드."""

    _instance: "TtsEngine | None" = None

    def __init__(self) -> None:
        self._pipeline = KPipeline(lang_code="k")  # 한국어
        self._voice = "kf_saebyeol"  # 한국어 여성 목소리
        self._sample_rate = 24000

    @classmethod
    def get(cls) -> "TtsEngine":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def synthesize(self, text: str) -> np.ndarray:
        """텍스트 → PCM float32 numpy 배열 반환."""
        samples = []
        for _, _, audio in self._pipeline(text, voice=self._voice):
            if audio is not None:
                samples.append(audio)
        return np.concatenate(samples) if samples else np.array([], dtype=np.float32)

    @property
    def sample_rate(self) -> int:
        return self._sample_rate
```

### 4-3. 선응답 메시지 풀 — `pre_response.py`

```python
import random

# 상황별 선응답 메시지 풀
PRE_RESPONSES: dict[str, list[str]] = {
    "default": [
        "알겠어요, 확인 중이에요.",
        "잠시만요, 생각 중이에요.",
        "네, 바로 확인할게요.",
        "잠깐만요, 판단하고 있어요.",
        "알겠습니다, 처리 중이에요.",
    ],
    "greeting": [
        "네, 말씀하세요!",
        "안녕하세요! 잠시만요.",
    ],
    "action": [
        "알겠어요, 어떻게 할지 생각 중이에요.",
        "네, 준비할게요. 잠시만요.",
        "확인했어요, 바로 처리할게요.",
    ],
}

def pick_pre_response(category: str = "default") -> str:
    """카테고리에서 랜덤 선응답 메시지 선택."""
    messages = PRE_RESPONSES.get(category, PRE_RESPONSES["default"])
    return random.choice(messages)
```

### 4-4. 오디오 재생 — `player.py`

```python
import numpy as np
import sounddevice as sd

def play_audio(samples: np.ndarray, sample_rate: int = 24000) -> None:
    """PCM 배열을 스피커로 재생 (블로킹)."""
    sd.play(samples, samplerate=sample_rate)
    sd.wait()

async def play_audio_async(samples: np.ndarray, sample_rate: int = 24000) -> None:
    """비동기 재생 (asyncio 스레드풀 위임)."""
    import asyncio
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, play_audio, samples, sample_rate)
```

### 4-5. Cold Start 흡수 파이프라인 — `cold_start_absorber.py`

```python
import asyncio
import time
import httpx
from tts.engine import TtsEngine
from tts.pre_response import pick_pre_response
from tts.player import play_audio_async

async def send_to_reason(payload: dict, host: str = "192.168.10.2") -> dict:
    """2호기 /api/reason 호출 (Ollama cold start 포함)."""
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(f"http://{host}:8000/api/reason", json=payload)
        return resp.json()

async def handle_command(user_text: str, context: dict) -> dict:
    """
    STT 완료 후 호출.
    1) TTS 선응답 + 2호기 전송을 동시 실행
    2) 2호기 응답 수신 후 실제 TTS 재생
    """
    tts = TtsEngine.get()
    t_start = time.monotonic()

    # --- Phase 1: 선응답 + LLM 요청 동시 실행 ---
    pre_msg = pick_pre_response("default")
    pre_audio = tts.synthesize(pre_msg)

    payload = {"command": user_text, "context": context}

    # 선응답 재생과 2호기 전송을 동시에
    llm_task = asyncio.create_task(send_to_reason(payload))
    await play_audio_async(pre_audio)  # ~0.3~0.5초

    t_pre = time.monotonic()
    print(f"[선응답] '{pre_msg}' — {t_pre - t_start:.2f}s")

    # --- Phase 2: LLM 응답 대기 → 실제 TTS 재생 ---
    result = await llm_task

    t_llm = time.monotonic()
    print(f"[LLM 응답] {t_llm - t_start:.2f}s")

    tts_text = result.get("tts_text", "")
    if tts_text:
        real_audio = tts.synthesize(tts_text)
        await play_audio_async(real_audio)

    t_end = time.monotonic()
    print(f"[완료] 총 {t_end - t_start:.2f}s | 첫 응답 {t_pre - t_start:.2f}s")

    return result
```

## 5. 체감 지연 측정

### 5-1. 측정 스크립트 — `benchmark_cold_start.py`

```python
import asyncio
import time
from cold_start_absorber import handle_command

CONTEXT = {
    "objects": [
        {"object_id": "obj_001", "name": "컵", "position_3d": {"x": 0.35, "y": 0.22, "z": 0.05}},
    ],
    "posture": {"neck_angle": 15.0, "neck_duration_min": 5},
    "person": {"detected": True},
}

TEST_COMMANDS = [
    ("컵 치워줘", "action"),
    ("안녕", "greeting"),
    ("오늘 날씨 어때?", "default"),
    ("집중 모드", "action"),
]

async def benchmark():
    print("=" * 60)
    print("Cold Start 흡수 벤치마크")
    print("=" * 60)

    for cmd, category in TEST_COMMANDS:
        print(f"\n--- 명령: '{cmd}' ---")
        t0 = time.monotonic()
        result = await handle_command(cmd, CONTEXT)
        total = time.monotonic() - t0
        print(f"  action: {result.get('action')}")
        print(f"  tts_text: {result.get('tts_text')}")
        print(f"  총 소요: {total:.1f}s")
        print()

if __name__ == "__main__":
    asyncio.run(benchmark())
```

### 5-2. 측정 항목

| 지표 | 설명 | 목표 |
|---|---|---|
| 첫 응답 시간 (T_pre) | 발화 → 선응답 스피커 출력까지 | **< 1.0s** |
| LLM 응답 시간 (T_llm) | 발화 → 2호기 응답 수신까지 | ~21s (기존과 동일) |
| 총 소요 시간 (T_total) | 발화 → 실제 TTS 재생 완료까지 | ~22s |
| 체감 대기 시간 | 첫 응답까지의 시간 | **0.5s (기존 21s 대비 97% 감소)** |

## 6. 선응답 → 실제 응답 전환

### 6-1. 자연스러운 전환 규칙

```
선응답: "알겠어요, 확인 중이에요."
  ↓ (18~20초 대기)
실제 응답: "컵 정리할게요!"
```

- 선응답과 실제 응답 사이 **무음 구간**이 길어질 수 있음 (cold start 시 ~20초)
- 개선 방안: **중간 응답** 추가 가능 (Phase 2)

```python
# Phase 2 (선택적): 5초마다 중간 메시지
WAIT_MESSAGES = [
    "조금만 기다려주세요.",
    "거의 다 됐어요.",
]
```

### 6-2. Warm 상태에서의 동작

```
Warm: 선응답 (~0.5s) → LLM 응답 (~7s) → 실제 TTS
```

> Warm 상태에서는 선응답 직후 빠르게 실제 응답이 나오므로 자연스럽다.
> Cold/Warm 구분 없이 항상 선응답을 출력하는 것이 일관된 UX.

## 7. 테스트 체크리스트

- [ ] Kokoro TTS 설치 + 한국어 음성 출력 확인
- [ ] 스피커 오디오 재생 확인 (1호기 USB3)
- [ ] 선응답 메시지 5종 이상 재생 확인
- [ ] cold start 시 선응답 0.5초 내 출력 확인
- [ ] 2호기 /api/reason 연동 후 전체 파이프라인 테스트
- [ ] 선응답 → 실제 응답 전환 자연스러움 확인
- [ ] 체감 지연 측정 (선응답 전후 비교)

## 8. 후속 작업

| 항목 | 설명 |
|---|---|
| 중간 응답 | cold start 중 5초마다 "조금만 기다려주세요" 등 추가 |
| 카테고리 자동 분류 | STT 텍스트로부터 greeting/action/default 자동 판별 |
| TTS 캐싱 | 자주 쓰는 선응답 메시지는 wav로 미리 생성해두기 (합성 시간 0으로) |
| Warm keep 전략 | 연속 대화 시 KEEP_ALIVE 임시 연장으로 cold start 회피 |
