# Whisper STT GPU 전환 계획 (S14P31D101-321 P0)

> 작성: 2026-05-11 (신재혁)
> 브랜치: `S14P31D101-317-feat-llm-num-ctx-keep-alive-em`
> 목표: 1호기 STT를 `STT_DEVICE=cuda` 로 전환해 wake→speak 시작 지연 -5~7s

## 배경

현재 1호기 운영 코드는 `STT_DEVICE` 환경변수로 `cpu` / `cuda` 토글을 지원
(`embedded/voice/stt_whisper.py`). 그러나 venv 의 `ctranslate2 4.7.1` 패키지가
**CPU-only 빌드** 라 `cuda` 토글이 실제로 GPU 로 가지 못한다.

확인 명령:
```bash
cd ~/S14P31D101/embedded
uv run python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"
# 현재 결과: ValueError: not compiled with CUDA / devices: 0
```

PyPI / jetson-ai-lab 인덱스 모두 aarch64 + CUDA 빌드를 배포하지 않는다
(jetson-ai-lab 는 upstream manylinux wheel 미러링만).

→ **source 에서 직접 빌드 필요.**

## 사전 점검 결과 (2026-05-11 23:25)

| 항목 | 상태 |
|---|---|
| JetPack | 6.2 (L4T R36.5.0) |
| CUDA | 12.6.11 (runtime + nvcc 둘 다 OK) |
| cuDNN runtime | 9.3.0.75 (`libcudnn9-cuda-12`) |
| **cuDNN dev** | ✗ 미설치 (`libcudnn9-dev-cuda-12`) |
| TensorRT | 10.3.0.30 (ctranslate2 기본 빌드엔 불필요) |
| cmake | 3.22.1 (≥ 3.15 필요) ✓ |
| gcc | 11.4 (C++17) ✓ |
| Python | 3.10.12 ✓ |
| 디스크 | 797G free ✓ |
| **RAM** | 7.4G total, 1.3G available (빠듯) ⚠ |

JetPack/CUDA 정합성 충돌 없음. cuDNN 9 runtime/dev 가 모두 CUDA 12 용으로
일관, ctranslate2 cmake 옵션과 매칭됨.

## 실행 순서

### 1) cuDNN dev 헤더 설치
```bash
sudo apt update
sudo apt install -y libcudnn9-dev-cuda-12
```
검증:
```bash
ls /usr/include/cudnn*.h
```

### 2) 운영 j1 일시 정지 (RAM 확보)
```bash
# pgrep 으로 PID 확인 후 정중하게 종료
ps -ef | grep -E "run_master|main\.py" | grep -v grep
# 또는 실행 셸에서 Ctrl+C
```

### 3) ctranslate2 4.7.1 source 받기
현 venv 와 같은 버전을 빌드해야 다른 패키지 (faster-whisper) 와 ABI 충돌 없음.
```bash
mkdir -p ~/build && cd ~/build
git clone --recursive --branch v4.7.1 \
    https://github.com/OpenNMT/CTranslate2.git
cd CTranslate2
```

### 4) cmake configure
```bash
mkdir build && cd build
cmake .. \
  -DCMAKE_BUILD_TYPE=Release \
  -DWITH_CUDA=ON \
  -DWITH_CUDNN=ON \
  -DCUDA_DYNAMIC_LOADING=ON \
  -DCUDA_NVCC_FLAGS="-Xfatbin=-compress-all" \
  -DCMAKE_CUDA_ARCHITECTURES=87 \
  -DOPENMP_RUNTIME=COMP \
  -DWITH_MKL=OFF \
  -DWITH_DNNL=OFF \
  -DWITH_RUY=ON \
  -DBUILD_CLI=OFF
```

옵션 메모:
- `CMAKE_CUDA_ARCHITECTURES=87` — Orin SoC (Ampere, SM 8.7).
- `WITH_MKL=OFF, WITH_DNNL=OFF` — Intel 전용, aarch64 X.
- `WITH_RUY=ON` — ARM 용 int8 gemm (CPU fallback 시).
- `CUDA_DYNAMIC_LOADING=ON` — libcudart 동적 로드 → 다른 머신 호환성.

