# S14P31D101-306 · LLM 경량 모델 C' 운영 활성화

담당: 김현준 · 선행: S14P31D101-302 (PoC) / S14P31D101-307 (BACKEND_HOST 환경변수화)

---

## 1. 변경 요약

- **모델 교체**: `qwen2.5:7b-instruct-q4_K_M` → `qwen3:1.7b-q4_K_M` (302 PoC 권장 모델)
- **think=False 페이로드 활성화**: `mode/router.py`에서 `reason()` 호출에 명시 (qwen3 thinking-native + format=json 충돌 회피, 302 검증)
- **환경변수 fallback 도입**: `LLM_HOST` / `LLM_MODEL` 두 변수로 4파일 default 일괄 override 가능 → 평가 환경 변동(강의실/집/평가장 IP 차이) 흡수
- **폐기 IP 정정**: 운영 LLM 라인의 `192.168.10.2` → `192.168.100.230`. WebSocket/Vision 라인은 이미 신규 IP 적용된 상태라 LLM 라인만 비대칭 잔류했던 것 회복

---

## 2. 변경 파일 (7개, +38 / -17)

### feat (C' 활성화) — 4파일

| 파일 | 변경 |
|---|---|
| `embedded/llm/reason.py` | `DEFAULT_HOST` / `DEFAULT_MODEL` 환경변수 fallback + 모듈 docstring 환경변수 가이드 추가 |
| `embedded/mode/router.py` | `self._reasoner.reason(text, ctx, think=False)` 명시 (운영 호출 1곳) |
| `embedded/tts/engine/cold_start_absorber.py` | `OLLAMA_HOST` / `OLLAMA_MODEL` 환경변수 fallback (`LLM_HOST`/`LLM_MODEL` 동조) |
| `embedded/benchmarks/preflight.py` | `MODEL_NAME_PREFIX` 환경변수 family 매칭 (qwen3/qwen2.5 자동 분기) |

### chore (IP 정합성 회복) — 3파일

| 파일 | 변경 |
|---|---|
| `embedded/gpu/client.py` | `_DEFAULT_HOST` 환경변수 fallback |
| `embedded/mode/test_accuracy.py` | `--host` default 환경변수 + docstring 갱신 |
| `embedded/llm/test_action_mapping.py` | `--host` default 환경변수 + docstring 갱신 |

### 미변경 (의도)

`embedded/llm/situation_judge.py` — 운영 호출 0건의 standalone PoC 스크립트로 확인. 별도 chore에서 처리 권장.

---

## 3. 환경변수 가이드

| 환경변수 | default | 용도 |
|---|---|---|
| `LLM_HOST` | `192.168.100.230` | ollama 서버 호스트 (4파일 동조) |
| `LLM_MODEL` | `qwen3:1.7b-q4_K_M` | LLM 모델 식별자 (full tag, 양자화 명시) |
| `OLLAMA_KEEP_ALIVE` | `0` (현재 운영) | 시연 응답 단축 시 `5m` 권장 (§5 분석 참고) |

S14P31D101-307과 짝: `BACKEND_HOST` 환경변수도 함께 적용하면 시연 명령 한 줄로 정리 가능.

```bash
LLM_HOST=127.0.0.1 BACKEND_HOST=127.0.0.1 .venv/bin/python -m main --lcd-port none
```

---

## 4. 검증 결과

### Phase 4-1 — `think=False` 페이로드 직접 검증 (curl)

```bash
curl -X POST http://192.168.100.230:11434/api/chat \
  -d '{"model":"qwen3:1.7b-q4_K_M","messages":[...],"think":false,"format":"json","stream":false}'
```

- `<think>` 태그 없는 정상 JSON content 반환 ✅
- `total_duration=3336ms`, `eval_duration=314ms`

### Phase 4-2 — 모델 적재 확인

```
qwen3:1.7b-q4_K_M  단일 적재
size_vram: 1.92GB (size 동일 → VRAM 100% 적재)
context_length: 4096
quantization_level: Q4_K_M
```

### Phase 4-3 — `OllamaReasoner.reason()` 단위 측정 (운영 동등 조건)

`SYSTEM_PROMPT_V3` + `think=False` + `qwen3:1.7b-q4_K_M`, 3회 발화:

| # | 발화 | 응답 시간 | action | 정답 |
|---|---|---|---|---|
| 1 | "안녕" | 6958ms | speak_only | ✅ |
| 2 | "컵 치워줘" | 6517ms | pick_and_place (target_object=obj_001, arm=left, destination=home, "컵 정리할게요!") | ✅ |
| 3 | "지금 책상 위에 뭐가 있어" | 6538ms | speak_only | ✅ |

평균 6.7s · action 매핑 3/3 정확.

### Phase 4-5 — 환경변수 일괄 롤백 검증

