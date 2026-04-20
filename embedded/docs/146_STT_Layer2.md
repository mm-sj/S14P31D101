# S14P31D101-146 · Layer 2 STT 노드 구현

담당: 김현준 · 선행: S14P31D101-145 (Layer 1 웨이크워드 Phase 2)

---

## 0. 작업 목적

Layer 1(웨이크워드 감지) 뒤에 붙는 **Layer 2 전체 발화 STT**를 구현한다.
145에서 `자비스` 감지 시점의 트리거를 받아 사용자의 명령/발화를 텍스트로
변환하고, 상위 인텐트 처리기에 넘길 콜백 인터페이스를 노출한다.

완료 조건: **한국어 인식 정확도 80% 이상** 달성.

## 1. 설계 결정

### 1.1 ROS2 제거

| 초안 (Jira 본문) | 실제 구현 |
|---|---|
| ROS2 노드 + 토픽 발행 | **순수 Python 모듈 + 콜백 인터페이스** |
| `/stt/text` 토픽 구독 | `on_text: Callable[[str], None]` |

**ROS2를 쓰지 않기로 결정**한 이유:
- 2호기 내부는 단일 프로세스로 동작해도 충분한 규모
- ROS2 Humble 미설치 상태에서 설치 시간(~30분) + 학습 곡선 투입 대비 이득 없음
- 외부 통신(1호기↔2호기)은 이미 WebSocket JSON으로 확정됨 (`docs/07`)

### 1.2 STT 엔진 — Whisper로 최종 채택 (Zipformer 교체)

Jira 본문은 `Whisper/Sherpa 등`으로 열어뒀고, 144/145 세션에서 sherpa-onnx
Zipformer-Korean을 키워드 감지 재료로 도입했던 경로로 처음엔 Zipformer부터
측정했다. **결과적으로 80% 기준을 못 찍어 faster-whisper로 swap**.

전환 근거는 §5 실측 4-run 비교 + §6 원인 분석 참조.

## 2. 산출물

### 신규 파일

```
embedded/voice/
├── stt.py                       # StreamingSTT (sherpa-onnx 래퍼) — 비교/fallback용 보존
├── stt_whisper.py               # WhisperSTT (faster-whisper 래퍼) ← 최종 채택
├── voice_pipeline.py            # detector + STT fan-out 오케스트레이터 (백엔드 무관)
├── test_stt_accuracy.py         # 15발화 인터랙티브 정확도 측정 (--backend 스위치)
├── hotwords_ko.txt              # 명령 어휘 raw text (sherpa hotwords 시도, 현재 미사용)
└── hotwords_ko.cjkchar.txt      # 위 파일 cjkchar 분할본 (Run 2 시도, 효과 없음)
```

### 의존성 추가 (`embedded/pyproject.toml`)

- `sherpa-onnx>=1.12.0`
- `faster-whisper>=1.2.1` (→ `ctranslate2`, `tokenizers` 자동 추가)

### 인터페이스 요약

```python
from voice.detector import MultiWakeWordDetector
from voice.stt_whisper import WhisperSTT
from voice.voice_pipeline import VoicePipeline

detector = MultiWakeWordDetector(
    keyword_models={"jarvis": "jarvis_ko.onnx"},
    thresholds={"jarvis": 0.6},
    cooldowns={"jarvis": 1.5},
)
stt = WhisperSTT(model_size="small", device="cpu", compute_type="int8", language="ko")

pipeline = VoicePipeline(detector, stt, on_text=lambda text: print("STT:", text))
pipeline.run()  # 블로킹, Ctrl+C로 종료
```

`StreamingSTT`(sherpa)도 `WhisperSTT`와 동일 인터페이스(`start_session`/`feed`/`stop_session`/`is_active`)를 제공하므로 `VoicePipeline`에 드롭인 교체 가능하다.

## 3. 아키텍처

### 오디오 fan-out (마이크 경합 해결)

