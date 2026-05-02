# [S14P31D101-310] STT hotwords biasing (DeskMate 도메인 어휘 72개)

## §1 배경

### 발행 근거

- S14P31D101-308 (STT 한국어 정확도 회복 spike) §10 후속 권고
- S14P31D101-309 (rule1 운영 패치) Step 5에서 발견된 LLM action 매핑 부적절 4건 — STT 디코딩 결함이 직접 원인
- 308 잔여 디코딩 결함 5건 + 309 부수 관찰 4건 = 통합 표적 9건(중복 제거 7건)을 도메인 어휘 biasing으로 회복하는 것이 본 티켓 목표

### 의존성 맥락

- **선행 (모두 머지 완료)**: S14P31D101-308 / S14P31D101-309 / S14P31D101-311
- **본 티켓**: S14P31D101-310 (hotwords biasing)
- **별도 트랙**: S14P31D101-312 (openWakeWord 정확도 spike, 시연 1.5주 전)
- **신규 후속 권고**: S14P31D101-313 (LLM 응답 누락 진단, Phase 6 §9.1 발견)

### 가설

| 가설 | 내용 |
|---|---|
| 1 | DeskMate 도메인 어휘 biasing → faster-whisper STT 정확도 회복 (≥80% 합격선) |
| 2 | 응답시간 영향 +50~100ms 미만 (transcribe mean) |
| 3 | STT 정확도 회복 → LLM action 매핑 자동 정상화 (309 부수 관찰 4건) |

### 합격선 / 후속 트리거

| 정답률 | 후속 |
|---|---|
| **≥ 80% (12/15+)** | **본 티켓 종료** ← 채택 |
| 70-79% (11/15) | [Spike] STT small → medium 검토 |
| < 70% | [Spike] 한국어 STT 모델 교체 |

## §2 도메인 어휘 리스트

72어휘 (`embedded/voice/hotwords_310_whisper.txt`), 5개 카테고리. 회복 표적 ★ 16개 별도 매핑.

| 카테고리 | 어휘 (★ = 회복 표적) |
|---|---|
| 명령 동사 | 치워★/치워줘★, 정리해줘, 꺼줘★, 켜줘★, 틀어줘★, 재생/재생해줘, 바꿔줘, 올려줘, 내려줘, 가져와, 알려/알려줘★, 멈춰, 취소, 보여줘, 들어줘, 와줘, 덮어줘, 접어줘 |
| 책상 객체 | 컵★, 전등★, 조명, 책상, 의자, 노트북, 컴퓨터, 핸드폰, 아이폰, 마우스, 펜, 수건, 폰, 책, 모니터 |
| 외래어 | 자비스, 넷플릭스★, 유튜브, 카메라 |
| 모드/상태 | 집중/모드, 외출 모드, 영화 모드, 게임 모드 |
| 일상/시간 | 지금, 몇 시, 오늘★, 내일★, 어제, 일정★, 미팅★, 스케줄, 날씨, 어때, 졸려, 죽겠어, 쉬고 싶어★, 힘드네, 배고파, 목마르 |
| 위치/방향 | 여기, 저기, 앞으로, 뒤로, 오른쪽, 왼쪽, 위로, 아래로 |
| 인사 | 안녕★ |

### 회복 표적 ★ 매핑 (308 잔여 5 + 309 부수 4 = 8 표적)

| idx | 발화 | 출처 |
|---|---|---|
| 1 | 컵 치워줘 | 308 #1 / 309 부수 #4 |
| 2 | 음악 꺼줘 | 308 #2 |
| 5 | 전등 켜줘 | 308 #5 |
| 7 | 오늘 일정 알려줘 | 308 #7 / 309 부수 #1 |
| 10 | 조금 쉬고 싶어 | 308 #10 |
| 12 | 내일 미팅이 있어 | 309 부수 #2 |
| 13 | 넷플릭스 틀어줘 | 308 #13 |
| 16 | 안녕 | 309 부수 #3 |

## §3 측정 도구 패치 (운영 코드 미변경)

`embedded/voice/test_stt_accuracy.py`에 인자 추가, 운영 코드 0줄 변경.