### 5) 빌드 (병렬도 -j2 권장)
```bash
make -j2
```
예상: Orin Nano 에서 30~60분. `-j6` 으로 올리면 OOM 위험 (RAM 7.4G).
swap 추가 옵션 (대형 빌드 안전 마진):
```bash
sudo fallocate -l 8G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
```

### 6) Python wheel 빌드 + 설치
```bash
cd ../python
pip wheel . -w /tmp/ct2-wheel/
# 빌드 산출물 path 명시. 기존 venv 의 ctranslate2 교체.
cd ~/S14P31D101/embedded
uv pip install /tmp/ct2-wheel/ctranslate2-4.7.1-*.whl --force-reinstall
```

주의: `uv` 가 lockfile 을 강제할 수 있음. 필요시 `uv pip install --no-deps`
또는 `pyproject.toml` 의 ctranslate2 핀을 일시적으로 풀고 lock 재생성.

### 7) GPU 동작 검증
```bash
cd ~/S14P31D101/embedded
uv run python -c "
import ctranslate2
print('version:', ctranslate2.__version__)
print('cuda devices:', ctranslate2.get_cuda_device_count())
print('compute types (cuda):', ctranslate2.get_supported_compute_types('cuda'))
"
# 기대: cuda devices: 1, compute types: {'int8_float16','float16','float32',...}
```

### 8) j1 재기동
```bash
cd ~/S14P31D101
STT_DEVICE=cuda LLM_HOST=127.0.0.1 LLM_MODEL=qwen3:1.7b-q4_K_M bash j1.sh
```
검증: `[INFO] main: WhisperSTT 로딩 (size=small, device=cuda+...)` 로그 확인.

### 9) 효과 측정
- wake → STT 결과 (`STT → '...'` 로그) 시간 측정.
- 기준값 (CPU+int8 small, 한국어): ~8~9s.
- 목표값 (CUDA+float16 small): ~2~3s.
- 회귀 확인: 한국어 인식 정확도 변화 (수동 spot check 5~10 발화).

## 롤백 계획

빌드 실패 또는 정확도 회귀 시:
```bash
cd ~/S14P31D101/embedded
uv sync   # lockfile 의 pypi CPU wheel 로 복귀
# 또는 직접: uv pip install --force-reinstall ctranslate2==4.7.1
```
`STT_DEVICE=cpu` (기본) 로 환경변수 미지정 → 기존 동작.

## 회귀 위험

1. **CUDA 12.6 / cuDNN 9 의 ctranslate2 4.7.1 호환성** — release notes 상 4.5+
   부터 CUDA 12 지원. 4.7.1 OK 예상.
2. **faster-whisper 1.2.1** 이 ctranslate2 4.7.x 와 호환되는지 — 같은
   wheel 인덱스에서 함께 배포되므로 호환 가정.
3. **Orin Nano FP16** 한국어 small whisper 의 정확도가 int8 CPU 대비 미미하게
   다를 수 있음. Phase 4 회귀 시 `STT_DEVICE=cpu` 토글로 일시 회피.

## 후속 작업 (별도 PR)

- `embedded/.venv` 가 아닌 도커 / uv lock 로 wheel 배포 → 다른 호스트(2호기,
  CI) 에도 동일 빌드 재사용. Wheel 파일을 사내 패키지 캐시(예: GitHub
  Releases)로 업로드.
- `compute_type` 기본값을 cuda 일 때 `int8_float16` 또는 `float16` 으로 자동
  선택하도록 `WhisperSTT.__init__` 보강.

## 관련 파일

- `embedded/voice/stt_whisper.py` (STT_DEVICE 토글 위치, line 99~140)
- `embedded/llm/reason.py` (streaming + tts_text 조기 추출 — 이미 커밋)
- `embedded/pipeline/coordinator.py` (early-TTS 가드 — 이미 커밋)

## 참고

- CTranslate2 build docs: <https://opennmt.net/CTranslate2/installation.html>
- Jetson cuDNN: <https://docs.nvidia.com/deeplearning/cudnn/install-guide/>
- Orin SM compute capability: 8.7
