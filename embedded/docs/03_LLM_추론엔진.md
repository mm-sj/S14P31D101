# 03. LLM 추론 엔진

## Ollama 7B — 2호기 AI 두뇌

- 모델: Qwen2.5-7B Q4_K_M (기본)
- 메모리: ~4GB
- 역할: 상황 판단 + 명령 해석 → JSON 응답
- 위치: Jetson 2호기 (GPU)

## 양자화 전략

### 현재 기본: Q4_K_M (4.83 bpw, ~4.0GB)

### IQ 양자화 옵션 (llama.cpp, 2024~)

llama.cpp의 IQ(Importance Quantization) 시리즈. Ollama도 GGUF 포맷을 그대로 쓰므로, HuggingFace에서 IQ GGUF 파일을 받아서 `ollama create`로 등록하면 즉시 적용 가능.

| 양자화 | bpw | 7B RAM 예상 | 성능 손실 |
|---|---|---|---|
| Q4_K_M (기존) | 4.83 | ~4.0GB | 기준 |
| IQ4_XS | 4.25 | ~3.5GB | 거의 없음 |
| IQ3_M | 3.44 | ~2.9GB | 소폭 |
| IQ3_XXS | 3.06 | ~2.6GB | 체감됨 |
| IQ2_M | 2.70 | ~2.3GB | 상당함 |

### 추천 단계별 전략

```
지금:     Ollama + Q4_K_M (빠르게 개발, 안정적)
최적화:   Ollama + IQ4_XS (500MB 절약, 교체 5분)
최종:     성능 부족하면 TensorRT-LLM 검토
```

### TensorRT-LLM — 도입 시 걸림돌

속도/RAM은 최고지만, 개발 속도를 심하게 잡아먹음. **프로젝트 후반 최적화 단계에서 도입하는 게 맞음.**

| 걸림돌 | 상세 |
|---|---|
| 모델 변환 | HF → TensorRT 엔진 변환 시 16GB+ RAM 필요 (Jetson 8GB에서 변환 불가, 별도 PC 필요) |
| 모델 교체 비용 | Qwen → Llama 바꾸려면 다시 변환. 30분~1시간 소요 |
| Jetson 버전 호환 | JetPack 버전에 민감. 업데이트 시 엔진 재빌드 가능 |
| 디버깅 | 추론 결과 이상 시 원인 파악 어려움 (변환 설정 vs 모델 문제 구분 힘듦) |
| 두뇌 교체 구조와 충돌 | Jetson은 TensorRT, 갤럭시북은 Ollama, 클라우드는 Claude API — 각각 다른 서빙 스택 관리 |
| 팀 유지보수 | TensorRT 경험자 필요. 문제 생기면 해결할 수 있는 사람 제한적 |

## 2호기 GPU 메모리 운용 전략

### 문제

Jetson Orin Nano: CPU/GPU가 동일한 8GB RAM 공유 (unified memory).
Ollama 7B (~4GB) + ACT (~0.5~1GB) 동시 상주 시 여유 1GB 미만.

| 문제 | 증상 |
|---|---|
| Silent CPU Fallback | Ollama가 경고 없이 CPU 추론 전환 → 28 tok/s → 0.3 tok/s |
| GPU 독점 충돌 | LLM이 1~2초간 GPU 100% 점유 → ACT 30~50Hz 제어 끊김 |

> Jetson Orin Nano 8GB의 실질적 GPU 할당 한계: ~6.0GB

### 채택: Ollama On/Off 시분할

Ollama와 ACT를 동시에 GPU에 올리지 않음.

```
[idle] ACT 추론 루프 대기 중
    │
    ▼ 명령 수신
[1] ACT 추론 루프 일시 중지
[2] torch.cuda.empty_cache() → GPU 캐시 강제 해제
[3] Ollama 7B GPU 로드 (~4GB, cold start 2~5초)
[4] LLM 추론 → JSON 응답 (~1~2초)
[5] Ollama 언로드 (KEEP_ALIVE=0 → 즉시 ~4GB 해제)
[6] ACT 추론 루프 재개 → GPU 독점 → 30~50Hz 팔 제어
    │
    ▼
[동작 완료] → ACT idle → 다음 명령 대기
```

### 구현 설정

| 항목 | 설정 | 설명 |
|---|---|---|
| `OLLAMA_KEEP_ALIVE` | `0` | 응답 완료 즉시 GPU에서 언로드 |
| `OLLAMA_NUM_PARALLEL` | `1` | 동시 요청 1개 제한 |
| `num_ctx` | `2048` | 컨텍스트 윈도우 최소화 (~0.3GB 절감) |
| ACT 사전 해제 | `torch.cuda.empty_cache()` | Ollama 로드 전 GPU 캐시 강제 해제 |
| ACT 시작 조건 | Ollama 응답 + 언로드 확인 후 | 상태머신: `act_pause→cache_cleared→reason_start→reason_complete→ollama_unloaded→act_resume` |

