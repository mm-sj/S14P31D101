# S14P31D101-144 · Sherpa-ONNX Layer 1 — 설치 + 기본 키워드 감지 (Jetson Orin Nano 2호기)

담당: 김현준 · 선행: S14P31D101-131

---

## 0. 작업 목적

상시 대기(Always-on) 키워드 감지 Layer를 구축한다.
마이크로 들어오는 음성을 스트리밍으로 처리하고, 커스텀 한국어 키워드가 감지되면 트리거한다.

### 기술 스택

| 구성 요소 | 선택 | 이유 |
|-----------|------|------|
| 엔진 | sherpa-onnx `KeywordSpotter` API | 스트리밍, CPU-only, 임베디드 최적화 |
| 모델 | `sherpa-onnx-streaming-zipformer-korean-2024-06-16` (int8) | 한국어 transducer, KWS API 호환 |
| 동작 방식 | 스트리밍 (100ms 청크 단위) | 실시간 반응 |

### 메모리 예산

| 항목 | RAM |
|------|-----|
| Idle baseline | ~900 MB |
| Zipformer int8 모델 | ~133 MB (encoder 127 + decoder 11.3 + joiner 2.6) |
| KWS 상시 대기 합계 | ~1,033 MB |
| Ollama 피크 (호출 시) | ~5,885 MB |
| **KWS + Ollama 동시** | **~6,018 MB (7.4GB 내 수용)** |

---

## 1. 사전 준비

### 1.1 브랜치 확인

```bash
git branch --show-current
# S14P31D101-144-sherpa-onnx-layer-1
```

### 1.2 디스크 여유 확인

```bash
df -h /home
# 모델 다운로드에 ~200MB 필요
```

### 1.3 마이크 장치 확인

```bash
arecord -l
# 연결된 마이크 카드/디바이스 번호 확인
```

---

## 2. Step 1 — sherpa-onnx 설치

### 2.1 pip 설치

```bash
cd /home/gunho/S14P31D101/embedded
uv pip install sherpa-onnx
```

### 2.2 설치 확인

```bash
python3 -c "import sherpa_onnx; print(sherpa_onnx.__version__)"
```

### 2.3 sounddevice 설치 (마이크 입력용)

```bash
uv pip install sounddevice
```

- [ ] sherpa-onnx 설치 성공
- [ ] sounddevice 설치 성공

---

## 3. Step 2 — 모델 다운로드

### 3.1 모델 디렉토리 생성 및 다운로드

```bash
cd /home/gunho/S14P31D101/embedded
mkdir -p models
cd models

# sparse clone (int8 파일만)
GIT_LFS_SKIP_SMUDGE=1 git clone https://huggingface.co/k2-fsa/sherpa-onnx-streaming-zipformer-korean-2024-06-16
cd sherpa-onnx-streaming-zipformer-korean-2024-06-16

git lfs pull --include="encoder-epoch-99-avg-1.int8.onnx,decoder-epoch-99-avg-1.onnx,joiner-epoch-99-avg-1.int8.onnx,tokens.txt,bpe.model,test_wavs/*"
```

### 3.2 다운로드 확인

```bash
ls -lh encoder-epoch-99-avg-1.int8.onnx  # ~127 MB
ls -lh decoder-epoch-99-avg-1.onnx        # ~11.3 MB
ls -lh joiner-epoch-99-avg-1.int8.onnx    # ~2.6 MB
ls -lh tokens.txt bpe.model
```

> models/ 디렉토리는 `.gitignore`에 추가하여 원격에 올리지 않는다.

- [ ] int8 encoder/decoder/joiner 다운로드 완료
- [ ] tokens.txt, bpe.model 존재 확인

---

## 4. Step 3 — 커스텀 키워드 파일 생성

### 4.1 BPE 토큰 변환

한국어 텍스트를 모델의 BPE 토큰으로 변환해야 한다.

```python
# scripts/generate_keywords.py
from sherpa_onnx import text2token

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"

keywords = ["자비스", "멈춰", "취소"]
boost_scores = [2.0, 1.5, 1.5]
thresholds = [0.25, 0.3, 0.3]

encoded = text2token(
    texts=keywords,
    tokens=f"{MODEL_DIR}/tokens.txt",
    tokens_type="bpe",
    bpe_model=f"{MODEL_DIR}/bpe.model",
)

with open("config/keywords.txt", "w", encoding="utf-8") as f:
    for text, toks, score, thresh in zip(keywords, encoded, boost_scores, thresholds):
        line = " ".join(toks) + f" :{score} #{thresh} @{text}"
        f.write(line + "\n")
        print(f"  {text} → {' '.join(toks)}")

print("\nconfig/keywords.txt 생성 완료")
```

### 4.2 keywords.txt 형식 설명

```
▁자 비 스 :2.0 #0.25 @자비스
▁멈 춰 :1.5 #0.3 @멈춰
▁취 소 :1.5 #0.3 @취소
```

