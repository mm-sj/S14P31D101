# tts/ — 오디오 파이프라인

DeskMate 임베디드 레이어의 음성 입출력 모듈 모음.

---

## 📁 폴더 구조

```
tts/
├── engine/         TTS 출력 (edge-tts 기반 음성 합성, 캐시, 사전응답)
├── wake_word/      Wake Word 감지 (openWakeWord 기반)
└── models/         ONNX 모델 자산
    └── openwakeword/
        ├── jarvis_ko.onnx          (커스텀 학습 "자비스" 감지 모델, 205 KB)
        ├── melspectrogram.onnx     (전처리: 오디오 → mel spectrogram)
        └── embedding_model.onnx    (Google speech_embedding, 96차원)
```

---

## 🔔 Wake Word 감지

### 개요

사용자가 **"자비스"** 라고 발화하면 감지하여 후속 처리(STT → LLM → TTS)를 트리거하는 Layer 1 모듈.

### 왜 openWakeWord인가 (sherpa-onnx 대비)

| 항목 | sherpa-onnx KeywordSpotter | openWakeWord (본 모델) |
|------|-----------------------------|------------------------|
| 방식 | KsponSpeech 기반 Zipformer STT + 키워드 매칭 | 커스텀 wake word 전용 DNN |
| **"자비스" 외래어 인식** | 0/N (실패) | 3/3 (score 0.8~0.95) |
| 모델 크기 | 수십 MB | 205 KB |
| 추론 레이턴시 | 수백 ms | < 10 ms |
| False positive 제어 | 키워드 임계값 조정 | threshold + cooldown |

실측 결과 sherpa-onnx가 "자비스"를 **한 번도 감지하지 못한 환경**에서 openWakeWord가 안정적으로 감지. KsponSpeech 학습 특성상 외래어 어휘 빈도가 낮아 Zipformer가 "자비스"를 다른 한국어 단어로 디코딩하기 때문.

### 사용법 (프로덕션 코드에서)

```python
from tts.wake_word.detector import WakeWordDetector

def on_wake(score: float):
    print(f"🔥 JARVIS 감지 (score={score:.3f})")
    # 여기서 sherpa-onnx STT 시작, LLM 호출 등

# Jabra 자동 감지 + threshold 0.3
detector = WakeWordDetector(threshold=0.3)
detector.stream(callback=on_wake)  # 블로킹 실행 (Ctrl+C로 종료)
```

### WakeWordDetector 주요 파라미터

| 파라미터 | 기본값 | 설명 |
|---------|--------|------|
| `wakeword_model` | `jarvis_ko.onnx` | 커스텀 wake word 모델 경로 |
| `threshold` | `0.3` | 감지 임계값 (0.0~1.0). 낮을수록 민감 |
| `cooldown` | `1.5` | 연속 트리거 억제 시간 (초) |

### Threshold 권장값

| 용도 | threshold | 특성 |
|------|-----------|------|
| 엄격 (시연용) | 0.5 | Precision 100%, Recall 67% |
| **균형 (실사용 권장)** | **0.3** | Precision 95%+, Recall 90%+ |
| 민감 (테스트용) | 0.1 | Recall 92%, 가끔 false positive |

실시간 스트리밍에서는 같은 발화가 여러 프레임에서 연속 감지되므로, 고정 파일 평가 대비 체감 Recall이 더 높음. **실사용은 0.3 권장**.

### CLI 테스트 스크립트

재사용 모듈 없이 실시간 감지 동작만 확인할 때:

```bash
# openwakeword (본 프로젝트 모델)
python scripts/test_openwakeword_mic.py

# sherpa-onnx KeywordSpotter (비교 기준)
python scripts/test_kws_mic.py
```

---

## 🎤 배포 환경

### 학습 환경
- OS: Windows 11
- GPU: RTX 4050 Laptop (6 GB VRAM)
- Python 3.11 + uv
- 학습 저장소: 별도 (`openwakeword_train`)

### 배포 환경
- Jetson Orin Nano (aarch64)
- Python 3.10.12 + uv 0.11.7
- 마이크: **Jabra SPEAK 410 USB** (16 kHz 네이티브 지원)
- 추론 프레임워크: onnxruntime 1.19.2 (CPU)

### 추론 성능 (Jetson Orin Nano)
- 80 ms 오디오 청크 → 모델 추론 < 10 ms
- VRAM 불필요 (CPU 실행)
- 동시 실행해도 다른 파이프라인(비전 등)에 부하 없음

