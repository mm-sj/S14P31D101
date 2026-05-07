# S14P31D101-327 시연 직전 STT/TTS 안정성·최적화 점검

> 작성: 2026-05-06 / 머지 대기
> 적용: 1호기 (Jetson Orin Nano Super 8GB, JetPack 6.2)
> Closes: S14P31D101-327 (시연 우산 티켓, 단일 MR, `feedback_ticket_bundle_pattern`)

---

## 0. TL;DR

| 항목 | 결과 |
|---|---|
| Spike 1 — STT GPU 가속 (dustynv cu126 wheel) | **No-Go** (cu126 wheel 부재, cu128/129는 driver 미스매치, 322 native 빌드 합격선 5/7 미달) |
| Spike 3 — STT→LLM 직렬 구간 측정 | **No-Go** (코드 분석: 추가 병목 후보 부재) |
| Spike 2 — TTS 외부 의존성 제거 | **PASS (옵션 B 채택)** — 시연 핵심 응답 사전 캐싱 + edge-tts silent fallback |
| MeloTTS 시도 (A1 / 옵션 D / D-1) | **모두 No-Go** — numpy / jsonlines / torchaudio CUDA wheel 누적 충돌 |
| 회귀 테스트 | **11/11 PASS** (`tts/test_cache_fallback.py`) |
| 시연 영향 | **+** offline-safe 16종 발화 / **0** LLM warm 2.47s 회귀 (315) / **0** TTS 첫 음성 0.000s 회귀 (324) |

---

## 1. 배경

시연 5주차 진입. 327 우산 티켓으로 잔여 최적화 후보 3건 점검:
- **L** LM warm 2.47s (315) — 한계 도달
- **T** TS 첫 음성 0.000s (324) — 한계 도달
- 잔여 후보 3건 spike

`feedback_ticket_bundle_pattern` 정신에 따라 단일 티켓·단일 MR 운영.

## 2. Spike 결과 종합표

| Spike | 가설 | 결과 | 사유 / 학습 |
|---|---|---|---|
| 1 | dustynv cu126 wheel로 ctranslate2 GPU 가속 | **No-Go** | `pypi.jetson-ai-lab.io/jp6/cu126/`에 ctranslate2 wheel 부재. cu128/cu129는 호스트 driver(CUDA 12.6)에서 `libcudart.so` 미스매치 (321 검증). 322가 이미 native 빌드 + 합격선 5/7 미달이라 wheel 출처 변경해도 결과 동일 |
| 3 | stt_command → reason() 사이 추가 병목 후보 | **No-Go** | 코드 분석: `send_stt_command` = 큐 put_nowait(비동기), `pre_response`는 의도된 무음 흡수(324 첫 음성 0.000s 입증), `route → reason()`은 LLM 추론 시간 자체(315 warm 2.47s). 추가 병목 후보 없음 |
| 2 (A1) | piper 한국어 voice fallback | **No-Go** | piper 공식 voices에 ko/ko_KR **부재** (35개 언어 중 한국어 없음). HF 커뮤니티 모델 검색 0건 |
| 2 (옵션 D) | MeloTTS Korean — gruut 한국어 미호출 가설 | **No-Go** | 가설 자체는 PASS (gruut 2.2.3 = de/en/es/fr만 설치 확인). 그러나 numpy 충돌 → jsonlines 충돌 → torchaudio CUDA 13 wheel 미스매치(`libcudart.so.13`) 누적 차단. tokenizers 0.22.2 → 0.13.3 다운그레이드 위험도 동반 발견 |
| 2 (옵션 B) | 시연 핵심 응답 사전 캐싱 + edge-tts silent fallback | **PASS** | 의존성 0 추가, 회귀 11/11, offline-safe 16종 |

### 2.1 Spike 1 정찰 결과 (PyPI 미러 정찰)

| 인덱스 | ctranslate2 wheel | 호스트 호환 |
|---|---|---|
| `jp6/cu126/` | ❌ 부재 | (해당 없음) |
| `jp6/cu128/` | ✅ 4.5.0 | ❌ driver R570+ 필요 |
| `jp6/cu129/` | ✅ 4.6.0 (cp310/cp312) | ❌ driver R570+ 필요 |

→ 322 native 빌드 wheel(`embedded/wheels/ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl`)이 이미 호스트 호환 자산으로 보존됨. 미래 GPU 트랙은 driver R570+ 업그레이드 후 다시 진입 가능 (322 백로그).

### 2.2 옵션 D 누적 충돌 패턴