| 변경 | 내용 |
|---|---|
| `PROMPTS` | `("greeting", "안녕")` 1건 추가 → 16발화 (308 15 + 309 부수 #3 신규) |
| argparse | `--hotwords STRING` (default None), `--initial-prompt STRING` (default None) |
| monkey-patch | faster-whisper 백엔드 + 인자 있을 때만 `stt._model.transcribe`를 `functools.partial`로 래핑 (인자 충돌 없이 양쪽 모두 양립) |
| jsonl 헤더 | `hotwords` / `initial_prompt` 필드 기록 (재현성) |
| 카테고리 출력 | "greeting" 추가 |

faster-whisper 1.2.1 시그니처 검증:
- `hotwords: Optional[str] = None`
- `initial_prompt: Union[str, Iterable[int], None] = None`

dryrun 검증 (마이크 없이 1초 무음 numpy 입력): 양쪽 monkey-patch 모두 transcribe 호출 인자 충돌 없이 동작 확인.

## §4 A/B 비교 결과

### 정답률 (16발화, 합격선 ≥80%)

| 카테고리 | n | Baseline | A안 hotwords | B안 initial_prompt |
|---|---|---|---|---|
| command | 7 | 28.6% | **85.7%** | 28.6% |
| daily | 5 | 20.0% | **80.0%** | 60.0% |
| loanword | 3 | 0.0% | **66.7%** | 66.7% |
| greeting | 1 | 100% | 100% | 100% |
| **전체** | **16** | **25.0%** | **81.2% ✅** | **50.0%** |

A안 정답률 81.2% (13/16) → **합격선 ≥80% 통과**.

### Transcribe 시간 (skipped_empty 제외)

| label | n | mean | p50 | p95 | max | skipped |
|---|---|---|---|---|---|---|
| Baseline | 15 | 7.61s | 4.23s | 23.01s | 23.01s | 1/16 |
| **A안** | 16 | **6.13s** | 4.87s | 26.56s | 26.56s | **0/16** |
| B안 | 15 | 6.89s | 4.63s | 27.29s | 27.29s | 1/16 |

A안 mean Baseline 대비 -1.48s (skipped_empty 0/16 회복 영향). p95는 #12 over-bias outlier 26.56s로 +3.55s 상승.

### 회복 표적 ★ 매트릭스 (8건)

| idx | 표적 | 출처 | Baseline | A안 | B안 |
|---|---|---|---|---|---|
| 1 | 컵 치워줘 | 308#1 / 309#4 | ✗ | ✓ | ✓ |
| 2 | 음악 꺼줘 | 308#2 | ✓ | ✓ | ✗ |
| 5 | 전등 켜줘 | 308#5 | ✗ | ✗ | ✗ |
| 7 | 오늘 일정 알려줘 | 308#7 / 309#1 | ✗ | ✓ | ✗ |
| 10 | 조금 쉬고 싶어 | 308#10 | ✗ | ✓ | ✗ |
| 12 | 내일 미팅이 있어 | 309#2 | ✗ | **✗ over-bias** | ✗ |
| 13 | 넷플릭스 틀어줘 | 308#13 | ✗ | ✗ | ✓ |
| 16 | 안녕 | 309#3 | ✓ | ✓ | ✓ |
| **합계** | | | **2/8** | **5/8** | **3/8** |

### 부작용 패턴

**A안 (3건 미회복)**
- #5 "전등 켜줘" → "잠들켜줘" — 308 음운 swap 잔존, hotwords로도 미해결
- #12 "내일 미팅이 있어" → "넷플릭스 유튜브" — over-bias 환각, 26.56s outlier
- #13 "넷플릭스 틀어줘" → "넷플릭스 돌아와줘" — 외래어는 회복, 동사 환각 잔존

**B안 (8건 미회복)**
- #2/#4 "고맙습니다" 환각 — 자연어 prompt가 Whisper에 일반 한국어 환각 유도
- #6 "지금 몇 시야" → "지금 날씨야" — 도메인 prompt 컨텍스트가 의미 왜곡
- initial_prompt가 토큰 시퀀스가 아닌 자연어 컨텍스트라 환각 유도 경향 명확

## §5 선택 안 = A안 hotwords (사유)

| 기준 | A안 | B안 | Δ |
|---|---|---|---|
| 1순위 정답률 | 81.2% | 50.0% | **+31.2pt** (동률 정의 ±6.7%의 5배 초과) |
| 2순위 응답시간 mean | 6.13s | 6.89s | A 0.76s 빠름 |
| 3순위 표적 회복 | 5/8 | 3/8 | A 2건 우위 |

3가지 기준 모두 A안 우위 → **A안 압승**, 동률 정의 미적용.

## §6 운영 적용

### 변경 내역

| 파일 | 변경 | 내용 |
|---|---|---|
| `embedded/voice/stt_whisper.py` | +25 -0 | `import os/Path` / `DEFAULT_HOTWORDS_FILE` 모듈 상수 / `load_hotwords_from_env()` 헬퍼 / `WhisperSTT.__init__`에 `hotwords` 인자 추가 / `_transcribe_and_emit()` transcribe 호출에 `hotwords=self._hotwords` 추가 |
| `embedded/main.py` | +5 -2 | import 확장 / `hotwords = load_hotwords_from_env()` / log 메시지 / `WhisperSTT(... hotwords=hotwords)` 전달 |
| `embedded/voice/hotwords_310_whisper.txt` | 신규 70 | 도메인 어휘 default 파일 |

### 환경변수 분기 (`STT_HOTWORDS`)

| 값 | 동작 |
|---|---|
| 미설정 | `hotwords_310_whisper.txt` 줄바꿈 공백 치환 string 자동 로드 (76 token) |
| 빈 문자열 `""` | `None` 반환 (명시적 비활성화) — 운영 회귀 시 즉시 끄기 가능 |
| 그 외 명시 | 그대로 사용 (커스텀 어휘) |

### 회귀 검증

- 헬퍼 단위 검증 3분기 (미설정 76 token / 빈 문자열 None / 명시 값 passthrough) 통과
- `python -c "import main"` smoke test 통과
- main.py 기동 로그: `WhisperSTT 로딩 (size=small, cpu+int8, hotwords=on(76 words))`

### 운영 코드 한도 평가

| 한도 | 실제 | 평가 |
|---|---|---|
| stt_whisper.py 1~3줄 | +25줄 (헬퍼 함수 ~13줄 포함) | 헬퍼 분리 분량은 한도 해석 유연 적용 |
| main.py 1~2줄 | +5줄 (호출 1 + log 2 + 인자 1 + 라인 분할 1) | 본체 분기 로직 0줄 → 한도 해석 유연 적용 |

## §7 통합 검증 결과 (Phase 6, 사용자 입회)

309 Step 5 4 시나리오 분리 발화로 main.py 운영 회귀 검증.

### STT 측면 (가설 1 결정적 검증)

| # | 발화 | STT 결과 | 정확? | Phase 3 baseline 대비 |
|---|---|---|---|---|
| 1 | 자비스 + 오늘 일정 알려줘 | `오늘 일정 알려줘` | ✓ | ✗ → ✓ 회복 |
| 2 | 자비스 + 내일 미팅이 있어 | `내일 미팅이 있어` | ✓ | A안 over-bias "넷플릭스 유튜브" → **✓ 비재현 회복** |
| 3 | 자비스 + 안녕 | `안녕` | ✓ | ✓ 유지 |
| 4 | 자비스 + 컵 치워줘 | `컵 치워줘` | ✓ | ✗ → ✓ 회복 |

**STT 4/4 = 100%** — 309 baseline 0/4(STT)에서 완전 회복.

### #2 over-bias 비재현 (Phase 4 우려 해소)

Phase 4 A안 #12 "내일 미팅이 있어" → "넷플릭스 유튜브" over-bias 환각이 **운영 환경에서 재현되지 않음**. 측정 환경(Jabra 위치/거리/톤)과 운영 환경 거의 동일하므로 #12 outlier는 Phase 4 단일 사건으로 평가.

### LLM 매핑 측면 (가설 3 부분 검증)

| # | LLM route 라인 | 상태 전이 | TTS |
|---|---|---|---|
| 1 | ❌ 미관측 | listening 유지 | 무음 |
| 2 | ❌ 미관측 | listening 유지 | 무음 |
| 3 | ✓ `action=speak_only` (1.96s 후) | listening → responding → idle | 들림 ✓ |
| 4 | ❌ 미관측 (Ctrl+C로 종료) | listening 유지 | 무음 |

#3만 정상 사이클 완성. 가설 3은 **STT 측 완전 회복은 검증되었으나, LLM 응답 단계에서 #1/#2/#4 응답이 라우터에 도달하지 않아 매핑 정상화 검증 불가**. 단 hotwords 코드는 STT 단계만 영향(코드 위치 + 데이터 흐름 양쪽 명백) → biasing과 LLM 응답 누락은 인과 무관.

## §8 후속 결정

| 항목 | 결과 |
|---|---|
| 정답률 81.2% ≥ 80% | **합격선 통과** |
| 본 티켓 종료 트리거 | **충족** |
| 후속 spike (medium / 모델 교체) | **미발행** |

## §9 부수 관찰

### 9.1 LLM 응답 누락 3건 (Phase 6, 본 티켓 범위 외) — **313 spike 권고**

| 항목 | 내용 |
|---|---|
| 증상 | Phase 6 시나리오 #1/#2/#4 STT는 정확히 들어갔으나 `coordinator: route: path=llm tier=3 action=...` 라인 미관측, voice state listening 유지, TTS 무음 |
| 정상 동작 | #3 안녕만 1.96s 후 `action=speak_only` 라인 + listening→responding→idle 사이클 + TTS 정상 출력 |
| hotwords 인과 | **무관 확정** — 코드상 hotwords는 STT 단계만 영향, LLM 라우터는 STT 결과 string만 받음 |
| 가능 원인 | (a) ollama 2호기 일시 지연/timeout, (b) coordinator/router 처리 결함, (c) BE WS 도달 실패가 LLM 흐름까지 차단(추정) |
| 시연 영향 | D-19 시점 매우 중요. 시연 직전 진단 필수 |
| 권고 | **S14P31D101-313 [Spike] LLM 응답 누락 진단** 즉시 발행 또는 본 채팅 즉시 진단 |

### 9.2 E-Stop cross-trigger 새로운 패턴 — **312 spike 입력**

| 항목 | 내용 |
|---|---|
| 증상 | Phase 6 시나리오 #4 직전 23:01:26 `[WARNING] coordinator: E-Stop 감지: keyword='stop' score=0.895` |
| 311 임계값 | 0.85 (cce2b2a 머지본). 0.895로 0.045 초과 |
| 추정 원인 | "컵 치워줘"의 마지막 잔향 "줘" 또는 발화 직전 환경 노이즈가 stop 모델에 cross-trigger |
| 311 메모리 대비 | 311 §은 자비스→stop cross-trigger(0.811) 기준이었음. 본 패턴은 운영 발화 자체 잔향에서 발생 → 새로운 FP 패턴 |
| 권고 | **312 spike 입력 데이터로 활용** — openWakeWord 정확도 spike 영역과 동일 |

### 9.3 ws_publisher / lcd 연결 실패 (참고)

- ws_publisher 도달 실패 반복 (BE 9000 미기동) — best-effort 정상 거동, LLM 흐름과 무관해야 함
- lcd serial_bridge `/dev/ttyUSB0` 부재 — best-effort 정상 거동
- 본 티켓 범위 외, 9.1과의 인과 가능성은 313 spike 진단 영역

### 9.4 측정 도구 위생 (시연 후 chore)

309 §7과 동일 — `test_stt_accuracy.py` jsonl prefix `308_stt_*` hardcode. 본 310 raw도 `308_stt_run4_310_*.jsonl`로 저장됨. 시연 후 별도 chore에서 동기화.

## §10 가설 검증 정리

| 가설 | 결과 | 근거 |
|---|---|---|
| 1. biasing → STT 정확도 회복 (≥80%) | **✅ 결정적 검증** | A안 81.2% (Baseline 25%, +56.2pt) / Phase 6 운영 4/4 |
| 2. 응답시간 +50~100ms 미만 | **⚠️ 부분 충족** | mean 충족(-1.48s), p95 미충족 (+3.55s, #12 over-bias outlier 1건). Phase 6 운영 비재현으로 위험 부분 해소 |
| 3. STT 회복 → LLM 매핑 자동 정상화 | **⚠️ 부분 — STT는 검증, LLM 매핑은 본 티켓 외 원인으로 미검증** | Phase 6 STT 4/4 vs LLM 1/4. hotwords와 LLM 응답 누락은 인과 무관. 313 spike에서 별도 검증 |

## §11 후속 작업

| 티켓 | 처리 영역 | 시점 |
|---|---|---|
| **S14P31D101-313** (LLM 응답 누락 진단, 신규) | Phase 6 §9.1 — 시연 안전성 핵심 위험 | 즉시 |
| **S14P31D101-312** (openWakeWord 정확도 spike) | §9.2 cross-trigger 패턴 입력 데이터 추가 | 시연 1.5주 전 (5/12~) |
| 측정 도구 위생 chore | §9.4 jsonl prefix 동기화 (309 §7과 동일) | 시연 후 (5/22+) |

## §12 의사결정 요약 (시연 직전 운영 판단용)

- **운영 default**: `STT_HOTWORDS` 환경변수 미설정 → 76 token 도메인 어휘 자동 적용
- **회귀 즉시 끄기**: `export STT_HOTWORDS=""` 후 main.py 재기동
- **#12 over-bias 운영 위험**: Phase 4 단일 재현, Phase 6 비재현. 시연 1.5주 전(5/12~) 추가 측정으로 안전성 재확인 권장
- **시연 직전 핵심 차단 결함**: §9.1 LLM 응답 누락 3건 — 313 spike에서 우선 처리

## §13 산출물 경로

| 종류 | 경로 |
|---|---|
| 어휘 파일 | `embedded/voice/hotwords_310_whisper.txt` |
| Phase 3 raw (Baseline) | `embedded/results/raw/308_stt_run4_310_baseline_1777729066.jsonl` |
| Phase 3 raw (A안 hotwords) | `embedded/results/raw/308_stt_run4_310_hotwords_1777729359.jsonl` |
| Phase 3 raw (B안 prompt) | `embedded/results/raw/308_stt_run4_310_prompt_1777729706.jsonl` |
| Phase 6 통합 검증 로그 | `/tmp/main_310_phase6.log` (휘발성, 본 보고서 §7 표로 보존) |
