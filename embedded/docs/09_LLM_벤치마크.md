# 09. LLM 프롬프트 튜닝 벤치마크

## 2026-04-13 (맥 로컬, qwen2.5:7b Q4)

### 프롬프트 최적화 과정

| 단계 | 변경사항 | 응답시간 | 테스트 명령 | 결과 | 정확 |
|------|---------|---------|------------|------|------|
| v1 | action 이름만 나열 (4개) | 0.8초 | "물 줘" | tap_desk | X |
| v2 | action 10개 + 설명 + 예시 추가 | 0.9초 | "물 줘" | push | O |
| v3 | 응답 필드 6개 (여러줄 JSON) | 3.3초 | "컵 치워줘" | pick_and_place | O |
| v4 | 한줄 JSON 압축 | 2.7초 | "컵 치워줘" | pick_and_place | O |
| v5 | temperature:0.1, num_predict:100 | 1.8초 | "컵 치워줘" | pick_and_place | O |

### 개선 요약

- v1 → v2: action 설명 추가로 **정확도 개선** (오답 → 정답)
- v3 → v5: 응답 형식 압축 + 파라미터 최적화로 **응답시간 45% 단축** (3.3초 → 1.8초)

### 프롬프트 규칙 추가 과정

| 단계 | 추가 규칙 | 테스트 명령 | 변경 전 | 변경 후 | 정확 |
|------|----------|------------|--------|--------|------|
| v6 | 불명확 대상 되묻기 규칙 + 예시 | "그거 치워" | pick_and_place (추측) | speak_only "어떤 물체를 말씀하시는 건가요?" | O |
| v7 | tap_desk 사용 제한 + speak_only 확대 | "다리가 저려" | tap_desk (오답) | speak_only "스트레칭 해보시는 건 어떨까요?" | O |
| v7 | 자리비움 시 idle/speak_only 규칙 | "나 잠깐 나갔다 올게" | tap_desk (오답) | speak_only 응답으로 개선 예정 | - |
| v7 | tts_text 말투 예시 추가 | "다리가 저려" | "로봇은 물체를 처리하는 중이므로..." | "스트레칭 해보시는 건 어떨까요?" | O |

### 다양한 명령 테스트 (v7 기준)

| 명령 | 기대 action | 실제 응답 | 응답시간 | 정확 |
|------|------------|----------|---------|------|
| "키보드 수건 덮어줘" | towel_cover | towel_cover | 0.5초 | O |
| "물 줘" | push | push | 0.9초 | O |
| "핸드폰 충전해줘" | phone_mount | phone_mount | 0.6초 | O |
| "컵 치워줘" | pick_and_place | pick_and_place | 1.8초 | O |
| "오늘 날씨 어때?" | speak_only | speak_only | 1.3초 | O |
| "집중 좀 하고 싶은데" | mode_switch | mode_switch (집중 모드) | 2.8초 | O |
| "책상 위에 뭐 있어?" | speak_only | speak_only "컵과 펜이 있습니다" | 1.3초 | O |
| "손 흔들어봐" | wave | wave | 1.0초 | O |
| "그거 치워" | speak_only (되묻기) | speak_only "어떤 물체를 말씀하시는 건가요?" | 2.2초 | O |
| "배고파" | speak_only | speak_only | 1.0초 | O |
| "다리가 저려" | speak_only | speak_only "스트레칭 해보시는 건 어떨까요?" | 2.6초 | O |
| "펜 좀 이쪽으로 가져다줘" | pick_and_place | pick_and_place (obj_003, 펜) | 2.5초 | O |
| "야 자고 있었어?" | speak_only | speak_only "안녕히 주무셨나요?" | 2.1초 | O |
| "이따 회의인데 정리 좀 해줘" | mode_switch | mode_switch (정리 모드) | 1.6초 | O |

### 발견한 문제점 및 해결