```
sd.InputStream (float32, 16kHz, 1280 samples/chunk)
    ↓
audio_callback → deque (비동기 큐)
    ↓
VoicePipeline.run() 루프
    ├─→ detector.check_triggers(int16 변환)  # Layer 1 (warmup 후)
    │        ↓
    │    "jarvis" 감지 → stt.start_session()
    │
    └─→ stt.feed(float32 원본)  # Layer 2 (세션 active 시에만)
             ↓
         (백엔드별 처리)
             ↓
         endpoint/timeout 도달 → on_text(text) 콜백
```

### 백엔드별 내부 차이

| 항목 | StreamingSTT (sherpa) | WhisperSTT (faster-whisper) |
|---|---|---|
| 디코딩 모드 | 스트리밍 (feed 중 점진 디코드) | 배치 (endpoint 시 전체 전사) |
| AGC | 내장 (노이즈 게이트 + AGC) | 없음 (Whisper 학습 분포 신뢰) |
| Endpoint | sherpa native (rule1/rule2/rule3) | 자체 VAD (RMS 기반 trailing silence) |
| 응답 지연 | <100ms (스트리밍) | **4~5초** (전사 배치) |
| 메모리 | ~140MB (int8) | ~600MB (small int8) |
| 모델 로드 | ~1초 | ~20~30초 (캐시 후) |

### 세션 수명

1. 웨이크 감지 → `stt.start_session(on_text=...)`
2. 이후 청크들을 `stt.feed(chunk_f32)`로 공급
3. 종료 조건 (자동):
   - **endpoint**: 발화 중 꼬리 침묵 (rule2, 0.8s)
     / 발화 시작 전 허용 대기 (rule1, 측정 시 5.0s)
   - **timeout**: 세션 총 길이 15s
   - **강제 종료**: `stop_session()` 호출
4. `on_text(text)`는 별도 스레드에서 실행 (콜백 내에서 다시 start_session 안전)

### "자비스" 꼬리 차단

웨이크 감지된 청크는 "자비스" 꼬리가 섞여 있으므로 STT에 공급하지 않고 skip.
다음 청크부터 STT로 들어감 → 80ms 한 청크 드롭.

## 4. 정확도 측정 프로토콜

### 설정

- 장비: Jetson Orin Nano 2호기 + Jabra SPEAK 410 USB
- 발화 셋: 15개 (명령형 7 + 일상 대화 5 + 외래어 포함 3)
- 지표: CER(글자 오류율, 공백·문장부호 제거 후 Levenshtein/len_ref) + 단순 정답률(exact match)

### 발화 프롬프트

- 명령형: `컵 치워줘`, `음악 꺼줘`, `집중 모드로 바꿔줘`, `이거 여기 올려줘`, `전등 켜줘`, `지금 몇 시야`, `오늘 일정 알려줘`
- 일상: `오늘 날씨 어때`, `졸려 죽겠어`, `조금 쉬고 싶어`, `이거 진짜 힘드네`, `내일 미팅이 있어`
- 외래어: `넷플릭스 틀어줘`, `유튜브 재생해줘`, `아이폰 위치 알려줘`

측정 재현:
```bash
cd embedded && uv run python -m voice.test_stt_accuracy              # whisper (기본, 채택 엔진)
cd embedded && uv run python -m voice.test_stt_accuracy --backend=sherpa  # 비교용 baseline
```

## 5. 실측 결과 — 4-run 비교

총 4종 구성을 시도해 정확도를 비교했다.

| Run | 엔진 / 설정 | 전체 정답률 | 명령형 | 일상 | 외래어 | 평균 CER |
|---|---|---|---|---|---|---|
| 1 | sherpa int8 + greedy + no hotwords | 26.7% | 14.3% | 60.0% | 0.0% | 48.17% |
| 2 | sherpa fp32 + beam + cjkchar hotwords(2.0) | 6.7% | 0.0% | 20.0% | 0.0% | 70.0% |
| 3 | sherpa fp32 + greedy + no hotwords | 13.3% | 14.3% | 20.0% | 0.0% | 65.54% |
| **4** | **whisper-small int8 CPU + beam5** | **80.0%** | **85.7%** | **80.0%** | **66.7%** | **6.24%** |

### 합격 기준 (80%) — **Run 4에서 달성** ✅

### Run 4 상세