---

## 📦 의존성

`pyproject.toml` 에 추가됨:

```toml
"openwakeword>=0.6.0",
"onnxruntime>=1.18,<1.20",  # Python 3.10 호환 버전
```

**주의**: `onnxruntime` 최신 버전(1.24+)은 Python 3.11 이상만 지원. Jetson Python 3.10.12 환경에서는 1.18~1.19 pin 필수.

---

## 📊 학습 데이터 요약

`jarvis_ko.onnx` 모델 학습에 사용된 데이터 (외부 저장소 `openwakeword_train` 참조):

| 종류 | 개수 | 출처 |
|------|------|------|
| **Positive (자비스)** | **906** | |
| ├ gTTS 합성 | 105 | Google TTS, 단일 음성 × 15 문구 × 7 변형 |
| ├ 본인 녹음 | 51 | Jabra로 직접 녹음 (감정/거리/억양 다양화) |
| └ XTTS-v2 합성 | 750 | Coqui XTTS-v2 voice cloning, 본인 voice 레퍼런스 |
| **Negative** | 208 | gTTS 168 + 본인 녹음 40 |
| Augmentation | | |
| ├ MUSAN | 2,016 WAV | 배경 음악/소음/음성 |
| ├ RIRS_NOISES | 61,260 WAV | 실내 임펄스 응답 (리버브) |
| └ ACAV100M | 2,000 hr | Pre-computed negative embeddings 17.3 GB |

### 학습 파이프라인
- openwakeword 공식 `automatic_model_training` 사용
- 입력 shape: `(16 frame, 96 dim)` = 2초 오디오의 speech_embedding 출력
- 학습 스텝: 50,000 (+ 5,000 × auto_train best model 탐색)
- 소요: RTX 4050에서 ~10분
- 최종 모델 크기: 205 KB (ONNX)

---

## 🗺️ 향후 작업

- [ ] **main.py 파이프라인 통합**: 현재 `main.py`가 stub. wake word → STT (sherpa-onnx) → LLM → TTS 체인을 `main.py` 또는 `pipeline/` 에서 조립. 별도 MR로 진행 예정
- [ ] **실사용 iteration**: 다양한 거리(30 cm / 1 m / 2 m), 소음 환경, 시간대별 감지율 로그 수집 → 약점 문구 재학습
- [ ] **"멈춰" E-Stop 별도 모델**: 안전 critical 용도로 독립 학습 (threshold 더 낮게, false negative 방지 우선)
- [ ] **DeskMate 팀원과 Layer 통합 협의**: wake → Layer 2 (STT) 핸드오프 시점, 음성 버퍼링 정책

---

## 🐛 알려진 이슈

### 1. XTTS-v2 합성 시 파일명 충돌 (해결됨)
`자비스.`, `자비스?`, `자비스!` 등 구두점만 다른 문구가 sanitize 후 동일 파일명으로 덮어쓰여 140개 손실. XTTS의 stochastic 특성으로 반복 합성 다양성은 확보되어 학습 품질 영향 제한적.

### 2. Noise gate + AGC 전처리 부적합
`scripts/test_openwakeword_mic.py --preprocess` 옵션은 sherpa-onnx와 동일 전처리 적용 시 **openwakeword가 오히려 감지 실패**. openWakeWord는 raw audio에 robust하도록 증강 학습되어 전처리가 double processing으로 작용. **기본값은 raw**.

### 3. Windows 경로에 한글 포함 시 cp949 디코딩 에러
YAML 로드 시 `PYTHONUTF8=1` 환경변수 필요. Jetson(Linux)에서는 영향 없음.

### 4. onnxruntime 버전 이슈
Python 3.10 + onnxruntime 1.20+ 조합에서 wheel 부재. `>=1.18,<1.20` pin 필수.

---

## 📖 참고 링크

- openWakeWord: https://github.com/dscripka/openWakeWord
- ACAV100M features: https://huggingface.co/datasets/davidscripka/openwakeword_features
- MUSAN: https://www.openslr.org/17/
- RIRS_NOISES: https://www.openslr.org/28/
- Coqui XTTS-v2 (idiap fork): https://github.com/idiap/coqui-ai-TTS
- Jira 티켓: **S14P31D101-144**

---

## 👤 기여자

- 학습 모델: 내 목소리 51개 녹음 + XTTS-v2 voice cloning 데이터로 학습
- 배포: Jetson Orin Nano + Jabra SPEAK 410 환경에서 실시간 감지 검증
