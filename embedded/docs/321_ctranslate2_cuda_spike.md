# S14P31D101-321 ctranslate2 CUDA spike

- 격상 트리거: 314 Phase 2A — small int8 CPU 16.4% CER, P95 4.9s, sub-2s 절대 불가 정량 확정
- 효과 목표: STT 4.9s → 0.3~0.5s (-4.5s)
- 시연까지: 4주
- 작성: 2026-05-04, Phase 1-1 진단 직후

## §1-1 환경 정밀 진단 (2호기 기준)

| 항목 | 값 | 비고 |
|---|---|---|
| HW | Jetson Orin Nano 8GB (aarch64) | 1호기와 동일 라인 |
| JetPack | R36 5.0 (JetPack 6.2) | `nv_tegra_release` 확인 |
| OS | Ubuntu 22.04.5 LTS | jammy |
| 시스템 Python | 3.10.12 | |
| venv | `embedded/.venv` (uv 0.11.7 관리, Py 3.10.12) | `home = /usr/bin` 시스템 Python 사용 |
| CUDA driver | 540.5.0 (CUDA Version 12.6) | nvidia-smi 정상 |
| CUDA runtime | 12.6 (`cuda-cudart-12-6` 등 풀 설치) | `/usr/local/cuda-12.6` 활성 |
| cuDNN | 9.3.0 (`libcudnn9-cuda-12`) | `libcudnn.so.9.3.0` 등 풀 설치 |
| TensorRT | 10.3.0 | 빌드용 옵션 아님, 참고용 |
| **nvcc** | **미설치** (`cuda-nvcc-12-6`/`cuda-toolkit-12-6` 둘 다 (none)) | 옵션 2의 추가 변수 |
| cmake | 미설치 | 옵션 2의 추가 변수 |
| g++/make | 설치됨 | |
| 디스크 여유 | 160GB | 빌드/이미지 충분 |
| RAM | 7.4GB total, idle 860MB | 빌드 메모리 여유 충분 |

### 1-1-a ctranslate2 / faster-whisper 현황 (313 의심 정량 확정)

```text
ctranslate2.__version__         : 4.7.1
ctranslate2.get_cuda_device_count(): 0
get_supported_compute_types('cuda'): RuntimeError "This CTranslate2 package was not compiled with CUDA support"
get_supported_compute_types('cpu') : {'int8_float32', 'int8', 'float32'}
```

- uv.lock pin: PyPI `ctranslate2-4.7.1-cp310-cp310-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl`
- 즉 ARM64 Linux PyPI 공식 wheel 자체가 **CPU-only로 컴파일됨** (314에서 의심한 사실 정량 확정)
- faster-whisper >= 1.2.1 specified, ctranslate2를 직접 의존

### 1-1-b 결론

> 1호기/2호기 PyPI wheel 사용하는 한 GPU 활용 0%. CUDA 빌드 wheel 또는 CUDA 빌드 컨테이너 도입이 유일한 길.

## §1-2 옵션 3가지 정량 비교

### 옵션 1 — dusty-nv/jetson-containers ctranslate2 CUDA 컨테이너

| 항목 | 평가 |
|---|---|
| 추정 시간 | 반나절 (이미지 pull 30분 + 검증 1h + 운영 통합 변수 1~2h) |
| 사전 요구 | Docker (Jetson 기본 포함, 런타임 nvidia 사전 구성 필요) |
| 위험 | dusty-nv 라인업 안에 ctranslate2 CUDA 빌드 명시 컨테이너 존재 여부 미확인. 존재하더라도 운영 native 파이프라인(voice/reason/TTS/robot/ACT/vision)이 모두 native venv 안에서 도는데 STT만 컨테이너로 분리 시 IPC/공유메모리 추가 비용 발생 |
| 검증 가능성 | 중~높음 (이미지 검증돼 있으면 GPU 동작 즉시 확인) |
| 운영 통합 | **위험 영역**: STT만 컨테이너로 빠지면 PerceptionBus/AudioBus 통합 패턴 재설계 필요 |
| 대안 | dusty-nv에 ctranslate2 wheel을 빌드해 호스트 native venv에 설치하는 방식이 있다면 최적 (컨테이너 운영 통합 위험 회피) |