```
전체      : 정답률 80.0% | 평균 CER 6.24% (n=15)
command   : 정답률 85.7% | 평균 CER 3.57% (n=7)
daily     : 정답률 80.0% | 평균 CER 8.00% (n=5)
loanword  : 정답률 66.7% | 평균 CER 9.52% (n=3)
```

| # | 카테고리 | 정답 | 인식 결과 | CER |
|---|---|---|---|---|
| 1 | command | 컵 치워줘 | **컵 치워줘** | 0.0% ✓ |
| 2 | command | 음악 꺼줘 | **음악 꺼줘** | 0.0% ✓ |
| 3 | command | 집중 모드로 바꿔줘 | 집중 모두를 바꿔줘 | 25.0% |
| 4 | command | 이거 여기 올려줘 | **이거 여기 올려줘** | 0.0% ✓ |
| 5 | command | 전등 켜줘 | **전등켜줘** | 0.0% ✓ |
| 6 | command | 지금 몇 시야 | **지금 몇 시야?** | 0.0% ✓ |
| 7 | command | 오늘 일정 알려줘 | **오늘 일정 알려줘** | 0.0% ✓ |
| 8 | daily | 오늘 날씨 어때 | **오늘 날씨 어때?** | 0.0% ✓ |
| 9 | daily | 졸려 죽겠어 | 돌려줬겠어 | 40.0% |
| 10 | daily | 조금 쉬고 싶어 | **조금 쉬고 싶어** | 0.0% ✓ |
| 11 | daily | 이거 진짜 힘드네 | **이거 진짜 힘드네** | 0.0% ✓ |
| 12 | daily | 내일 미팅이 있어 | **내일 미팅이 있어** | 0.0% ✓ |
| 13 | loanword | 넷플릭스 틀어줘 | **넷플릭스 틀어줘** | 0.0% ✓ |
| 14 | loanword | 유튜브 재생해줘 | 유튜브 재산을 해줘 | 28.6% |
| 15 | loanword | 아이폰 위치 알려줘 | **아이폰 위치 알려줘** | 0.0% ✓ |

12/15 완벽 인식. 나머지 3개도 CER 25~40% 수준의 부분 오인식 (auditive confusable하지만 의미는 유지).

## 6. 원인 분석 — 왜 Zipformer는 실패하고 Whisper는 성공했는가

### 6.1 Zipformer-Korean(KsponSpeech)의 한계

1. **KsponSpeech는 자연발화 긴 대화 코퍼스**. 2~3어절 고립 명령어(컵 치워줘, 전등 켜줘)는 분포 밖.
2. **BPE subword 단위 학습**: 짧은 발화는 subword 컨텍스트 부족 → 디코더가 잘못된 경로 선호 (`컵 치워줘 → 어 치웠죠`).
3. **외래어 명령 분포 희소**: stem은 잡지만 종결어미 완성을 엉뚱하게 함 (`넷플릭스 틀어줘 → 넷플릭스 프로젝트`).
4. **hotword biasing 사용 불가**: 배포본에 bpe.vocab(token↔score) 파일이 없어 BPE 모드 hotwords 불가. cjkchar 모드는 BPE-trained 모델과 정렬 실패 → Run 2에서 디코더 파괴(6.7%).
5. **fp32도 이득 없음**: Run 3에서 int8 대비 오히려 나빠짐. ARM CPU int8 최적화가 실전적으로 유리.

144/145 세션 노트에 이미 명시된 리스크가 실측으로 확인됨 — sherpa Zipformer를 Layer 1 KWS 보조(ASR-as-KWS)로 쓰는 건 괜찮지만 **Layer 2 본 STT로는 부적합**.

### 6.2 Whisper가 잘 맞는 이유

1. **멀티도메인 + 다국어 공용 코퍼스**: 680k시간 학습, 명령·대화·외래어 분포 커버리지가 넓음.
2. **Attention 기반 encoder-decoder**: 짧은 발화도 컨텍스트를 전체 관찰 후 디코딩 → subword 컨텍스트 부족 이슈 없음.
3. **외래어/고유명사 강함**: 영어 학습 비중 큰 덕에 "넷플릭스/유튜브/아이폰" 등을 stem만이 아니라 명령 구조 통째로 인식.
4. **non-streaming 특성을 측정 시나리오가 허용**: 웨이크워드 후 발화는 보통 2~5초 짧은 명령이고, endpoint 후 배치 전사가 UX 허용 범위 내.