```
1차: numpy>=2.0 (Jabis) vs gruut→numpy<2.0
   → override-dependencies로 해결

2차: lerobot→jsonlines>=4.0 vs gruut→jsonlines<1.3
   → override-dependencies로 해결 (설치 통과)

3차: torch 2.10.0+cpu (Jabis 환경) vs torchaudio 2.11.0 PyPI wheel(CUDA 13)
   → libcudart.so.13 부재로 melo.api import 실패
   → 옵션 D-1 진입 직전 사용자 결정으로 spike 종료
```

학습: **MeloTTS는 numpy/jsonlines/torch 페어 매치까지 모두 강제 override 가능하지만, ARM64 + CUDA 12.6 + Jetson 조합에서 wheel 매트릭스 누적 위험 매우 큼**. 향후 한국어 TTS 후보 평가 시 본 패턴 회피 권고.

## 3. 옵션 B 아키텍처 (3-layer fallback)

| Layer | 트리거 | 동작 | 비고 |
|---|---|---|---|
| 1. cache hit | 정규화 후 manifest 매칭 | 사전 합성 wav 즉시 재생 | offline-safe |
| 2. online | cache miss | edge-tts 호출 (`TTS_FALLBACK_TIMEOUT_S`, 기본 3.0s) | 기존 경로 |
| 3. fail message | timeout / 예외 | 사전 캐싱 "잠시 음성 출력이 지연되고 있어요." wav | 마지막 보루 |

### 3.1 변경 파일

| 파일 | 변경 |
|---|---|
| `embedded/tts/cache_manifest.py` | 신규 — DEMO_RESPONSES 16종 + FAIL_MESSAGE + 정규화/hash/lookup 함수 |
| `embedded/tts/cache_builder.py` | 신규 — CLI, idempotent, edge-tts 합성 |
| `embedded/tts/engine/player.py` | `speak()` 진입점 추가 (3-layer 분기). `play_file` / `play_pcm` 등 기존 API 보존 |
| `embedded/pipeline/coordinator.py` | `_speak()`에서 `synthesize_to_file + play_file` → `player.speak()` 일원화. unused import 정리 |
| `embedded/docs/325_시연_운영_매뉴얼.md` | §3.4 신설 + §5.2 ENV 표 3건 추가 |
| `embedded/.gitignore` | `tts/cache_demo/` 추가 |
| `embedded/tts/test_cache_fallback.py` | 신규 — 11 단위 테스트 |

### 3.2 매니페스트 (16종 + 1)

source-of-truth: `mode/router.py` keyword path + `llm/prompt_v3.py` 시연 예시.

| 카테고리 | 건수 |
|---|---|
| 모드 전환 (focus / outing / movie / game) | 4 |
| "이미 X 모드예요" | 4 |
| LLM 응답 시연 예시 (되묻기 / 보호 / pick_and_place / tap / 거북목 / 거절 / 실시간) | 8 |
| **DEMO_RESPONSES 합계** | **16** |
| FAIL_MESSAGE | 1 |

정규화: 좌우 공백 strip + trailing 구두점(`. ! ? …`) 제거. 6개 변형 동일 hash 매핑 검증 완료.

### 3.3 ENV 외부화

| ENV | default | 의미 |
|---|---|---|
| `TTS_FALLBACK_ENABLED` | `1` | 옵션 B 토글. `0` 시 legacy edge-tts only 회귀 |
| `TTS_FALLBACK_TIMEOUT_S` | `3.0` | edge-tts 호출 timeout (cache miss 시 적용). 잘못된 값은 default로 fallback |
| `TTS_CACHE_DIR` | `embedded/tts/cache_demo/` | wav 저장 위치 |

## 4. 회귀 테스트 (11/11 PASS)

`embedded/tts/test_cache_fallback.py` — `python -m unittest tts.test_cache_fallback`.

| # | 시나리오 | 검증 | 결과 |
|---|---|---|---|
| 1 | 정규화 6변형 → 동일 hash | trailing 구두점/공백 흡수 | ✅ |
| 2 | Layer 1 cache hit | manifest 텍스트 → cache wav, edge-tts 호출 0회 | ✅ |
| 3 | Layer 1 정규화 매칭 | "집중 모드로 전환할게요." (마침표) → cache hit | ✅ |
| 4 | Layer 2 cache miss | 외부 텍스트 → edge-tts 호출 | ✅ |
| 5 | offline + cache hit | edge-tts 강제 실패 mocking에도 cache hit이면 호출 자체 0회 | ✅ |
| 6 | Layer 3 timeout | `asyncio.TimeoutError` → fail message wav 재생 | ✅ |
| 7 | Layer 3 일반 예외 | `ConnectionError` → fail message wav 재생 | ✅ |
| 8 | `ENABLED=0` | `_speak_legacy` 호출, cache 무시 | ✅ |
| 9 | `TIMEOUT_S` ENV | "5.5" → `_timeout_s() == 5.5` | ✅ |
| 10 | `TIMEOUT_S` 잘못된 값 | "abc" → default 3.0 | ✅ |
| 11 | fail wav 미생성 | 무음 처리 + error 로그 | ✅ |