| 문제 | 원인 | 해결 |
|------|------|------|
| action 설명 없으면 오답 (v1) | LLM이 action 의미를 모름 | 각 action에 설명 + 예시 추가 |
| 불명확 대상을 임의 선택 | 물체 1개일 때 자동 추론 | 되묻기 규칙 + 예시 추가 |
| tap_desk 남용 | 행동해야 한다고 과잉 판단 | tap_desk 사용 조건 제한 |
| tts_text 어색한 말투 | 7B 한국어 생성 한계 | 말투 예시를 프롬프트에 직접 포함 |
| 실시간 정보 할루시네이션 | LLM이 모르는 정보를 지어냄 | "확인할 수 없어요" 솔직 응답 규칙 |
| 일상 대화에 행동 시도 | "자고 있었어?"에 tap_desk | 대화는 speak_only로 응답하라는 규칙 추가 |

### 모델 비교 (동일 프롬프트)

| 모델 | 한국어 이해 | 비고 |
|------|-----------|------|
| qwen2.5:0.5b | X (어깨 재활을 철도공사로 이해) | 테스트 전용 |
| qwen2.5:7b | O | 프로젝트 채택 |

### 적용한 최적화 파라미터

| 파라미터 | 값 | 효과 |
|---------|-----|------|
| temperature | 0.1 | 일관된 JSON 출력, 창의성 불필요 |
| num_predict | 100 | 최대 출력 토큰 제한, 불필요한 생성 방지 |
| stream | false | 응답 한번에 수신 |

---

## 2026-04-15 (Jetson Orin Nano 8GB, qwen2.5:7b-instruct-q4_K_M)