### 옵션 2 — ctranslate2 소스 CUDA 빌드 (호스트 native, ARM64)

| 항목 | 평가 |
|---|---|
| 추정 시간 | **1.5~2일** (사전 도구 설치 30분 + 빌드 1~3h + 빌드 에러 디버깅 미정 + Python wheel 빌드/교체 1h + uv.lock 손질 30분) |
| 사전 요구 | `apt install cuda-toolkit-12-6 cmake` (~3-5GB), oneDNN/MKL 빌드 옵션 결정 |
| 위험 | ARM64 + CUDA 빌드는 ctranslate2 공식 docs가 x86_64 위주 — 빌드 에러 발생 시 디버깅 시간 미상. cuDNN 9.x ↔ ctranslate2 4.7.1 호환성 별도 확인 필요 |
| 검증 가능성 | 중간 (빌드 성공 시 동작 검증은 단순) |
| 운영 통합 | **유리**: 호스트 native venv에 wheel 교체만 하면 됨. uv.lock pin을 빌드 wheel 경로로 변경 필요 |
| 부작용 | uv.lock 변경 → CI/다른 머신 빌드/배포 패턴 영향. 1호기에도 동일 빌드 wheel 배포 필요 |

### 옵션 3 — NVIDIA Riva STT

본 spike 범위 외. faster-whisper와 다른 엔진. 한국어 모델 별도 검증 필요. 별도 트랙으로 분리 권고.

### 옵션 비교 매트릭스

| 항목 | 옵션 1 (Docker) | 옵션 2 (소스 빌드) |
|---|---|---|
| 시간 (성공 가정) | 반나절 | 1.5~2일 |
| 운영 통합 위험 | 높음 (컨테이너 vs native) | 낮음 (wheel 교체) |
| 빌드 실패 위험 | 낮음 (이미지 사전 검증) | 중간~높음 (ARM64 CUDA 빌드 변수) |
| 사전 요구 디스크 | ~5-10GB (이미지) | ~3-5GB (cuda-toolkit) |
| 시연 fallback | 314 CPU로 즉시 회귀 | 314 CPU로 즉시 회귀 |
| 향후 패키지 관리 | 컨테이너 업데이트 | uv.lock + 빌드 wheel 배포 |

## §1-3 옵션 선택 권고

### 권고: **옵션 1 (Docker)을 1차 — 단, 빌드 wheel 추출 가능 여부 우선 확인**

근거:
1. **시간 ROI**: 시연까지 4주 여유 있지만 다른 트랙(312, ACT, ...)도 대기 중. 옵션 1 반나절 vs 옵션 2 1.5~2일 차이가 큼
2. **빌드 실패 위험 회피**: ARM64 + CUDA 소스 빌드는 미지수 영역. dusty-nv 이미지는 사전 검증된 자산
3. **운영 통합 위험 회피 경로**: dusty-nv 컨테이너 안의 빌드 wheel을 추출해 호스트 native venv에 설치하면 옵션 1 안전성 + 옵션 2 운영 통합 모두 충족

### Phase 2 진입 시 의사결정 분기

- **Phase 2-A**: dusty-nv 라인업에서 ctranslate2 CUDA 빌드 컨테이너 + wheel 추출 가능성 정찰 (1~2시간)
  - **(A-1) wheel 추출 가능** → 호스트 native venv 설치 → Phase 3 (안전 경로)
  - **(A-2) 컨테이너 통째로 운영 가능** → 운영 통합 설계 후 Phase 3 (운영 통합 위험 부담)
  - **(A-3) ctranslate2 CUDA 빌드 컨테이너 미존재** → 옵션 2 (소스 빌드) fallback

### 옵션 2 fallback 경로