| 필드 | 의미 |
|------|------|
| `▁자 비 스` | BPE 토큰 (공백 구분) |
| `:2.0` | boost score — 높을수록 빔서치에서 키워드 생존 확률 증가 |
| `#0.25` | threshold — 높을수록 위양성 감소, 위음성 증가 |
| `@자비스` | 감지 시 반환되는 표시 이름 |

- [ ] keywords.txt 생성 확인
- [ ] BPE 토큰 변환 결과 확인

---

## 5. Step 4 — 키워드 감지 테스트 (WAV 파일)

모델이 정상 로드되는지 먼저 테스트 WAV로 확인한다.

```python
# scripts/test_kws_wav.py
import sherpa_onnx
import wave
import numpy as np

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"

kws = sherpa_onnx.KeywordSpotter(
    tokens=f"{MODEL_DIR}/tokens.txt",
    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1.int8.onnx",
    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1.onnx",
    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1.int8.onnx",
    num_threads=2,
    keywords_file="config/keywords.txt",
    keywords_score=1.0,
    keywords_threshold=0.25,
    num_trailing_blanks=1,
    provider="cpu",
)

print("KeywordSpotter 로드 성공")
print(f"sample_rate: {kws.sample_rate}")

# 테스트 WAV 파일로 확인
wav_path = f"{MODEL_DIR}/test_wavs/0.wav"
with wave.open(wav_path, "rb") as wf:
    assert wf.getframerate() == 16000
    assert wf.getsampwidth() == 2
    data = wf.readframes(wf.getnframes())
    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0

stream = kws.create_stream()
stream.accept_waveform(16000, samples)

tail_padding = np.zeros(int(0.3 * 16000), dtype=np.float32)
stream.accept_waveform(16000, tail_padding)

while kws.is_ready(stream):
    kws.decode_stream(stream)
    result = kws.get_result(stream)
    if result:
        print(f"감지됨: {result}")

print("WAV 테스트 완료")
```

- [ ] KeywordSpotter 로드 성공
- [ ] WAV 파일 디코딩 동작 확인

---

## 6. Step 5 — 마이크 실시간 키워드 감지

```python
# scripts/test_kws_mic.py
import sherpa_onnx
import sounddevice as sd
import numpy as np
import sys
import time

MODEL_DIR = "models/sherpa-onnx-streaming-zipformer-korean-2024-06-16"

kws = sherpa_onnx.KeywordSpotter(
    tokens=f"{MODEL_DIR}/tokens.txt",
    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1.int8.onnx",
    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1.onnx",
    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1.int8.onnx",
    num_threads=2,
    keywords_file="config/keywords.txt",
    keywords_score=1.0,
    keywords_threshold=0.25,
    num_trailing_blanks=1,
    provider="cpu",
)

SAMPLE_RATE = 16000
CHUNK_MS = 100  # 100ms 청크
SAMPLES_PER_READ = int(CHUNK_MS / 1000 * SAMPLE_RATE)

print("=" * 50)
print("키워드 감지 시작 (Ctrl+C 종료)")
print(f"감지 키워드: keywords.txt 참조")
print("=" * 50)

stream = kws.create_stream()
detections = []

try:
    with sd.InputStream(channels=1, dtype="float32", samplerate=SAMPLE_RATE) as mic:
        while True:
            samples, _ = mic.read(SAMPLES_PER_READ)
            samples = samples.reshape(-1)
            stream.accept_waveform(SAMPLE_RATE, samples)

            while kws.is_ready(stream):
                kws.decode_stream(stream)
                result = kws.get_result(stream)
                if result:
                    ts = time.strftime("%H:%M:%S")
                    print(f"[{ts}] 감지: {result}")
                    detections.append((ts, result))
                    kws.reset_stream(stream)  # 필수: 감지 후 스트림 리셋

except KeyboardInterrupt:
    print(f"\n종료. 총 {len(detections)}회 감지")
    for ts, kw in detections:
        print(f"  [{ts}] {kw}")
```

- [ ] 마이크 입력 정상 동작
- [ ] 키워드 발화 시 감지 성공
- [ ] 위양성(미발화 시 오감지) 없음 확인

---

## 7. Step 6 — 정확도 측정

### 7.1 테스트 프로토콜

각 키워드를 **10회 발화**하여 감지율을 측정한다.

| 키워드 | 발화 횟수 | 감지 횟수 | 감지율 | 비고 |
|--------|----------|----------|--------|------|
| 자비스 | 10 | | | |
| 멈춰 | 10 | | | |
| 취소 | 10 | | | |

### 7.2 위양성 테스트

키워드를 **발화하지 않은 상태**에서 2분간 일상 대화/무음을 흘려보내며 오감지 횟수를 기록한다.

| 조건 | 시간 | 위양성 횟수 |
|------|------|------------|
| 무음 | 2분 | |
| 일상 대화 | 2분 | |

### 7.3 파라미터 튜닝 (정확도 90% 미달 시)