### 환경
- JetPack 6.2 (R36.5.0), Ollama 0.20.7
- `OLLAMA_KEEP_ALIVE=0`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_CONTEXT_LENGTH=2048`
- **Headless 필수** (GDM stop): GUI 켠 상태에선 CUDA OOM으로 모델 로드 실패
- Idle baseline (tegrastats 기준): RAM 1287/7607 MB, GR3D 0%
- Swap: 16GB swapfile (`/swapfile`), `vm.swappiness=10`

### 측정 결과 (9개 baseline 지표)

| 지표 | 값 | 비고 |
|---|---|---|
| Cold start (load) | **14.8s** | 첫 호출 모델 로드 시간 |
| Cold total | **21.8s** | Cold 전체 응답 ("컵 치워줘", 74 tok) |
| Warm total | **6.6s** | 연속 호출 ("손 흔들어봐", 64 tok, `keep_alive:5m` 임시 override) |
| eval rate | **11.1 tok/s** | warm 기준 |
| prompt eval rate | **148 tok/s** | cold 기준 (34 tok / 0.23s) |
| 피크 RAM | **6255 MB** | tegrastats, 모델 로드 시 |
| 피크 GR3D | **99%** | tegrastats, eval 구간 |
| 해제 후 RAM | **1287 MB** | idle baseline으로 복귀 |
| 해제 소요 시간 | **~1s** | `keep_alive:0` 호출 직후 ollama ps 빈 목록까지 |

### 로컬 대비 차이
- "컵 치워줘" 응답시간: 맥 로컬 **1.8s** vs Jetson Cold **21.8s** / Warm **6.6s**
- 한국어 품질: 동일 (자연스러운 존댓말, 깨짐 없음)
- Cold 오버헤드 15.2s → 후속 티켓 S14P31D101-137(Cold start 흡수)에서 다룸

### 후속 티켓 baseline 연결
- **131** 환경변수 튜닝: 위 9개 수치와 비교
- **138** tegrastats 워치독: 피크 RAM 6255 MB, 피크 GR3D 99%를 임계값 기준
- **140** IQ4_XS 비교: Q4_K_M baseline 대비 응답시간·eval rate·RAM 비교
- **136** GPU 시분할: Cold 14.8s / Unload 1s 가 팔 제어 전환 예산 기준
- **137** Cold start 흡수: Cold 21.8s vs Warm 6.6s 차이 15.2s 흡수 필요
- **132** 프롬프트 검증: Jetson 환경 한국어 품질 기준선

### 운영 주의사항
- **Headless 필수**: `sudo systemctl stop gdm3` 이후에만 로드 성공. 로봇 배포 시 GDM 비활성화 전제
- **GUI 동시 사용 금지**: Chromium/VSCode GUI 켜면 GPU available 3.6GB로 떨어져 `cudaMalloc failed: out of memory`
- **gdm3 복구**: 벤치마크 후 `sudo systemctl start gdm3`
- **Swap 효과 없음**: `cudaMalloc`은 pinned memory라 swap 회피. 메모리 확보는 GUI/브라우저 종료로만 가능

### tegrastats 로그
`embedded/llm/test/logs/tegrastats_20260415_155129.log` (1.3MB, interval=500ms)

---

## 2026-04-16 (Jetson Orin Nano 8GB, S14P31D101-131 환경변수 최적화)

### 변경 사항
130 baseline 드롭인에 아래 4개 추가:
- `OLLAMA_FLASH_ATTENTION=1`
- `OLLAMA_KV_CACHE_TYPE=q4_0`
- `OLLAMA_CONTEXT_LENGTH=4096` (2048 → 4096 확장)
- `OLLAMA_NUM_PARALLEL=1` (단일 사용자 예측성)

### 튜닝 단계별 9지표 (전부 headless + idle + 동일 프롬프트)

| 지표 | baseline (130) | FA=1 | FA+q4 CTX2048 | FA+q4 CTX3072 | FA+q4 CTX4096 | **final (+NP=1)** |
|---|---|---|---|---|---|---|
| Cold load (s) | 14.8 | 13.82 | 13.02 | 13.30 | 12.99 | **13.03** |
| Cold total (s) | 21.8 | 18.89 | 17.50 | 16.12 | 27.16* | 20.95* |
| Warm total (s) | 6.6 | 6.44 | 6.35 | 13.83* | 13.67* | 7.17 |
| eval rate (tok/s) | 11.1 | 11.31 | 11.21 | 11.18 | 11.15 | 11.17 |
| prompt eval rate (tok/s) | 148 | 170.9 | 165.3 | 172.5 | 175.3 | **171.8** |
| 피크 RAM (MB, tegrastats) | 6255 | 6040 | 5868 | 5906 | 5873 | **5885** |
| 피크 GR3D (%) | 99 | 99 | 99 | 99 | 99 | 99 |
| 해제 후 RAM (MB) | 1287 | 1010 | 946 | 950 | 894 | **900** |
| 해제 소요 (s) | ~1 | ~1 | ~1 | ~1 | ~1 | ~1 |

\* total·warm 수치 변동은 응답 토큰 길이(eval_count) 편차 때문. eval rate 는 불변.

### baseline → final 효과 요약

| 항목 | Δ |
|---|---|
| 피크 RAM | **−370 MB** (6255 → 5885) |
| 해제 후 RAM | **−387 MB** (1287 → 900) |
| prompt eval rate | **+16%** (148 → 172 tok/s) |
| CONTEXT | **2× 확장** (2048 → 4096) |
| Cold load | −1.8s (14.8 → 13.0) |
| eval rate | ≈ (11.1 → 11.2) |

### 핵심 발견

1. **FA=1 이 prompt eval 의 주 기여** (+15%). KV 접근 패턴 개선 효과.
2. **q4_0 + CTX 스윕**: CTX 2048→4096 2배 늘려도 피크 RAM 변동 없음 (짧은 프롬프트 기준). KV 캐시가 q4_0 으로 4배 압축되어 CTX 상한이 사실상 무료.
   - ⚠️ 긴 프롬프트로 KV 를 실제로 채우는 시나리오에서는 별도 재측정 필요 (132/138 과제).
3. **q8_0 은 기각**: 첫 측정에서 Cold load +21s 페널티 관찰 (헤더 누락으로 무효 판정이긴 하나, q4_0 이 RAM 절감 더 큼 + 품질은 132 에서 평가하므로 q4_0 진행).
4. **NUM_PARALLEL=1** 은 성능 영향 없음 — 단일 사용자 시나리오 (DeskMate) 에서는 기본값(동적)도 1 로 수렴. 값은 RAM 예측성 확보.

### 최종 override.conf

```ini
[Service]
Environment="OLLAMA_KEEP_ALIVE=0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_CONTEXT_LENGTH=4096"
Environment="OLLAMA_FLASH_ATTENTION=1"
```

> **KV_CACHE_TYPE=q4_0 제거됨** (2026-04-16, S14P31D101-132에서 확인):
> q4_0 KV 캐시 적용 시 출력이 깨짐 (반복 문자열 "stststst...", 중국어 혼입 등).
> f16(기본값) 롤백 후 8/8 시나리오 정상 통과. FA=1·CTX 4096 이득은 유지.

### 후속 티켓 영향

- **132 프롬프트 검증**: ~~q4_0 KV 양자화 품질 영향을 실제 프롬프트로 확인 필요.~~ → **확인 완료. q4_0은 품질 저하 확인되어 f16으로 롤백.**
- **138 워치독**: 피크 RAM 임계값 6255 → **5900 MB** 로 하향 조정 가능.
- **137 Cold 흡수**: Cold load 13s 는 여전히 흡수 필요 규모.

### tegrastats 로그 (유효 측정분)
- `tegrastats_131__20260415_232735.log` (FA=1 only, CTX 2048)
- `tegrastats_131_fa1_q4_ctx2048_20260416_002555.log`
- `tegrastats_131_fa1_q4_ctx3072_20260416_002119.log`
- `tegrastats_131_fa1_q4_ctx4096_20260416_003218.log`
- `tegrastats_131_final_20260416_003645.log` (final 설정)

무효 로그 (드롭인 `[Service]` 헤더 누락으로 env 미적용, 분석 제외): `tegrastats_131_fal_kv_q8_*.log`, `tegrastats_131_fa1_kv_q4_*.log`, `tegrastats_131_fa1_kv_q4_ctx3072_*.log`

---

## 2026-04-16 (Jetson Orin Nano 8GB, S14P31D101-132 시스템 프롬프트 v1)

### 환경
- 131 final 설정 기반, **KV_CACHE_TYPE=q4_0 제거** (f16 롤백)
- `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_CONTEXT_LENGTH=4096`, `OLLAMA_KEEP_ALIVE=0`
- Headless (GDM stop), qwen2.5:7b-instruct-q4_K_M
- temperature=0.1, num_predict=100, stream=false

### KV q4_0 품질 검증

| KV 캐시 | 결과 | 증상 |
|---------|------|------|
| q4_0 | **출력 깨짐** | 반복 문자열 ("stststst..."), 중국어 혼입, 정상 JSON 생성 불가 |
| f16 (기본) | **정상** | 한국어 자연스러움, JSON 구조 정확 |

→ **q4_0은 기각**, override.conf에서 제거 완료.

### 프롬프트 튜닝 과정

| 단계 | 변경사항 | 결과 | 실패 시나리오 |
|------|---------|------|-------------|
| 초안 | 규칙 10개, 예시 없음 | 5/8 PASS | 거북목→tap 오답, 보호물체 무시, 불명확 대상 추측 |
| 보강1 | 규칙 강조 (볼드, 구체 예시 인라인) | 6/8 PASS | 보호물체 무시, 불명확 대상 추측 |
| 보강2 | few-shot 예시 5종 추가 | **8/8 PASS** | — |

**교훈**: 7B 모델은 규칙 텍스트만으로 안전 규칙(보호물체, 되묻기)을 따르지 않음. 입출력 예시를 직접 보여줘야 정확도 확보.

### 시나리오 8종 테스트 결과 (최종 프롬프트, KV f16)

| # | 시나리오 | 기대 action | 실제 action | 응답시간 | 정확 |
|---|---------|------------|------------|---------|------|
| 5.1 | 음성명령: "컵 치워줘" | pick_and_place | pick_and_place | 24.3s | O |
| 5.2 | 졸음 감지 (자율) | tap | tap | 23.9s | O |
| 5.3 | 거북목 경고 (자율) | speak_only | speak_only | 39.9s | O |
| 5.4 | 보호 물체 거부 | speak_only | speak_only | 23.7s | O |
| 5.5 | 불명확 대상 되묻기 | speak_only | speak_only | 42.3s | O |
| 5.6 | 일상 대화 | speak_only | speak_only | 46.8s | O |
| 5.7 | 무거운 물체 (bimanual) | pick_and_place | pick_and_place | 22.9s | O |
| 5.8 | 모드 전환 | mode_switch | mode_switch | 23.1s | O |

### LLM 실제 출력 (전문)

```
5.1: {"action":"pick_and_place","target_object":"obj_001","arm":"left","destination":"home","tts_text":"컵 정리할게요!","priority":3}
5.2: {"action":"tap","target_object":null,"arm":"right","destination":null,"tts_text":"졸리시면 잠깐 스트레칭 해보세요!","priority":4}
5.3: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"목이 많이 앞으로 나와 있어요. 자세를 바로잡아 볼까요?","priority":4}
5.4: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"노트북은 보호 설정이 되어 있어서 옮길 수 없어요.","priority":3}
5.5: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"어떤 물체를 말씀하시는 건가요?","priority":1}
5.6: {"action":"speak_only","target_object":null,"arm":null,"destination":null,"tts_text":"현재 배부르시는 것 같아요. 집중에 도움이 될 만한 음료를 찾아드릴까요?","priority":1}
5.7: {"action":"pick_and_place","target_object":"obj_monitor","arm":"both","destination":"home","tts_text":"모니터 정리할게요!","priority":3}
5.8: {"action":"mode_switch","target_object":null,"arm":null,"destination":null,"tts_text":"영화 모드로 전환합니다!","priority":2}
```

### 응답시간 분석

- 전체 Cold start (첫 호출): ~24s (모델 로드 포함)
- 평균 응답시간: **28.4s** (Cold 포함, 8종 평균)
- 5.3/5.5/5.6이 35~47s로 느림: speak_only 응답 시 tts_text 생성에 토큰을 더 사용하는 경향
- 131 baseline(Warm 6.6s) 대비 느린 이유: 프롬프트가 길어짐 (few-shot 예시 5종 포함) + Cold start 매번 발생 (KEEP_ALIVE=0)

### 테스트 스크립트

`embedded/llm/test/test_prompt_v1.sh` — 시나리오 8종 자동 실행, action 일치 여부 PASS/FAIL 판정

---

## 2026-04-23 (S14P31D101-136 GPU 시분할 상태머신 실측)

### 환경

- Jetson Orin Nano 8GB, JetPack 6.2 (R36.5.0), CUDA 12.6, Ollama 0.20.7, qwen2.5:7b-instruct-q4_K_M
- `OLLAMA_KEEP_ALIVE=0` + 131 튜닝 (`FLASH_ATTENTION=1`)
- GUI 종료 (`sudo systemctl stop gdm3`)
- `scripts/run_acceptance_server.py` 기동 (127.0.0.1:9000, `coexist=False` 기본 모드)
- ActGpuProxy 600MB CUDA 상주, arbiter pause 시 `gc.collect + synchronize×2 + empty_cache`로 해제
- torch: `2.10.0+cu126` (pytorch.org/whl/cu126). 측정 당시 `uv run`이 매 호출마다 CPU 빌드로 회귀하여 `.venv/bin/python` 직접 실행으로 우회 (S14P31D101-328에서 영구 해결: `[tool.uv.sources]`에 cu126 인덱스 등록).

### 완료조건 실측 (모두 PASS)

| 완료조건 | 테스트 | 측정값 | 통과 기준 | 상태 |
|---|---|---|---|---|
| ACT↔Ollama 충돌 없음 | `test_10` + `test_30` 간접 | Ollama 500 에러 **0/100**, fallback 0건 | 0건 | ✅ **PASS** |
| 상태 전환 ≤3s (P99) | `test_20_transition_under_3s_p99` | **P50 502ms / P99 640ms** | P99 < 3000 ms | ✅ **PASS** |
| GPU 메모리 누수 없음 | `test_30_no_memory_leak_over_100_cycles` | **Δ = +17MB** (baseline 2032 → final 2049) | Δ < 150 MB | ✅ **PASS** |

### 원인분리 실험 기록 (4회)

| 차수 | 구성 | Δ | 시사 |
|---|---|---|---|
| 1 (2026-04-22) | 기본 ActProxy, pause=`empty_cache`만 | **+274MB** | ❌ GPU caching allocator 잔존 |
| 2 | `--no-act` (ACT 없음) | −174MB | ✅ Ollama 단독 누수 0 확인 → 누수는 ACT 쪽 |
| 3 | `--coexist` (ACT 상주 유지, pause 시 언로드 안 함) | +659MB | ❌ 100% Ollama 500 (OOM) — Jetson 8GB에서 ACT+Ollama 동시 상주 **물리적 불가** 실증 |
| **4** | 기본 ActProxy + `gc.collect + sync×2 + empty_cache` | **+17MB** | ✅ **누수 94% 감소** → 완료조건 ③ 충족 |

### RAM 추이 (차수 4, 옵션 A')

- tegrastats 4395 샘플, 1초 간격
- min 1639 / max 6822 / avg 4417 MB
- 오실레이션: ACT 상주(~2GB) ↔ Ollama 로드(~6.4GB) 교대
- peak 6822MB는 `peak_limit_mb=6144` 워치독 임계 초과이나 Ollama 정상 로드 범위 (130 baseline 피크 6255MB와 유사)
- 최종 idle 2049MB ≈ 시작 baseline 2032MB → 거의 완전 복구

### 전환 시간 해석 (차수 4, 옵션 A', P50=502ms)

- acquire("ollama") 시 arbiter가 `ActGpuProxy.pause()` 호출 → `gc.collect + synchronize + empty_cache + synchronize` ≈ 300ms
- release 시 `ActGpuProxy.resume()` → `torch.empty(600MB, device="cuda")` ≈ 200ms
- 왕복 500ms가 정확히 P50과 일치 — 설계 예상과 맞음
- Ollama cold load(130 baseline 14.8s)는 "상태 전환" 정의 바깥 (TTS 선응답으로 사용자에 감춤)

### 운영 로그

- `docs/logs/136_optA_tegra_20260423_143133.log` — 차수 4 tegrastats 4395 샘플
- `docs/logs/136_optA_server_20260423_143133.log` — arbiter 로그 (acquire/release/ACT pause/resume)
- `docs/logs/136_optA_test30_20260423_143133.log` — test_30 stdout
- `docs/logs/136_optA_test20_20260423_143133.log` — test_20 P50/P99
- `docs/logs/136_noact_*.log` — 차수 2 (no-act) 대조군
- `docs/logs/136_coexist_*.log` — 차수 3 (coexist 실패) 기록

### 핵심 발견

1. **03 §4 시분할 설계는 Jetson 8GB에서 필수적**. 차수 3에서 ACT+Ollama 동시 상주 불가가 실측 확정됨.
2. **pause=empty_cache 단독은 불충분**. GPU caching allocator 특성상 `gc.collect`+`synchronize` 병행이 필요. 차수 1→4에서 Δ 274→17 (94% 개선).
3. **PyTorch 공식 `+cu126` wheel은 Jetson Orin(compute 8.7)에서 kernel 미지원**. `torch.empty`(메모리 할당)는 성공하나 `torch.sum` 같은 kernel 호출은 `cudaErrorNoKernelImageForDevice`. 136은 프록시가 kernel 호출 없이도 GPU 점유 재현 가능하므로 문제 없음. 실 ACT 브링업 시 Jetson 전용 wheel(JP v61 등)로 교체 필요 — 별도 티켓.
4. **`uv run`은 pyproject.toml 기반 자동 sync**로 매 실행마다 CPU torch를 복구. 실측 내내 `.venv/bin/python` 직접 실행으로 우회. **영구 해결: S14P31D101-328 — `pyproject.toml`의 `[tool.uv.sources]`에 cu126 인덱스 등록 + torch/torchvision 직접 deps 명시. 이후 `uv run`/`uv sync` 모두 cu126 유지.**
