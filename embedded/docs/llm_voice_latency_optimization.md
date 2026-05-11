# LLM·음성 응답 latency 최적화 (S14P31D101-317)

1호기 Jetson Orin Nano에서 "사용자 발화 → 음성 응답 시작"까지의 체감 지연을 단축한 과정 기록.

## 시작점

- 총 응답: **23초** (qwen3:1.7b, prompt v3, STT small, edge-tts)
- 구간: mic 4.6s + STT 6.5s + ollama_load 4.0s + prefill 3.6s + decode 4.7s

## 단계별 개선

| # | 조치 | 효과 | 메모 |
|---|---|---|---|
| 1 | **`num_ctx=8192` 명시** | 정확도 회귀 fix | 글로벌 `OLLAMA_CONTEXT_LENGTH=512`가 시스템 프롬프트를 잘라 모델이 echo함. 진짜 원인은 이거였음. |
| 2 | **`keep_alive=-1` (영구 핀)** | -4s (콜드 재발 차단) | 첫 호출 1회만 콜드. 그 이후 항상 warm. |
| 3 | **prompt v3 → v4_lite** | prefill 5.9s → 1.4s (-4.5s) | 액션 12종 유지, 룰 12→6 / 예시 14→7로 압축. ~3050 tok → ~1070 tok. |
| 4 | **`num_predict=60` + length-truncation 자동 재시도** | decode 안전 마진 | 평시엔 그대로, 잘리면 200으로 재호출. |
| 5 | **STT `small` → `base`** | -3s (5.5s → 2.5s) | 정확도 trade-off 작음, 시연 수준 OK. |
| 6 | **gTTS 시도 → edge-tts 복귀** | 품질이 더 중요 | gTTS가 약 0.15s 빠르지만 한국어 톤이 평이함. edge-tts neural voice 유지. |
| 7 | **TTS 사전 캐싱 + `cache_demo/` git에 포함** | 고정 응답 0.2s 즉시 재생 | mode_switch / pick_and_place 변형 / 거북목 변형 등 42개 mp3 박아둠. 오프라인 OK. |
| 8 | **9초 초과 대기 멘트 자동 재생** | UX 안전망 | LLM이 길어지면 "잠시만 기다려 주세요" 자동 발화. |
| 9 | **LLM streaming + tts_text 즉시 재생** | 체감 latency 8s → **~5s** | ollama stream API로 토큰 단위 수신, `tts_text` 필드 완성되는 즉시 백그라운드 speak. LLM은 계속 디코드. |
| 10 | **prompt_v4 출력 필드 순서 강제** | streaming 효과 극대화 | `tts_text`를 JSON 첫 필드로 출력하도록 예시·스키마 강제. 추출이 응답 초반에 됨. |

## 본질적 한계 (받아들임)

### 1. LLM이 JSON 끝까지 만들어야 한다
응답은 `{"tts_text":"...","action":"...","target_object":...,"arm":...,"destination":...,"priority":...}` 같은 구조화 JSON. action 후처리(모드 전환, 로봇 동작 트리거)가 필수라 JSON 없이 못 감.

- **현재 회피책**: streaming으로 `tts_text` 부분만 먼저 추출해 TTS 시작. 나머지 필드는 백그라운드에서 LLM이 계속 생성 → 사용자 음성 재생 끝날 즈음 JSON 완성.
- **남는 비용**: LLM은 어차피 끝까지 돌아가야 함. CPU/GPU 점유는 줄지 않음. 다만 **사용자 체감은 4~5초 빠름**.

### 2. LLM decode 자체는 하드웨어 floor
qwen3:1.7b Q4_K_M @ Orin Nano = 약 **9~10 t/s**. 메모리 대역폭 한계라 모델/양자화 변경 없이는 안 깎임.
- 모델 다운사이즈(qwen3:0.6b) → 정확도 회귀 우려로 보류
- 출력 JSON 래퍼 제거 → 구조 변경 너무 큼
- **결론**: decode 5초는 감수, 대신 사용자 체감은 streaming으로 단축

### 3. 시간/위치는 동적 응답 → 캐시 불가
"지금은 16시 52분이에요" 같은 응답은 분 단위로 변해서 사전 mp3 캐싱 불가. edge-tts 실시간 합성 필요 → 인터넷 의존.
- **현재 회피책**: streaming TTS로 합성 지연 일부 흡수
- **시연 환경에 핫스팟이라도 있으면 OK**, 완전 오프라인이면 시간 응답은 침묵 가능성 → 별도 트랙

## 최종 상태

```
사용자 발화 끝 (0s)
  → STT (1.9s)
  → LLM stream 시작
  → tts_text 완성 (4.9s)
  → 즉시 백그라운드 speak (캐시 hit 0.2s / 합성 miss 1~2s)
  → 사용자가 음성 듣기 시작 (5~6s 시점)  ⭐
  → LLM은 나머지 필드 계속 생성 (백그라운드)
  → JSON 완성 → action 후처리 (모드 전환/로봇 동작)
```

체감 latency: **23s → 5~6s**. 시연 합격선.

## 환경변수 토글

| Env | 디폴트 | 용도 |
|---|---|---|
| `LLM_KEEP_ALIVE` | `-1` | ollama 영구 핀 |
| `LLM_NUM_CTX` | `8192` | context 길이 |
| `TTS_BACKEND` | `edge` | `gtts`로 변경 가능 |
| `BENCH_TTS` | `1` | bench TTS 활성 |
| `LATE_WAIT_SEC` | `9.0` | 늦은 응답 시 대기 멘트 임계 |
| `STT_MODEL` | `base` (bench) / `small` (운영) | faster-whisper 모델 |

## 후속 트랙 (보류)

- **STT_DEVICE=cuda** — SM_87 wheel 이슈 (메모: `2호기 ACT 핸드오프` 와 동일 원인)
- **운영(`reason.py`)에 streaming 포팅** — bench에만 적용됨. 안정성 검증 후
- **로컬 TTS (MeloTTS 등) 별도 venv** — 완전 오프라인 시연 시 필요
- **시간/위치 캐싱 확장** — 시 단위 24개 또는 1440분 전부 빌드