### Cold Start 흡수

| 시나리오 | 체감 | 흡수 방법 |
|---|---|---|
| 음성 명령 | 인지됨 | TTS "알겠어요, 확인 중이에요" 선 응답 |
| 자율 트리거 | 사전 알림에 흡수 | 알림 TTS 중 Ollama 로딩 완료 |
| 졸음 감지 | 지연 없음 | LLM 경유 안 함, 규칙 기반 즉시 ACT |
| 모드 전환 | 인지됨 | "모드 전환 중이에요" TTS |

### Fallback 단계

| 단계 | 조건 | 동작 |
|---|---|---|
| 1단계 | 정상 운용 | Ollama On/Off 시분할 |
| 2단계 | GPU 시분할 불안정 시 | Ollama CPU only (`--numa=false`). unified memory이므로 RAM 절약 없음, GPU 코어 경쟁 해소 목적. KEEP_ALIVE=0 병행 필수. ~3~6 tok/s |
| 3단계 | Week 5+ | 갤럭시북으로 두뇌 이전. 2호기 ~7GB → ~3GB |
| 4단계 | 최악 | LLM 없이 규칙 기반 if-else |

### 메모리 모니터링

```bash
tegrastats --interval 1000
# RAM 6000/7627MB 이상 시 경고 → ollama stop 실행
```

## /api/reason — 두뇌 API

### 요청

```json
{
  "context": {
    "objects": [{ "object_id": "obj_001", "name": "컵", "position_3d": {"x":0.35,"y":0.22,"z":0.05}, "is_displaced": true }],
    "posture": { "neck_angle": 35.2, "neck_duration_min": 31 },
    "drowsy": { "is_drowsy": false },
    "person": { "detected": true, "focus_duration_min": 62 }
  },
  "command": { "source": "stt", "text": "컵 치워줘" }
}
```

### 응답

```json
{
  "action": "pick_and_place",
  "target_object": "obj_001",
  "arm": "L",
  "destination": "home",
  "tts_text": "컵 정리할게요!",
  "priority": 1
}
```

### action 허용 목록

```python
VALID_ACTIONS = {
    "pick_and_place", "push", "tap_desk", "wave",
    "phone_mount", "towel_cover", "towel_fold",
    "mode_switch", "speak_only", "idle"
}
```

## 응답 검증 하네스 (Reason → Act 게이트)

두뇌(7B/14B/Claude) 교체해도 안전하게 동작하도록, /api/reason 응답을 ACT 전달 전 반드시 검증.

```
raw 응답 → [1] JSON 추출 → [2] 필드 검증 → [3] 정규화 → ACT 전달
                                               실패 시 → fallback (speak_only)
```

### 검증 규칙

| 필드 | 허용 값 | 기본값 | 실패 시 |
|---|---|---|---|
| action | VALID_ACTIONS | 없음 | fallback 전체 |
| arm | "L", "R", "both" | "R" | 기본값 적용 |
| target_object | context.objects의 object_id | null | 물체 필요 action이면 fallback |
| destination | "home", "user", "trash" | "home" | 기본값 적용 |
| priority | 1~5 | 3 | 기본값 적용 |

### fallback 응답

```json
{
  "action": "speak_only",
  "tts_text": "잘 이해하지 못했어요. 다시 말씀해 주세요.",
  "validated": false
}
```

## LLM 시스템 프롬프트

/api/reason에서 Ollama에게 보내는 프롬프트. policy 목록을 명시적으로 제공하여 선택만 하도록 유도.

핵심 설계:
- 선택지를 명시적으로 제한 (새 action 창작 방지)
- policy 목록 나열 (존재하는 것만 참조)
- JSON only (불필요한 설명 없이 파싱 가능)
- 한국어 예시 (어떤 명령에 어떤 action 매핑)

## 환경변수 — 두뇌 교체

```bash
# 1단계: Jetson 로컬
BRAIN_PROVIDER=local
BRAIN_URL=http://localhost:11434/api/generate
BRAIN_MODEL=qwen2.5:7b-q4

# 2단계: 갤럭시북
BRAIN_PROVIDER=remote
BRAIN_URL=http://192.168.0.100:11434/api/generate
BRAIN_MODEL=qwen2.5:14b-q4

# 3단계: Claude API
BRAIN_PROVIDER=cloud
BRAIN_URL=https://api.anthropic.com/v1/messages
BRAIN_MODEL=claude-sonnet
```
