# 05. 음성 파이프라인 (STT/TTS)

담당: **김현준** (78SP)

## 1. 음성 2계층 구조

```
[Layer 1: 상시 감지 — Sherpa-ONNX]   (초경량, CPU 전용)
  "자비스" → 대화 모드 시작
  "멈춰"   → E-Stop 즉시 실행
  "취소"   → 대기 중인 태스크 취소
  "응"/"아니" → 사전 알림 승인/거부

[Layer 2: 전체 발화 인식 — faster-whisper]  (GPU, 호출 시에만)
  "자비스" 감지 후 활성화
  full STT → 텍스트 → /api/reason 전달
  사용 후 즉시 GPU 해제
```

> Layer 1은 항상 켜져 있고 CPU만 사용. Layer 2는 필요할 때만 로드.

## 2. Sherpa-ONNX 키워드 감지

```python
# 키워드 목록 (keywords.txt)
KEYWORDS = ["자비스", "멈춰", "취소", "응", "아니"]

# 이벤트 라우팅
KEYWORD_ACTIONS = {
    "자비스": "activate_stt",     # Layer 2 활성화
    "멈춰":   "e_stop",           # 즉시 E-Stop (LLM 미경유)
    "취소":   "cancel_task",      # 태스크 큐 취소
    "응":     "approve_alert",    # 사전 알림 승인
    "아니":   "reject_alert",     # 사전 알림 거부
}
```

## 3. faster-whisper STT

```python
from faster_whisper import WhisperModel

model = WhisperModel("small", device="cuda", compute_type="float16")
# 모델 크기: small (~240MB)
# 정확도: 한국어 충분
# GPU 점유: ~0.5GB → 사용 후 즉시 해제

# "자비스" 감지 후
segments, info = model.transcribe(audio_buffer, language="ko")
text = " ".join([s.text for s in segments])
# → perception JSON의 stt.text 필드로 전달
```

## 4. Kokoro TTS

```python
# Kokoro 82M (완전 로컬, CPU 동작)
# 응답 지연: ~0.3~0.5초
# 자연스러운 한국어 음성 출력

# Cold start 흡수 패턴
# Ollama 추론 시작 직후 선 TTS:
tts.speak("알겠어요, 확인 중이에요")  # 2~5초 cold start 동안 출력
# → 사용자가 기다리는 느낌 없앰
```

## 5. 음성 상태 토픽

```json
{
  "type": "voice_status",
  "state": "listening",
  "keyword_detected": "자비스",
  "stt_text": "",
  "tts_playing": false
}
```

상태값: `idle` / `keyword_listen` / `listening` / `processing` / `speaking`

## 6. 시연용 주요 명령 예시

| 발화 | Layer | 동작 |
|---|---|---|
| "자비스, 컵 치워줘" | L1 감지 → L2 → LLM | pick_and_place_cup |
| "자비스, 집중 모드" | L1 감지 → L2 → LLM | mode_switch(focus) |
| "멈춰" | L1 즉시 | E-Stop (팔 즉시 정지) |
| "자비스, 이거 여기 올려줘" | L1 → L2 → LLM | place_on_mount |
| "취소" | L1 즉시 | 태스크 큐 비움 |