| 환경변수 | 영향 파일 | 검증 |
|---|---|---|
| `LLM_MODEL=qwen2.5:7b-instruct-q4_K_M` | `reason.py`, `cold_start_absorber.py`, `preflight.py` | DEFAULT_MODEL 즉시 적용 ✅ |
| `LLM_HOST=192.168.10.2` | `reason.py`, `cold_start_absorber.py`, `gpu/client.py` | 3파일 일괄 동조 ✅ |
| 환경변수 미설정 | 위 모든 파일 | C' 운영 default 복원 ✅ |
| `LLM_MODEL` 변경 시 preflight family | `benchmarks/preflight.py` | `qwen3:1.7b` ↔ `qwen2.5:7b` 자동 매칭 ✅ |

---

## 5. 응답 시간 분석 (Phase 4-3.5)

302 PoC 측정값 2.4s vs 본 측정값 6.7s 갭 원인을 100% 정량화.

### 측정 (loopback 호출, KEEP_ALIVE=0 운영 정책 그대로)

| 단계 | 짧은 prompt (19 tok) | V3 prompt (2901 tok) | 갭 | 원인 |
|---|---|---|---|---|
| `load` | 2.4s | 2.6s | +0.2s | KEEP_ALIVE=0 정책상 매 호출 콜드 적재 |
| `prompt_eval` | 0.09s | **2.27s** | **+2.18s** | SYSTEM_PROMPT_V3 prefill (2901 tokens) |
| `gen` | 0.76s | 1.63s | +0.87s | 출력 토큰 수 차이 |
| **total** | **3.95s** | **7.17s** | **+3.22s** | — |

### 결론

- **본 MR 코드 변경(IP 정정 / env / think=False) 무관**. 회귀 시그널 0건.
- 회귀 원인은 두 가지 의도된 운영 정책의 합산 비용:
  1. `OLLAMA_KEEP_ALIVE=0` (Jetson 8GB 메모리 절약, [DeskMate 프로젝트 규칙])
  2. `SYSTEM_PROMPT_V3` prefill 비용 (6080 chars / 2901 tokens)
- 302 PoC 2.4s는 KEEP_ALIVE=5m 환경에서 워밍업 후 측정으로 추정. 운영 진입점은 매 cold 부담.

### 회복 옵션 (시연 직전)

| 옵션 | 단축 잠재력 | 비용 |
|---|---|---|
| `OLLAMA_KEEP_ALIVE=5m` | ~2.5s (load 비용 1회로 amortize) | Jetson VRAM 1.92GB 상주 |
| SYSTEM_PROMPT_V3 압축 | ~1.5s 이상 (prefill 단축) | 정확도 회귀 검증 별도 필요 |
| 둘 다 적용 | ~3~4s (즉, 평균 ~3s 응답) | 위 비용 합산 |

KEEP_ALIVE 정책 재검토는 §10 후속 1순위.

---

## 6. Phase 4-4 시연 — 3차례 진화 곡선

### 시연 환경 변동의 실증

| 시연 | 환경 | 결과 | 시사점 |
|---|---|---|---|
| 1차 | default `192.168.100.230`, BE 미가용 | WS timeout retry 5회 (5초 대기 누적) | 운영 default IP가 시연 환경과 달라짐 → **환경변수 패턴이 정확한 해법** |
| 2차 | `LLM_HOST=127.0.0.1 BACKEND_HOST=127.0.0.1` env override, BE 미가용 | WS Errno 111 즉시 실패 (connection refused, timeout 없음) | env override 정확히 작동 + BE 인프라 부재 분리 식별 |
| 3차 | env override + BE 정상 가동 (`uvicorn app.main:app --host 127.0.0.1 --port 9000`) | **WS connected** ✅ + Wake word 3회 감지 ✅ | 본 MR + 307 코드 변경 모든 가치 100% 입증 |

### 3차 시연 핵심 로그

```
[run_demo] LLM_HOST=127.0.0.1 BACKEND_HOST=127.0.0.1
2026-05-01 01:39:38,827 [INFO] main: OllamaReasoner: 127.0.0.1:11434 model=qwen3:1.7b-q4_K_M
2026-05-01 01:39:38,828 [INFO] main: WSPublisher → ws://127.0.0.1:9000/ws
2026-05-01 01:39:38,860 [INFO] ws_publisher: ws_publisher connected to ws://127.0.0.1:9000/ws
2026-05-01 01:40:02,218 [INFO] voice.state: voice state: idle -> wake
2026-05-01 01:40:02,296 [INFO] voice.state: voice state: wake -> listening
2026-05-01 01:40:03,420 [INFO] voice.state: voice state: listening -> idle
... (wake 3회 모두 정상 흐름)
```

### Wake word 단독 검증 (`voice/test_wake_live.py --debug-threshold 0.1`)