`Ran 11 tests in 0.030s` / `OK`.

### 4.1 무회귀 확인

| 트랙 | 검증 | 결과 |
|---|---|---|
| 315 LLM warm 2.47s | `reason.py` 미변경 | ✅ 코드 영향 0 |
| 324 첫 음성 0.000s | `maybe_play_pre_response` 미변경 | ✅ 코드 영향 0 |
| 314 STT small CPU | `stt_whisper.py` 미변경 | ✅ 코드 영향 0 |
| 326 STT 환각 차단 | `stt_whisper.py` 미변경 | ✅ 코드 영향 0 |
| log pattern | `coordinator._speak`의 "speak: 합성 시작/재생 시작/재생 종료" → "speak: 시작/종료" | ⚠️ 측정 도구 측에서 패턴 변경 시 적응 필요. 운영 영향 0 |

## 5. 시연 직전 절차

```bash
cd embedded
.venv/bin/python -m tts.cache_builder
# done — built=N skipped=M total=17  (manifest 17건, ~336K)
```

manifest 텍스트 추가/수정 시 위 명령 재실행. hash 기반 idempotent로 변경 없는 항목은 skip.

## 6. 학습 / 후속 입력

### 6.1 옵션 D 학습 — gruut 한국어 미포함 확정

gruut 2.2.3 설치 시 `gruut-lang-de/en/es/fr`만 따라옴. 한국어는 별도 G2P (g2pkk)로 처리. 향후 한국어 TTS 후보 평가 시:
- gruut 의존 모델은 한국어 시 g2pkk 우회 경로 검증 필수
- ARM64 + CUDA 12.6 + Jetson 조합에서 torchaudio wheel 매트릭스 사전 정찰 필수
- numpy 2.x 정책 + 다른 모델의 numpy<2.0 강제 pin은 override로 우회 가능하지만 jsonlines/tokenizers 등 cascade 충돌 30~50% 확률

### 6.2 별건 발견 — torch 2.10.0+cpu (운영 영향 부분)

327 spike 시작 시점 baseline에서 `torch.cuda.is_available() == False` 확인:
- STT (314 ctranslate2) / wake (ONNX) / LLM (ollama 외부) / TTS (edge-tts 외부) 운영 영향 0
- YOLO (ultralytics) GPU 가속 손실 가능성 — vision 모듈 별건 측정 필요
- 327 범위 외, 별도 티켓 검토 권고

### 6.3 cache miss 흡수 정책 (의도)

LLM이 manifest 외 텍스트를 새로 생성하면 cache miss → Layer 2 edge-tts. 시연 5주차 자원 집중 정신에 따라 LLM 출력 텍스트 정규화 강화는 본 티켓 scope 외. Layer 2/3가 모든 cache miss를 수용.

## 7. 인용 source map

| 항목 | source |
|---|---|
| Spike 1 dustynv 정찰 | `pypi.jetson-ai-lab.io/jp6/cu{126,128,129}/` 인덱스 (3건 fetch) |
| Spike 3 직렬 구간 분석 | `embedded/network/ws_publisher.py:138-159`, `embedded/pipeline/coordinator.py:112-150` |
| MeloTTS A1 numpy 충돌 | `uv add melotts` resolver 출력 |
| MeloTTS 옵션 D | `pyproject.toml [tool.uv] override-dependencies` (numpy + jsonlines), `melo.api` import OSError |
| 옵션 B 코드 | `tts/cache_manifest.py` / `tts/cache_builder.py` / `tts/engine/player.py:speak()` / `pipeline/coordinator.py:_speak()` |
| 회귀 테스트 | `tts/test_cache_fallback.py` (11 tests) |
| 매뉴얼 | `docs/325_시연_운영_매뉴얼.md` §3.4 + §5.2 |

## 8. 머지 정보

- 작업 브랜치: `S14P31D101-327-feat-demo-stability-em`
- target: `em`
- spike 브랜치 흔적: 옵션 D 시도 2회(`spike-melotts-em` / `spike-melotts-override-em` / `spike-melotts-override2-em`) 모두 폐기 — 본 보고서로 인용 보존