| 파라미터 | 조정 방향 | 효과 |
|----------|----------|------|
| `keywords_score` ↑ | 1.0 → 2.0 → 3.0 | 감지율 향상 (위양성도 증가 가능) |
| `keywords_threshold` ↑ | 0.25 → 0.4 → 0.6 | 위양성 감소 (감지율 하락 가능) |
| `num_trailing_blanks` ↑ | 1 → 4 → 8 | 비슷한 발음 구분 향상 |

- [ ] 각 키워드 감지 정확도 90% 이상
- [ ] 위양성/위음성 비율 기록 완료

---

## 8. 산출물 체크리스트

- [ ] sherpa-onnx 설치 및 실행 성공
- [ ] 기본 키워드 감지 동작
- [ ] 감지 정확도 90% 이상
- [ ] 측정 결과 본 문서에 기록

---

## 9. 메모리/리소스 측정 기록

테스트 완료 후 아래를 채운다.

| 항목 | 값 |
|------|-----|
| KWS 로드 후 RSS | MB |
| KWS 상시 대기 CPU% | % |
| 감지 지연 (체감) | ms |
| Ollama 동시 구동 시 피크 RAM | MB |

---

## 10. 최종 검증 결과 및 전환 결정 (2026-04-17)

### 검증한 접근

`scripts/test_kws_hybrid.py`에 하이브리드 구조로 통합:
- **KWS 경로** (멈춰/취소): sherpa-onnx `KeywordSpotter` 직접 토큰 매칭
- **ASR + Levenshtein 퍼지** (자비스/멈춰/취소): `OnlineRecognizer`로 텍스트 추출 후 편집거리 매칭

### 실측 결과 (복수 세션 평균)

| 키워드 | 감지율 | 변동성 |
|--------|-------|--------|
| 자비스 | 0~100% | **극심** (세션마다 3/3, 0/3 오감) |
| 멈춰 | 33~100% | 큼 |
| 취소 | 0~67% | 큼 |
| 위양성 | 0건 | 안정 |

ASR이 키워드마다 **매 테스트 다른 단어로 오인식**:
- 자비스: "자존스/자비우스/자비세/자매/자로수/..." → 패턴 일관성 없음
- 멈춰: "맘차/남창/남차/왕창/멍청/남자/범차/..." → 패턴 일관성 없음
- 취소: "지수/주사/주소/취해서/주휴수/..." → 패턴 일관성 없음

### 근본 원인

**`sherpa-onnx-streaming-zipformer-korean-2024-06-16`은 KsponSpeech(자연발화 대화) 학습 모델**로, 다음에 약함:
- **외래어 음차표기** ("자비스" = Jarvis)
- **고립 단어** (문맥 없는 2~3음절 명령어)
- 짧은 발화의 일관된 토큰 시퀀스 생성

→ 이 모델로는 90% 감지율 목표 달성 불가. 파라미터 튜닝(boost, threshold, max_active_paths 등) 및 퍼지 매칭 확장은 천장 도달.

### 검증된 부수 결과

- `KeywordSpotter` 비동기 콜백 구조: **OVERFLOW 해결**, q=0 유지
- AGC(자동 게인) + 노이즈 게이트: 마이크 입력 정규화 효과 확인
- BPE 토큰: `▁자`(word-initial ID 192) ≠ `자`(mid-word ID 140). 웨이크워드는 `▁` 프리픽스 필수
- 빔서치 경쟁: keywords.txt에 variants 과다 시 `max_active_paths` 제약으로 서로 밀어냄

### 전환 결정: openWakeWord

현재 하이브리드 코드는 **Layer 2 STT용으로 재활용** 예정 (트리거 후 전체 문장 인식). Layer 1(웨이크워드)은 openWakeWord로 대체.

**openWakeWord 채택 이유**:
- 웨이크워드 전용 설계, 고립 단어 + 외래어에 강함
- 극경량 (Pi3 CPU 1코어로 15~20개 모델 동시)
- TTS 합성 데이터로 커스텀 학습 가능
- False positive 거의 0

**학습 환경**: 갤럭시북(RTX 4050 Laptop 6GB), 배포는 Jetson 2호기.

### 산출물 (현재 브랜치)

- `scripts/test_kws_hybrid.py` — 하이브리드 감지 (KWS + ASR+퍼지)
- `scripts/test_kws_mic.py` — KWS 단독 테스트
- `scripts/test_asr_mic.py` — ASR 디버그 (모델 인식 결과 확인)
- `scripts/collect_kws_tokens.py` — edge-tts + ASR로 BPE 토큰 패턴 자동 수집
- `scripts/generate_openwakeword_data.py` — openWakeWord 학습 데이터 생성기 (참고용)
- `config/kws/keywords.txt` — KWS용 키워드 (멈춰/취소)
- `models/sherpa-onnx-streaming-zipformer-korean-2024-06-16/` — 모델 (gitignore됨)