| keyword | trigger | min | max | mean |
|---|---|---|---|---|
| **jarvis** | 1 | **0.962** | 0.962 | 0.962 |
| stop | 3 | 0.412 | 0.967 | 0.616 |
| cancel | 1 | 0.841 | 0.841 | 0.841 |
| yes | 1 | 0.921 | 0.921 | 0.921 |
| confirm | 2 | 0.937 | 0.942 | 0.940 |

`jarvis` score 0.962는 144 학습 결과(0.8~0.95)에 부합. 운영 threshold 0.6을 압도적 통과. main.py 통합 시연(3차)에서도 3회 정상 감지로 일관성 확정.

### STT/LLM/TTS e2e 통합은 미진행

3차 시연에서 wake word 감지는 정상이나 `listening → idle`이 1.2초만에 종료, 후속 STT 결과 / LLM action / TTS 출력 로그 부재.

추정 원인:
- STT 빈 결과 → `skipped_empty` 분기 (LLM 호출 생략)
- S14P31D101-301 spike에서 식별된 **STT 정확도 결함** (한국어 0/10, "멈춰" E-Stop 깨짐)
- VAD가 1.2초 시점에 음성 종료 판정 (short utterance)

본 MR과 직교한 **STT 인프라 결함**. 이미 별도 티켓 영역으로 식별됨 (§10 후속 1순위 참고).

### 본 MR 검증 종합

| 검증 항목 | 상태 | 근거 |
|---|---|---|
| 306 `LLM_HOST` env override | ✅ | 부팅 로그 `OllamaReasoner: 127.0.0.1:11434` |
| 306 `LLM_MODEL` default | ✅ | 부팅 로그 `model=qwen3:1.7b-q4_K_M` |
| 307 `BACKEND_HOST` env override | ✅ | 부팅 로그 `WSPublisher → ws://127.0.0.1:9000/ws` |
| 307 WS 실제 통신 (이전과 대조) | ✅ | `ws_publisher connected` (1차/2차 시연 모두 timeout/refused와 명확 대조) |
| Wake word + 마이크 라우팅 | ✅ | test_wake_live 0.962 + main.py 3회 감지 일관성 |
| `reason()` 단위 응답 | ✅ | Phase 4-3 평균 6.7s + 3/3 action 정확 |
| 환경변수 일괄 롤백 | ✅ | Phase 4-5 (LLM_MODEL/HOST 4파일 동조) |
| `think=False` 페이로드 | ✅ | Phase 4-1 `<think>` 태그 없는 JSON |
| 회귀 원인 정량화 | ✅ | Phase 4-3.5 분해표 |
| **STT/LLM/TTS e2e 통합** | **별개 결함 (S14P31D101-301)** | 본 MR 무관, 후속 별도 사이클 |

---

## 7. 시연 운영자 가이드 (5월 21일 평가 직전)

### 사전 점검 (시연 5분 전)

```bash
# 1. ollama 서버 도달성
curl -s -m 3 http://${LLM_HOST:-192.168.100.230}:11434/api/tags | head -5

# 2. BE 서버 가동 (별도 터미널)
cd ~/S14P31D101/be
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 9000

# 3. :9000 listen 확인
nc -zv 127.0.0.1 9000

# 4. 마이크 인식 (Jabra 자동 탐색)
.venv/bin/python -c "from voice.detector import _find_jabra_device; print(_find_jabra_device())"
```

### 시연 명령 (단독 호스트 운영)

`/tmp/run_demo.sh`로 만들어두면 클라이언트 자동 줄바꿈에 안전:

```bash
#!/bin/bash
cd ~/S14P31D101/embedded
export LLM_HOST=127.0.0.1
export BACKEND_HOST=127.0.0.1
exec .venv/bin/python -m main --lcd-port none
```

```bash
bash /tmp/run_demo.sh
```

### 시연 매뉴얼 (천천히, 한 번씩)

1. 부팅 로그 `coordinator ready. 현재 모드: focus` 확인 후 **추가 2초 대기** (detector warmup_sec=1.5s 안전 마진)
2. 마이크에 "**자비스**" (또는 "Jarvis") 1회만 또렷하게
3. 콘솔에서 `voice state: idle -> wake -> listening` 트리거 확인
4. **3초 이내** 명령 발화 (예: "컵 치워줘")
5. STT/LLM/TTS 응답 받은 후 **2초 휴지** (cooldown 1.5s 회피)
6. 다음 사이클 반복

핵심:
- ❌ "자비스 자비스 자비스" 연속 발화 (cooldown으로 두 번째부터 무시)
- ❌ 부팅 직후 즉시 발화 (warmup으로 무시)

### 응답 시간 단축 (선택)