## 7. 트레이드오프 — 응답 지연

**Whisper는 배치 엔진**. endpoint 감지 후 ~4~5초 전사 대기가 생김.

- 사용자 체감: 발화 종료 → 0.8초 침묵 → 4~5초 침묵 → LLM 응답/TTS 시작
- 전체 응답 시간: 대략 5~8초 (Ollama reason 추가 시 137 티켓의 3.98s + 전사 5s)

### 7.1 완화 전략 (본 티켓 범위 밖, 후속 작업 제안)

1. **선응답 TTS 패턴** (`docs/13_Cold_Start_TTS_선응답.md` 적용): 발화 종료 직후 "알겠어요, 확인할게요" 류 즉응 TTS → 4~5초 전사 + LLM 시간을 흡수.
2. **Whisper GPU**: Jetson CUDA 설치 + ctranslate2 CUDA wheel(현재 aarch64 미지원, 직접 빌드 필요). 예상 전사 시간 ~0.3~0.5초. Ollama와 GPU 경쟁 이슈 있음.
3. **`beam_size=1`(greedy) 전환**: 전사 속도 2배 가량 빠르지만 정확도 1~3%p 하락 예상. 현재 80%는 턱걸이라 리스크 있음 → 데이터 더 쌓인 후 결정.
4. **모델 크기 하향 (`tiny`/`base`)**: CPU 속도 ↑이지만 한국어 정확도 급감 예상. 미추천.

## 8. 후속 연결 작업

### 8.1 즉시 연결

- **선응답 TTS와 Whisper 지연 통합**: 발화 종료 시점에 "확인할게요" TTS 큐잉 → 전사 완료 시점에 LLM 결과로 전환.
- **VoicePipeline 프로덕션 배선**: 현재 `voice_pipeline.run()`은 루프 진입용. 실제 2호기 `pipeline/coordinator.py`에서 백그라운드 스레드로 돌리고 `on_text` 콜백을 LLM/인텐트 레이어로 연결.

### 8.2 추가 튜닝 여지 (필요 시)

- **다운스트림 퍼지 매칭**: Run 4의 오답 3개 중 "집중 모두를 바꿔줘 → 집중 모드로 바꿔줘" 같은 비슷한 발음 오인식은 Levenshtein 기반 명령 어휘 매칭으로 추가 구제 가능. 145 보고서가 `yes/confirm` variants에 대해 같은 방향 권고. 단, Zipformer 때처럼 절박하진 않음.
- **데이터 더 쌓기**: 현재 n=15는 소규모. 화자 다양성·환경 소음 포함 n=100+ 확장 시 정답률 재평가 필요.

## 9. 변경 파일

| 파일 | 상태 | 주요 내용 |
|---|---|---|
| `voice/stt.py` | 신규 | StreamingSTT (sherpa-onnx 래퍼, 세션/AGC/endpoint/hotwords 옵션) |
| `voice/stt_whisper.py` | 신규 | **WhisperSTT (faster-whisper 래퍼, VAD 기반 endpoint) — 채택** |
| `voice/voice_pipeline.py` | 신규 | 마이크 fan-out 오케스트레이터 (백엔드 무관 덕 타이핑) |
| `voice/test_stt_accuracy.py` | 신규 | 15발화 정확도 측정 (--backend=whisper\|sherpa) |
| `voice/hotwords_ko.txt` | 신규 | sherpa hotwords 시도 산출물 (bpe.vocab 부재로 효과 없음, 참고 보존) |
| `voice/hotwords_ko.cjkchar.txt` | 신규 | 위 파일 cjkchar 분할 (Run 2에서 사용, 효과 없음, 참고 보존) |
| `pyproject.toml` | 수정 | `sherpa-onnx>=1.12.0`, `faster-whisper>=1.2.1` 선언 추가 |
