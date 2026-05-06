# 322 ctranslate2 host native CUDA build spike — No-Go (자산 보존)

티켓: S14P31D101-322
브랜치: `S14P31D101-322-spike-stt-cuda-003-em`
일시: 2026-05-05
선행: 321 dustynv 컨테이너 No-Go

## §0 요약

321 spike에서 dusty-nv `ctranslate2:r36.4.0-cu128-24.04` 컨테이너가 호스트 driver 540.5.0 (CUDA 12.6) 와 mismatch (`forward compatibility was attempted on non supported HW`)로 No-Go 결정. 본 spike는 그 fallback으로 호스트 native 빌드를 직접 시도.

C++ 빌드 + Python wheel + cuda_devices 인식까지 정상 달성했으나, 운영 합격선 7개 중 3개만 PASS (5/7 미달) → **No-Go**. 다만 빌드 wheel 자체는 작동 자산이므로 `embedded/wheels/`에 보존 + 시스템 `/usr/local/lib/libctranslate2.so*` 보존하여 미래 재시도 자원 유지.

| 합격선 | 결과 | 판정 |
|---|---|---|
| cmake build exit 0 | exit 0 | ✅ |
| wheel + .so 생성 | 15.2MB wheel + 12.66MB .so | ✅ |
| `cuda_devices` ≥ 1 | 1 | ✅ |
| P95 ≤ 1초 | 2.400s | ❌ |
| 314 CER 회귀 ±2% | +3.6%pt (CER 20.0%) | ❌ |
| GPU VRAM 0.5~1.5GB | 측정 불가 (Orin 통합 메모리) | ❌ |
| RAM 증분 ≤ 0.3GB | 1.76GB peak | ❌ |

## §1 진단 (Phase 1)

WebSearch + WebFetch 정찰 4건으로 Phase 1 사전 평가:

1. **빌드 가능성 ✅** — NVIDIA 모더레이터 AastaLLL이 동일 환경(JetPack 6.2 + cu126 + ctranslate2 4.6.0 사용자)에서 dusty-nv `jetson-containers/packages/ml/ctranslate2/build.sh` 빌드 권장 ([NVIDIA 포럼 335263](https://forums.developer.nvidia.com/t/ctranslate-2-issue/335263))
2. **빌드 대상 v4.7.1** — 운영 PyPI 일치 + CUDA 12.8 명시 지원 (mismatch risk 0)
3. **nvcc 패키지 = `cuda-nvcc-12-6`** — JetPack 공식 r36.5/main 인덱스, `nvidia-cuda-toolkit` (Ubuntu repo) 비권장
4. **`WITH_FLASH_ATTN=OFF` 기본값** — Issue #1771 (sm_80 fp16 빌드 실패) 자동 회피

빌드 시간 보수 추정 2~5h, 실측 결과 30~50배 단축됨.

## §2 빌드 (Phase 2)

### 시간 정량

| 단계 | 시간 |
|---|---|
| nvcc + cmake + dev libs 설치 (3회 추가 포함) | ~5분 |
| git clone v4.7.1 + submodules | 31초 |
| cmake (3차 시도 후 성공) | 10초 |
| **make -j4** (00:53:35 → 00:59:16) | **5분 41초** |
| install + ldconfig | 2초 |
| **Python wheel 빌드** (`setup.py bdist_wheel`) | **1분 36초** |
| force reinstall + 검증 | 1분 |
| **누적** | **~13분** |

추정 2~5h 대비 30~50배 단축. 원인:
- `WITH_FLASH_ATTN=OFF` 기본 → 가장 무거운 fp16 sm_80/sm_87 fwd/bwd 커널 컴파일 회피
- `WITH_MKL=OFF` → MKL 의존성 회피
- `CMAKE_CUDA_ARCHITECTURES=87` 단일 → multi-arch fat binary 미생성
- `cuda-nvcc-12-6` 12.6.68-1 ↔ `cuda-cudart-12-6` 12.6.68-1 정확 일치
- -j4 + 6 cores Orin Nano + 19GB swap 마진 → swap thrash 0

### cmake 1차/2차 추가 의존성 발견

| 시도 | 결과 | 조치 |
|---|---|---|
| 1차 | `cuDNN include directory not found` | `libcudnn9-dev-cuda-12` 9.3.0.75-1 설치 |
| 2차 | `CUDA_cublas_LIBRARY ... NOTFOUND` | `cuda-libraries-dev-12-6` 메타 설치 (~3GB, cuBLAS/cuRAND/cuFFT/cuSPARSE/cuSOLVER/NVRTC dev 일괄) |
| 3차 | exit 0 | — |

→ JetPack 기본 설치는 런타임만, dev headers/symlinks는 별도 설치 필요. PyPI ARM64 wheel은 이를 self-contained로 우회.

### CMakeCache 핵심 옵션

```
CMAKE_BUILD_TYPE:STRING=Release
CMAKE_CUDA_ARCHITECTURES:UNINITIALIZED=87
CMAKE_INSTALL_PREFIX:PATH=/usr/local
OPENMP_RUNTIME:STRING=COMP
WITH_CUDA:BOOL=ON
WITH_CUDNN:BOOL=ON
WITH_FLASH_ATTN:BOOL=OFF       (Issue #1771 자동 회피)
WITH_MKL:BOOL=OFF
```

### make 빌드 결과

```
[ 97%] Linking CXX shared library libctranslate2.so
[ 97%] Built target ctranslate2
[100%] Linking CXX executable ct2-translator
[100%] Built target translator
```

산출물: `libctranslate2.so.4.7.1` (12.66MB) + `ct2-translator` CLI (489KB)

### Python wheel 빌드

```bash
cd /tmp/322_build/CTranslate2/python
.venv/bin/python setup.py --verbose bdist_wheel --dist-dir /tmp/322_build/wheel
```

산출물: `ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl` (15.21MB)

ldd 검증:
```
libctranslate2.so.4 => /usr/local/lib/libctranslate2.so.4    ★ 시스템 .so 직접 link
libcudnn.so.9       => /lib/aarch64-linux-gnu/libcudnn.so.9
libcublas.so.12     => /usr/local/cuda-12.6/lib64/libcublas.so.12
libcublasLt.so.12   => /usr/local/cuda-12.6/lib64/libcublasLt.so.12
```

`ctranslate2.libs/` 디렉터리 부재 — PyPI auditwheel hash-suffix 패턴 회피 정상.

## §3 검증 (Phase 3)

### 검증 2단계 — cuda_devices

```python
import ctranslate2
print(ctranslate2.__version__)              # 4.7.1
print(ctranslate2.get_cuda_device_count())  # 1
```

✅ 321 dustynv 컨테이너 No-Go 후 호스트 native 빌드로 GPU 정상 인식. **322 spike 핵심 목표 달성**.

### 검증 4단계 — faster-whisper 추론 (15 trial, small + float16 + cuda + beam=1 + VAD on)

| # | 파일 | REF | HYP | 시간 | 정확 |
|---|---|---|---|---:|---|
| 1 | 01_short_cup | 컵 치워줘 | 컵 치워줘 | 2.400s | ✓ |
| 2 | 02_short_pen | 펜 치워줘 | 팬 지워줘 | 0.616s | ✗ |
| 3 | 03_short_phone | 핸드폰 올려줘 | 핸드폰 어휘 않도록 | 1.847s | ✗ |
| 4 | 04_short_keyboard | 키보드 덮어줘 | 기보드 덮어줘 | 0.605s | ✗ |
| 5 | 05_short_towel | 수건 접어줘 | 수건 잡아줘 | 0.589s | ✗ |
| 6 | 06_long_trash | 책상 위 쓰레기 좀 버려줘 | 책상위에 쓰레기 좀 버려줘 | 0.692s | ✗ |
| 7 | 07_long_bell | 졸리니까 종 좀 쳐줘 | 돌리니까 종목도 못 쳐줘 | 0.682s | ✗ |
| 8 | 08_long_focus | 집중 모드로 바꿔줘 | 집중 모드로 바꿔줘 | 0.650s | ✓ |
| 9 | 09_long_movie | 영화 모드로 전환해줘 | 영화 모드로 전화해줘 | 0.671s | ✗ |
| 10 | 10_long_cleanup | 외출할 거니까 정리 부탁해 | 외출할 거니까 정리 부탁해 | 0.713s | ✓ |
| 11 | 11_edge_quiet | 컵 치워줘 | 고고맙습니다 | 1.739s | ✗ |
| 12 | 12_edge_fast | 핸드폰 올려줘 | 핸드폰 올려줘 | 0.604s | ✓ |
| 13 | 13_edge_loanword | 노트북 옮겨줘 | 노트북 옮겨줘 | 0.595s | ✓ |
| 14 | 14_edge_dialect | 수건 접어줘 | 수건 접어줘 | 0.612s | ✓ |
| 15 | 15_edge_noise | 집중 모드로 바꿔줘 | 집중모드로 바꿔줘 | 0.651s | ✗ |

### 통계

| 지표 | 값 |
|---|---|
| Mean | 0.911s |
| P50 | 0.651s |
| P95 | **2.400s** |
| Max | 2.400s |
| Min | 0.589s |
| CER (jiwer) | **20.00%** |
| 정확 일치 | 6/15 |
| Process RSS peak | **1764.9 MB** |
| Model load | 1.45s |

대비 기준 (314 small CPU + int8 + beam=1 + VAD on):
- CER 14.4~18.4% 범위 → 322는 **+3.6%pt 회귀** (float16 양자화 vs int8 trained-quant 차이)
- Mean 추정 ~3s → 322는 **-2초 (워밍업 후 평균)**
- RSS ~600MB → 322는 **+1.16GB** (small + float16 + cuDNN/cuBLAS 라이브러리 합산)

### Orin Nano 통합 메모리 측정 한계

```
nvidia-smi --query-gpu=memory.used,memory.total
→ [N/A], [N/A]
```

Orin Nano는 통합 LPDDR5 (8GB) 사용 → CPU/GPU 메모리 분리 측정 불가. 합격선 6/7 (GPU VRAM 0.5~1.5GB) 본 spike 적용 불가, tegrastats RAM 측정으로 대체 필요.

## §4 결정 (Phase 4)

**합격선 3/7 PASS → No-Go 결정**.

### 핵심 결정 근거

1. **8GB Jetson 메모리 한계** — RSS 1.76GB는 LLM(qwen3:1.7b ~2GB) + ACT(미정) + STT 합산 시 OOM 위험. 314 CPU small int8 ~600MB가 운영 안전 마진.
2. **CER +3.6%pt 회귀가 시연 핵심 명령 영향** — 시연 시나리오 "컵 치워줘", "수건 접어줘", "키보드 덮어줘" 모두 322 GPU에서 오류 (`팬`, `잡아줘`, `기보드`). 314 CPU와 비교 시 정확도 일관성 손해.
3. **시연 fallback (314 CPU) 충분** — 314 small CPU 80% 정확도 + 운영 안정성 검증 완료. 322 GPU 평균 시간 -2초 효과는 KEEP_ALIVE/cold cache 패턴으로도 일부 회수 가능.
4. **ACT 트랙 우선** — 시연 5주 자원 중 STT 추가 spike보다 ACT 학습/통합 우선. 322는 자산 보존(wheel + 시스템 .so + 빌드 절차)으로 미래 재시도 옵션 유지.

### 시연 영향 평가

- A No-Go 시: 314 CPU 합격선 그대로 → 시연 영향 0
- 가상 Go 시: 시연 첫 발화 cold 2.4s가 P95 fail. 워밍업 운영 시 평균 0.911s로 단축되지만 정확도 회귀로 명령 오류 위험. 종합적으로 시연 효과 미정.

## §5 자산 보존

### 보존 항목

- ✅ `embedded/wheels/ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl` (15.21MB) — 호스트 빌드 wheel
- ✅ 시스템 `/usr/local/lib/libctranslate2.so*` (12.66MB + 심볼릭) — 빌드된 .so 보존
- ✅ 시스템 `/usr/local/include/ctranslate2/` 헤더 50+개
- ✅ 시스템 `/usr/local/bin/ct2-translator` CLI

### 미래 재시도 절차 (요약)

```bash
# 1. 시스템 .so 그대로 (이미 보존)
ls /usr/local/lib/libctranslate2.so.4   # 존재

# 2. wheel 강제 설치
cd /home/gunho/S14P31D101/embedded
VIRTUAL_ENV=$(pwd)/.venv uv pip install --force-reinstall --no-deps \
  wheels/ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl

# 3. 검증
.venv/bin/python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"
# 기대: 1
```

→ 미래 시점 메모리/정확도/cold 대응 패턴 마련 후 1줄 명령으로 재진입 가능.

### 운영 환경 복구

```
ctranslate2 4.7.1 (PyPI ARM64 CPU wheel 복구 완료)
cuda_devices: 0 (CPU 운영 정상)
faster-whisper 의존성 그대로
```

## §6 정찰 발견 7건 (미래 트랙 입력)

1. **Jetson Orin Nano ctranslate2 빌드 5m 41s** — Phase 1 보수 추정 2~5h 대비 30~50배 단축. 동급 ARM SBC 빌드 시간 최단 기록 가능성.
2. **`WITH_FLASH_ATTN=OFF` 기본 + `WITH_MKL=OFF`가 빌드 시간 핵심** — Flash Attention 2 fp16 커널 컴파일 회피가 결정타.
3. **CMake가 sm_87 자동 감지 정확** — `CMAKE_CUDA_ARCHITECTURES=Auto`/명시 모두 동일. dusty-nv 스크립트가 명시 안 한 이유.
4. **PyPI ARM64 wheel = auditwheel hash-suffix 패턴** (`libctranslate2-ac01f8af.so.4.7.1`) → 시스템 .so install 무효, wheel 재빌드 필수. 호스트 빌드 wheel은 auditwheel 미적용으로 시스템 .so 직접 link.
5. **추가 dev 패키지 2개 필요**: `libcudnn9-dev-cuda-12`, `cuda-libraries-dev-12-6` (메타). PyPI wheel은 이를 self-contained로 우회.
6. **Orin Nano 통합 메모리 → nvidia-smi memory 측정 불가**. 미래 GPU 메모리 측정은 tegrastats RAM 측정으로 대체 필요.
7. **float16 cuDNN GPU 추론은 small CPU int8 대비 -2초 (성능) +3.6%pt CER (정확도 회귀)**. fp32 또는 int8_float16 추가 측정 시 회복 가능성 미정.

## §7 미래 트랙 권고 (백로그)

- **NVIDIA driver R570+ 업그레이드 검토** — cu128/cu129 컨테이너 (321 dustynv 자산) 운영 가능. 본 spike에서 호스트 native가 작동했지만, 컨테이너화는 ACT/LLM/STT 환경 격리 측면에서 가치.
- **fp32 또는 int8_float16 정확도 측정** — 322 float16 CER +3.6%pt 회귀 회복 시도. 1h spike로 결정 가능.
- **KEEP_ALIVE 패턴 cold P95 영향 제거** — 315 LLM 패턴 적용 가능성. faster-whisper 모델 keep_alive 옵션 조사.
- **ACT GPU 추론 시 동일 빌드 패턴 재사용** — Orin sm_87 + WITH_CUDA + WITH_CUDNN 패턴은 ACT inference 통합 시 입력 가능.

## §8 환경 변경 정리

### 시스템 (보존)

- `cuda-nvcc-12-6` 12.6.68-1
- `cmake` 3.22.1
- `libcudnn9-dev-cuda-12` 9.3.0.75-1
- `cuda-libraries-dev-12-6` 12.6.11-1 (메타)
- `/usr/local/lib/libctranslate2.so*`
- `/usr/local/include/ctranslate2/`
- `/usr/local/bin/ct2-translator`

### git tracked (commit 대상)

- `embedded/docs/322_ctranslate2_native_build_spike.md` (본 보고서)
- `embedded/wheels/ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl`

### venv (복구 완료)

- ctranslate2 4.7.1 PyPI wheel (CPU)
- 운영 코드 변경 0건

## §9 참고

- 321 보고서: `embedded/docs/321_ctranslate2_cuda_spike.md`
- 314 보고서: `embedded/docs/314_*` (small CPU 합격선 결정)
- 315 보고서: `embedded/docs/315_llm_keepalive_spike.md` (KEEP_ALIVE 패턴)
- dusty-nv 빌드 스크립트: `https://github.com/dusty-nv/jetson-containers/blob/master/packages/ml/ctranslate2/build.sh`
- CTranslate2 v4.7.1: `https://github.com/OpenNMT/CTranslate2/releases/tag/v4.7.1`