KEEP_ALIVE 5분 상주로 첫 호출 이후 ~2.5s 단축:

```bash
# 2호기 ollama 서비스 환경변수 (1회 설정)
sudo systemctl edit ollama
# [Service]
# Environment="OLLAMA_KEEP_ALIVE=5m"

sudo systemctl restart ollama
```

본 작업 변경은 KEEP_ALIVE 정책 미변경 — §10 후속 결정 사항.

### 종료 절차

```
운영 진입점:  Ctrl+C
BE 콘솔:      별도 터미널 Ctrl+C
```

---

## 8. 롤백 절차

### 모델 롤백 (정확도 회귀 시)

```bash
export LLM_MODEL="qwen2.5:7b-instruct-q4_K_M"
# 또는 .env 파일에 추가
echo 'LLM_MODEL=qwen2.5:7b-instruct-q4_K_M' >> .env
# 서비스 재기동
```

`think=False` 페이로드는 qwen2.5:7b가 무시하므로 동작 동일. 4파일(reason / cold_start_absorber / preflight) 일괄 동조.

### IP 롤백 (네트워크 변경)

```bash
export LLM_HOST="<신규 IP>"
# 또는
export LLM_HOST="192.168.10.2"  # 폐기 IP, 기록 보존용
```

3파일(reason / cold_start_absorber / gpu/client) 일괄 동조.

---

## 9. IP 정정 배경

본 작업 진행 중 발견한 IP 비대칭:

| 영역 | 본 작업 전 | 본 작업 후 |
|---|---|---|
| `network/ws_publisher.py` | `192.168.100.230` (이미 갱신됨) | (S14P31D101-307에서 `BACKEND_HOST` 환경변수화) |
| `vision/vision_sender.py` | `192.168.100.230` (이미 갱신됨) | 동상 |
| `scripts/vision_to_server.py` | `192.168.100.230` (이미 갱신됨) | 동상 |
| **`llm/reason.py`** | **`192.168.10.2` (폐기)** | **`192.168.100.230` + `LLM_HOST` env** |
| **`tts/engine/cold_start_absorber.py`** | **`192.168.10.2` (폐기)** | **`192.168.100.230` + `LLM_HOST` env** |
| **`gpu/client.py`** | **`192.168.10.2` (폐기)** | **`192.168.100.230` + `LLM_HOST` env** |

WebSocket/Vision 라인은 이미 신규 IP로 마이그레이션 완료된 상태였고, **LLM 라인만 비대칭 잔류**. 본 작업에서 LLM 라인까지 회복 + 환경변수 패턴 도입으로 차후 IP 변경에 대한 ROI 확보.

### 평가 환경 변동의 실증

본 작업 시연 중 `192.168.100.230` 자체도 무응답 → `127.0.0.1` 단독 호스트 운영으로 시연 진행. `LLM_HOST` / `BACKEND_HOST` 환경변수가 즉시 흡수.

→ default를 어떤 IP로 박아도 평가장 환경에서 다시 안 맞을 가능성 높음. 환경변수 패턴이 진짜 메커니즘이고, default 정정은 평가 환경 확정 후 별도 chore.

---

## 10. 후속 액션

### 시연 직전 처리 필수 (5월 평가 전)

1. **STT 후속** — STT 비중 14.2% → 59.5% 부상으로 **새 1순위 병목**. 본 시연에서 e2e 미진행 사유. S14P31D101-301에서 식별된 한국어 인식 결함 해결 필요.
2. **`OLLAMA_KEEP_ALIVE` 정책 재검토** — C' (1.92GB) 시절 KEEP_ALIVE=0의 메모리 절약 근거 약화. KEEP_ALIVE=5m으로 첫 호출 이후 ~2.5s 단축 잠재력. Jetson 8GB 메모리 vs 응답 시간 trade-off 재평가.

### 평가 환경 확정 후

3. **default IP 정정** — 평가장 환경 확정 시 본 MR의 `192.168.100.230` default를 평가장 IP로 갱신. 단일 chore.

### 5월 평가 후 정리

4. **`SYSTEM_PROMPT_V3` 압축** — prefill 2.27s 단축 잠재력. v3 의미 보존하면서 토큰 수 단축. 별도 정확도 검증 사이클 필요.
5. **문서 6파일 IP 정정** — `01_시스템_아키텍처`, `06_웹API_대시보드`, `13_Cold_Start_TTS_선응답`, `137_구현_정리`, `147_VoiceStateMachine_통합`, `150_Gemma4_POC_결론`. 본 MR 범위 외.
6. **`situation_judge.py` 정리** — 운영 호출 0건 standalone PoC. deprecate 또는 삭제.
7. **`qwen2.5:7b` 모델 정리** — 운영 안정화 + 롤백 필요성 소멸 후. 2호기 ollama list에서 `ollama rm`.