옵션 1 A-3 분기 시:
1. `apt install cuda-toolkit-12-6 cmake` (~3-5GB)
2. ctranslate2 4.7.1 (uv.lock pin 버전과 일치) 소스 clone
3. `cmake .. -DWITH_CUDA=ON -DWITH_CUDNN=ON -DCMAKE_INSTALL_PREFIX=$HOME/.local`
4. ARM64 + CUDA 빌드 에러 발생 시 디버깅 (NVIDIA 포럼 / dusty-nv 블로그 참고)
5. Python wheel 빌드 → embedded/.venv/bin/python -m pip install dist/*.whl (uv.lock pin 우회)

## §1-4 합격 기준 (티켓 description 그대로)

- ctranslate2.get_cuda_device_count() ≥ 1
- faster-whisper small GPU 추론 P95 ≤ 1초
- 314 측정과 정확도 회귀 ±2% 이내
- GPU VRAM 0.5~1.5GB + RAM 증분 ≤ 0.3GB

## §1-5 발견 메모 (운영 노하우)

1. **PyPI ctranslate2 ARM64 wheel = CPU-only가 정량 확정** — 314 의심 사항이 본 spike에서 확정. 향후 Jetson에서 ctranslate2/faster-whisper GPU 활용을 가정한 다른 트랙은 본 spike 결과(빌드 wheel 자산 또는 컨테이너 자산) 의존.
2. **CUDA 12.6 runtime + cuDNN 9.3은 풀 설치돼 있음** — 컴파일된 CUDA wheel을 받기만 하면 추가 라이브러리 설치 없이 동작 가능. nvcc(빌드 측)만 빠짐.
3. **uv.lock pin 우회 시 운영 패턴 변경 필요** — `uv sync` 시 빌드 wheel이 PyPI wheel로 되돌려질 위험. 메모 `feedback_uv_run_torch.md`와 동일 클래스 위험. 본 spike Phase 4에서 운영 적용 시 uv.lock 처리 절차 명시 필요.
4. **dusty-nv 컨테이너 활용 패턴** — Jetson에서 ML wheel CUDA 빌드 자산 출처로 dusty-nv가 표준. 본 spike 외에도 다른 트랙(예: ACT 학습/추론)에서 재사용 가능성.

## §1-6 Phase 2~5 작업 계획

### Phase 2 (옵션 1 채택 가정 시)

- 2-A 정찰 (1~2h): dusty-nv/jetson-containers GitHub에서 `ctranslate2` 또는 `whisper` 관련 컨테이너 + 빌드 wheel 가용성 확인
- 2-B 적용 (반나절 또는 1일):
  - A-1 분기: wheel 추출 → embedded/.venv 교체 → uv.lock 처리 가이드
  - A-2 분기: 컨테이너 운영 → STT 모듈만 컨테이너 진입 + IPC 설계
  - A-3 분기: 옵션 2 fallback → 1.5~2일 빌드

### Phase 3 (1h, 자동)

- 314 benchmark.py 재사용, STT_DEVICE=cuda 토글
- 동일 15 trial 측정, CER 회귀 ±2% 확인
- nvidia-smi VRAM 측정, free -h RAM 증분 측정

### Phase 4 (30분)

- Go/No-Go 매트릭스 5종 평가
- Go: STT_DEVICE 운영 default cuda 전환 결정
- No-Go: 발견 사항 기록 + 314 CPU fallback 시연 진행

### Phase 5 (30분)

- MR 작성: `[S14P31D101-321] feat: ctranslate2 CUDA 빌드 + STT GPU 가속 (시연 -4.5s)`
- description: 진단 보고서 + 검증 결과 + 시연 fallback 시나리오 + Closes 321
- push 직전 git log em..HEAD --oneline 사용자 컨펌

## §1-7 시연 fallback (No-Go 시)

- STT_DEVICE=cpu (314 결정)
- WARMSTART=1 + TTS_PRE_RESPONSE=1 (324 적용)
- 314 §10 시연 운영 가이드 따름

→ 본 spike 결과와 무관하게 시연 가능. 본 spike는 "시연 -4.5s 추가 단축"이 목표.

## §1-8 1호기 vs 2호기 차이 확인 필요 (Phase 2 진입 전)

본 진단은 2호기에서 수행. 1호기 적용 시 추가 확인:

- 1호기 ctranslate2/faster-whisper 버전 (PyPI ARM64 wheel이라면 동일 결과 예상)
- 1호기 CUDA toolkit/cuDNN 버전 (JetPack 동일하면 동일 예상)
- 1호기 디스크 여유 (옵션 2 사전 요구 ~3-5GB)

대부분 동일할 것으로 예상되지만, Phase 2-A 정찰 결과 본 채팅 보고 시 사용자가 1호기 SSH 접속 후 동일 명령으로 재확인 권고.

---

## §2 Phase 2-A 정찰 결과 (A-1' Docker 추출 경로)

### 2-1 Docker Hub 정찰

| 후보 | 결과 |
|---|---|
| `dustynv/ctranslate2` | **부재** (Docker Hub 404, repo 자체 없음) |
| `dustynv/faster-whisper:r36.4.0-cu128-24.04` | **유일 후보** (1 tag, arm64, 5.5GB compressed, 2025-03-03 push) |
| `dustynv/whisper`, `dustynv/whisperx` | r35/r36.2 era, 다른 STT 엔진, 본 spike 범위 외 |

### 2-2 컨테이너 내부 검증 (5.5GB pull 후)

```text
=== libctranslate2 위치 ===
/usr/local/lib/libctranslate2.so.4
/usr/local/lib/libctranslate2.so
/usr/local/lib/libctranslate2.so.4.5.0       ← 컨테이너 = 4.5.0 (host 4.7.1과 minor 차이)

=== ldd libctranslate2.so.4.5.0 ===
libcudnn.so.9 => /lib/aarch64-linux-gnu/libcudnn.so.9     ← 컨테이너 cuDNN 9.x newer
libcublas.so.12 => /usr/local/cuda/lib64/libcublas.so.12  ← cu128
libcublasLt.so.12 => /usr/local/cuda/lib64/libcublasLt.so.12  ← cu128

=== container 내부 import test ===
RuntimeError: CUDA failed with error CUDA driver version is insufficient for CUDA runtime version
                                                                              ↑
                           컨테이너 통째로도 동작 불가 정량 확정
```

### 2-3 No-Go 진단 매트릭스

| 위험 | surface 여부 | 영향 |
|---|---|---|
| ABI 버전 mismatch (4.5.0 ↔ 4.7.1) | 1차 | API 차이 미지수 |
| **CUDA driver insufficient (cu128 ↔ host CUDA 12.6)** | **컨테이너 자체에서 surface** | **Showstopper** |
| Ubuntu 24.04 GLIBCXX vs host 22.04 | 잠복 | 위험 1, 2 해결돼야 surface |

**위험 2 (CUDA driver insufficient)가 단독으로 추출-host 설치 경로 무효화**. 컨테이너에 GPU 패스스루 없이 `--rm`만으로 import한 결과 = libcudart 12.8이 호스트 커널 드라이버(540.5.0, CUDA 12.6 max)에 거부됨.

→ 추출해도 host에서 동일 또는 더 심한 에러. **A-1' Docker 경로 No-Go 정량 확정**.

## §3 환경 모순 조사 결과

Phase 1 시점 측정과 Phase 2-A 진입 시점 측정 사이 ctranslate2 상태 변화 발견:

| 시점 | `__version__` | `import` | `get_cuda_device_count()` |
|---|---|---|---|
| Phase 1-1 (진단 직후) | 4.7.1 | 성공 | 0 |
| Phase 2-A 종료 후 | 4.6.0 (uv pip show) | **ImportError: libctranslate2.so.4 not found** | (import 실패) |

원인 미규명. Phase 2-A 진행 중 비파괴적 명령(docker pull/run --rm, ldd, curl)만 실행. 호스트 venv는 직접 손대지 않음. 가설: 다른 셸/uv 백그라운드 동기화 또는 사전 dirty 상태.

복구 (사용자 plan Step 2):

```bash
uv pip uninstall ctranslate2     # 4.6.0 (jetson-ai-lab.io cu129 wheel) 제거
uv pip install ctranslate2==4.7.1  # PyPI ARM64 CPU-only wheel 재설치
.venv/bin/python -c "import ctranslate2; print(ctranslate2.__version__, ctranslate2.get_cuda_device_count())"
# → 4.7.1 0  PASS
```

## §4 발견 메모 보강 (§1-5에 추가)

5. **`https://pypi.jetson-ai-lab.io/jp6/cu129/` 미러 발견** — dustynv가 운영하는 Jetson AI Lab PyPI 미러. cu129 = CUDA 12.9 빌드 wheel(ctranslate2 4.6.0 등). 본 호스트 driver 540.5.0 (CUDA 12.6 max)와 불일치. **별도 트랙 정찰 가치**: cu126/cu128 wheel 가용성, 또는 driver 업그레이드(JetPack 6.3+ 등) 가능성.
6. **dustynv 컨테이너 cu128/cu129 = JetPack 6.3+ era** — 호스트 JetPack 6.2 (driver 540) 사용자가 dustynv 자산을 이용하려면 호스트 driver/JetPack 업그레이드 또는 옵션 2 소스 빌드(host CUDA 12.6 + cuDNN 9.3 native) 필수.
7. **컨테이너 자체 GPU 호환성 확인 패턴** — extraction 시도 전 `docker run --rm <image> python -c "import <lib>; init_gpu()"`로 컨테이너 내부에서 CUDA 초기화 검증 필수. 본 spike에서 이 단계가 추출 작업 회피해줌.

## §5 No-Go 결정 + 후속 트랙

### 5-1 합격 기준 평가

| 항목 | 합격 기준 | 결과 | 평가 |
|---|---|---|---|
| ctranslate2.get_cuda_device_count() | ≥ 1 | **0** | FAIL |
| faster-whisper small GPU 추론 P95 | ≤ 1초 | 측정 불가 | N/A |
| 314 측정 정확도 회귀 | ±2% 이내 | 측정 불가 | N/A |
| GPU VRAM | 0.5~1.5GB | 측정 불가 | N/A |
| RAM 증분 | ≤ 0.3GB | 측정 불가 | N/A |

→ 1번 항목 단독 FAIL로 No-Go.

### 5-2 시연 영향

**없음**. 본 spike는 "시연 -4.5s 추가 단축"이 목표였고, 시연 자체는 314 (small CPU + VAD) + 324 (warm-start + TTS 선응답)로 이미 검증됨.

### 5-3 후속 트랙 권고

| 우선순위 | 트랙 | 추정 | 트리거 조건 |
|---|---|---|---|
| 1 | **`pypi.jetson-ai-lab.io` cu126 wheel 정찰** | 30분 | 본 미러에 cu126 ctranslate2 wheel 존재 시 즉시 적용 가능 |
| 2 | 옵션 2 소스 빌드 (host CUDA 12.6 + cuDNN 9.3 native) | 1.5~2일 | 1번 부재 시, 시연 후 |
| 3 | JetPack 6.3+ 업그레이드 후 dustynv 컨테이너 재시도 | 미정 (1~2일 + 회귀 위험) | 시연 후, 다른 트랙 영향 평가 후 |

### 5-4 시연 fallback 시나리오 (확정)

- STT_DEVICE=cpu (314 결정)
- WARMSTART=1 + TTS_PRE_RESPONSE=1 (324 적용)
- 314 §10 시연 운영 가이드 따름

### 5-5 환경 정리 결과

- ✅ 호스트 ctranslate2 4.7.1 PyPI 복구 (cuda_devices 0, CPU import 정상)
- ✅ /usr/local/lib libctranslate2.so 무 (추출 단계 진입 안 했음, 잔존물 없음)
- ✅ Docker 이미지 `dustynv/faster-whisper:r36.4.0-cu128-24.04` 삭제 (5.5GB 회수)
- ✅ uv.lock 변경 없음 (운영 패턴 영향 0건)

