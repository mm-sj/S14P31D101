# 05. 음성 STT / TTS

## 음성 스택 (완전 로컬)

| 기능 | 기술 | 위치 | 메모리 | 설명 |
|---|---|---|---|---|
| 키워드 감지 | Sherpa-ONNX Streaming Korean ASR | 1호기 | ~50MB | 상시 실행. wake word, E-Stop |
| STT | faster-whisper small | 1호기 | ~500MB | 필요 시 활성화. 일반 Whisper 대비 2~4배 빠름 |
| TTS | Kokoro 82M (ONNX) | 1호기 | ~300MB | 한국어 음성 합성. 미흡 시 Sherpa-ONNX TTS 폴백 |
| 대화 엔진 | Ollama 7B Q4 | 2호기 | ~4GB | 상황 판단 + 행동 결정 |

## 음성 2계층 구조

### 왜 2계층인가?

Whisper(풀 STT)만으로 상시 듣기 어려움: 항상 돌리면 메모리/CPU 부담, 필요할 때만 켜면 "멈춰" 같은 긴급 키워드 놓침.
→ 가벼운 키워드 감지(Layer 1) 상시 + 자유 발화 필요 시만 Whisper(Layer 2) 활성화.

| 계층 | 기술 | 상태 | 역할 | 메모리 |
|---|---|---|---|---|
| Layer 1 | Sherpa-ONNX + Hotwords | **상시 실행** | wake word, E-Stop, 취소/승인 | ~50MB |
| Layer 2 | faster-whisper small | **필요 시** | 자연어 명령 → /api/reason | ~500MB |

### 동작 흐름

```
[상시] Sherpa-ONNX Streaming Korean ASR (hotwords 부스팅)
    │
    ├── "자비스" → Layer 2 faster-whisper 활성화 → 자유 발화 인식
    ├── "멈춰"/"정지" → 즉시 E-Stop (~200ms, Whisper 경유 안 함)
    ├── "아니"/"취소" → 사전 알림 취소
    ├── "응"/"해줘" → 사전 알림 승인
    └── 그 외 → 무시 (Layer 2 비활성)
```

## 키워드 목록 (keywords.txt)

사용자가 웹 대시보드에서 변경 가능. 모델 재학습 없이 텍스트 수정만으로 적용.

| 키워드 종류 | 기본값 | 동작 |
|---|---|---|
| Wake word | "자비스" | faster-whisper 활성화 (10초 타임아웃) |
| 물체 등록 | "등록해줘", "등록" | 물체 등록 모드 진입 |
| 긴급 정지 | "멈춰", "정지", "스탑" | 즉시 E-Stop |
| 취소 | "아니", "취소", "하지마" | 사전 알림 취소 |
| 승인 | "응", "해줘", "좋아" | 사전 알림 승인 |
| 알림 비활성 | "괜찮아", "알겠어" | 거북목 알림 1시간 비활성화 |
| 복귀 | "다시 시작", "재개" | E-Stop 해제 후 복귀 |

## 관련 통신 메시지

### 음성 명령 (1호기 → 2호기)

```json
{
  "type": "stt_command",
  "timestamp": "2026-04-15T14:30:05.456Z",
  "text": "컵 치워줘",
  "confidence": 0.95,
  "objects_snapshot": [
    { "object_id": "obj_001", "name": "컵", "position_3d": {"x":0.35,"y":0.22,"z":0.05} }
  ]
}
```

### 2호기가 STT 제어하는 경우

```json
{ "type": "request", "request_type": "stt_start", "request_id": "req_003", "timeout_sec": 10 }
{ "type": "request", "request_type": "stt_stop", "request_id": "req_004" }
```

### 1호기 STT 결과 응답

```json
{
  "type": "stt_result",
  "request_id": "req_003",
  "text": "컵 치워줘",
  "confidence": 0.95
}
```

### TTS 재생 요청/완료

```json
// 2호기 → 1호기 (재생 요청)
{ "type": "request", "request_type": "tts_play", "request_id": "req_001", "tts_text": "컵 정리했어요!" }

// 1호기 → 2호기 (재생 완료)
{ "type": "tts_complete", "request_id": "req_001", "duration_sec": 1.8 }
```
