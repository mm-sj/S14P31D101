# 03. LLM 추론엔진

담당: **김현준** (78SP)

## 1. 두뇌 구조 (/api/reason 추상화)

```
환경변수 BRAIN_PROVIDER 하나로 두뇌 교체:

BRAIN_PROVIDER=local   → Jetson 2호기 Ollama 7B  (평상시)
BRAIN_PROVIDER=galaxy  → 갤럭시북 Gemma 4 E4B      (Week 5+ 업그레이드)
BRAIN_PROVIDER=cloud   → GMS API                    (시연 3)
```

> 팔 제어 코드, 비전 코드, 프론트엔드 코드 **수정 없이** 두뇌만 갈아끼움

## 2. Ollama 설정

```bash
# 모델
ollama pull qwen2.5:7b-instruct-q4_K_M

# 핵심 환경변수
OLLAMA_KEEP_ALIVE=0          # 응답 직후 GPU 즉시 해제 (~4GB 반환)
OLLAMA_NUM_GPU_LAYERS=-1     # 전체 GPU 레이어
OLLAMA_MAX_LOADED_MODELS=1   # 동시 1개만
```

## 3. 양자화 전략

| 단계 | 양자화 | 메모리 | 성능 손실 | 시점 |
|---|---|---|---|---|
| 지금 | Q4_K_M | ~4.0GB | 기준 | Week 1~ |
| 최적화 | IQ4_XS | ~3.5GB | 거의 없음 | Week 5 (EM-032) |
| 검토 | TensorRT-LLM | ~2~3GB | 없음 | 성능 부족 시만 |

**IQ4_XS 전환 방법** (5분 작업):
```bash
# HuggingFace에서 Qwen2.5-7B IQ4_XS GGUF 다운로드
# ollama create qwen2.5-iq4xs -f Modelfile
```

**TensorRT-LLM 걸림돌** (쉽게 도입 불가):
- 변환에 16GB+ RAM 필요 → Jetson에서 불가, 별도 PC 필요
- 모델 교체 시마다 30분~1시간 재변환
- JetPack 버전에 민감 → 업데이트 시 재빌드
- `/api/reason` 다중 스택 관리 복잡
→ **Week 6 이후 성능 부족 시에만 검토**

## 4. GPU 시분할 상태머신

```
[정상: ACT 실행 중]
      │
      │ LLM 호출 필요
      ▼
 act_pause          ACT 추론 루프 중지
      │
      ▼
 cache_cleared      torch.cuda.empty_cache() (~0.5~1GB 반환)
      │
      ▼
 reason_start       Ollama GPU 로드 (cold start 2~5초)
      │              → TTS "알겠어요, 확인 중이에요" 선 전송
      ▼
 reason_complete    추론 완료, JSON 검증
      │
      ▼
 ollama_unloaded    KEEP_ALIVE=0 → GPU 해제 (~4GB 반환)
      │
      ▼
 act_resume         ACT 추론 루프 재개
```

> **tegrastats 워치독**: 6GB 초과 감지 시 → `ollama stop` 강제 실행

## 5. 시스템 프롬프트 구조

> **상세 문서**: [`12_시스템_프롬프트_v1.md`](./12_시스템_프롬프트_v1.md) — 전문, 입출력 스키마, 시나리오 8종

```
당신은 데스크메이트 로봇 "잡이s(Jabis)"의 판단 엔진입니다.
사용자의 책상 위 상황(context)과 명령(command)을 보고, 적절한 행동 하나를 골라 JSON으로 응답하세요.

## 사용 가능한 액션 (이 목록에서만 선택)
| action | 설명 |
| pick_and_place | 물체를 집어서 목적지로 이동 |
| push | 물체를 밀어서 이동 |
| mount | 거치대에 올리기/부착 |
| tap | 책상 두드리기 (졸음 감지 시에만) |
| cover | 수건/천으로 덮기 |
| uncover | 수건/천 걷기 |
| pour | 따르기 |
| home | 양팔 홈 포지션 복귀 |
| speak_only | 물리 동작 없이 음성 응답만 |
| wave_hand | 손 흔들기 (인사/주의환기) |
| fold_towel | 수건 접기 |
| mode_switch | 모드 전환 |

## 응답 형식 (JSON only, 다른 텍스트 금지)
{"action":"pick_and_place","target_object":"obj_001","arm":"left","destination":"home","tts_text":"컵 정리할게요!","priority":3}
```

## 6. 검증 하네스 (Harness)

```python
VALID_ACTIONS = {
    "pick_and_place", "push", "mount", "tap",
    "cover", "uncover", "pour", "home", "speak_only",
    "wave_hand", "fold_towel", "mode_switch",
}
VALID_ARMS = {"left", "right", "both", None}
PRIORITY_RANGE = range(1, 6)  # 1~5

def validate_response(json_str: str, known_objects: set[str]) -> dict:
    # 1. 코드블록 / 텍스트 제거 후 JSON 파싱
    # 2. action in VALID_ACTIONS 검증
    # 3. arm in VALID_ARMS 검증
    # 4. priority in PRIORITY_RANGE 검증
    # 5. target_object가 null이 아니면 → known_objects에 존재 확인
    # 6. 실패 시 → fallback:
    #    {"action":"speak_only","target_object":null,"arm":null,
    #     "destination":null,"tts_text":"잠시 문제가 생겼어요.","priority":1}
```

## 7. 모드 전환 프롬프트

```
집중 모드 트리거 예시:
"공부할래" / "집중 모드" / "작업 시작" →
  → 책상 정리 + 물병 적정 위치 + 자세 감시 ON + 알림 최소화

영화 모드 트리거:
"넷플릭스 볼래" / "영화 봐" / "쉬고 싶어" →
  → 자율 정리 OFF + 졸음 감지 OFF + 알림 OFF

게임 모드 / 퇴근 모드 등 총 4종
```

## 8. 갤럭시북 두뇌 이전 (Week 5+)

```bash
# 갤럭시북에서 Ollama 14B 실행
OLLAMA_HOST=0.0.0.0 ollama serve
ollama pull llama3.1:14b-instruct-q4_K_M

# 1호기/2호기에서 환경변수 변경만으로 전환
BRAIN_PROVIDER=galaxy
BRAIN_HOST=192.168.10.3  # 갤럭시북 IP
```

> 갤럭시북 합류 후 2호기 GPU ~7GB → ~3GB로 여유 확보
