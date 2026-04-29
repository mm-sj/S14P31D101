# 개발 환경 정리

> 최종 수정: 2026.04.29

---

## 1. 하드웨어 구성

| 장비 | 역할 | 담당자 |
|------|------|--------|
| **Jetson 1호기** (Orin Nano 8GB) | Perceive — 카메라/음성/자세 | 신재혁 |
| **Jetson 2호기** (Orin Nano 8GB) | Reason + Act — LLM/로봇팔 | 김현준·김건호·박소연 |
| **갤럭시북** (RTX 4060 8GB) | 외부 두뇌 / ACT 모델 학습 | 선택적 |
| **BE/FE 노트북** | FastAPI + React 로컬 개발 | 김강연·오창민 |

---

## 2. 네트워크

```
[1호기: 192.168.100.250]  ←── SSAFY-3F WiFi ──→  [2호기: 192.168.100.230]
                                                         ↑
                                               [BE: 192.168.100.xxx:8000]
                                                   (실행 PC 따라 가변)
```

| 항목 | 1호기 | 2호기 |
|------|-------|-------|
| IP (SSAFY-3F) | `192.168.100.250` | `192.168.100.230` |
| SSH User | `soypark` | `gunho` |
| SSH Password | `1234` | `1234` |
| SSH Port | 22 | 22 |
| WS 서버 | — | `:9000/ws` |
| Ollama | — | `:11434` |

> **주의**: `jetson_ssh_setup_guide.md`에 .226/.227이 적혀 있는데 이는 구버전. 현재 실제 IP는 위 표 기준.

### SSH config (`~/.ssh/config`)

```
Host jetson1
  HostName 192.168.100.250
  User soypark
  Port 22

Host jetson2
  HostName 192.168.100.230
  User gunho
  Port 22
```

### 접속 명령

```bash
ssh jetson1   # 1호기
ssh jetson2   # 2호기
```

---

## 3. 프로젝트 경로

| 장비 | 경로 |
|------|------|
| 1호기 | `/home/soypark/Desktop/prj/S14P31D101` |
| 2호기 | `/home/gunho/S14P31D101` |
| 로컬 (내 맥) | `/Users/sjh/Desktop/4th_project/S14P31D101` |

---

## 4. 패키지 관리 — `uv`

```bash
# 의존성 설치 (최초 1회 or pyproject.toml 변경 후)
cd embedded && uv sync

# 패키지 추가
uv add <package>

# 스크립트 실행
uv run python scripts/vision_to_server.py
uv run python -m voice.test_stt_accuracy
```

> Python 3.12 고정. `.venv`는 `embedded/` 하위에 생성됨.

### Jetson 전용 주의사항

아래 패키지는 `pyproject.toml`에서 aarch64 조건부 제외됨 — **별도 설치 필요**:

| 패키지 | 이유 | 대안 |
|--------|------|------|
| `mediapipe` | PyPI aarch64 wheel 없음 | 소스 빌드 or `.whl` 직접 설치 |
| `opencv-python` | Jetson 시스템 OpenCV 권장 | `apt install python3-opencv` |
| `open3d` | aarch64 미지원 | 사용 시 소스 빌드 |

---

## 5. 소프트웨어 스택

### 1호기 (embedded/)

| 영역 | 기술 | 버전/비고 |
|------|------|---------|
| 물체 인식 | YOLOv8n | `ultralytics==8.4.34` |
| 깊이 카메라 | Intel RealSense D456 | `pyrealsense2>=2.57` |
| 자세 감지 | YOLOv8n-Pose + MediaPipe + D405 | PostureEngine |
| KWS (Layer 1) | openWakeWord ONNX | `openwakeword>=0.6.0` |
| STT (Layer 2) | faster-whisper small int8 | `faster-whisper>=1.2.1` |
| TTS | edge-tts (프로덕션) / Kokoro (선응답) | `edge-tts>=6.1.0` |
| WS 클라이언트 | websockets | `>=16.0` |
| HTTP 클라이언트 | httpx | `>=0.28.1` |

### 2호기 (embedded/ 일부 + LeRobot)

| 영역 | 기술 | 비고 |
|------|------|------|
| LLM | Ollama + Qwen2.5-7B Q4_K_M | `OLLAMA_KEEP_ALIVE=0` 필수 |
| 모방학습 | LeRobot ACT (~80M params) | `lerobot[feetech]` |
| 로봇팔 | SO-ARM101 × 2 + BusLinker V3.0 | USB1/2 |
| WS 서버 | FastAPI + uvicorn | `:9000` |

### BE / FE

| 영역 | 기술 | 실행 방식 |
|------|------|---------|
| 백엔드 | FastAPI + SQLite | `docker-compose up` (`:8000`) |
| 프론트엔드 | React + Vite + Three.js | `docker-compose up` (`:5173`) |

```bash
# BE/FE 실행
cd S14P31D101 && docker-compose up
```

---

## 6. 1호기 USB 포트 배분

| USB | 장치 | 용도 |
|-----|------|------|
| USB1 | Intel RealSense D456 | RGB+Depth 탑뷰, YOLO 물체감지 |
| USB2 | Intel RealSense D405 | 자세 감지 (PostureEngine) |
| USB3 | Jabra SPEAK 410 | 마이크 + 스피커 통합 |
| USB4 | 예비 | |

> D456 마운트 높이: **530~550mm** (책상 탑뷰, 45° 하향 틸트)

---

## 7. 2호기 메모리 제약 (8GB)

```
Ollama 7B Q4   ~4.0GB  (추론 시에만 로드)
ACT 모델       ~0.5GB
손목캠 버퍼     ~0.4GB
OS             ~1.2GB
──────────────────────
여유            ~1.4GB
```

**Ollama와 ACT는 절대 동시 실행 금지** → GPU 시분할 상태머신 ([136_GPU_시분할_상태머신.md](136_GPU_시분할_상태머신.md))

```bash
# 필수 환경변수 (2호기)
export OLLAMA_KEEP_ALIVE=0
```

---

## 8. 주요 실행 명령

### 1호기

```bash
# 전체 파이프라인 (음성 + LCD + WS)
cd embedded && uv run python main.py

# 비전 파이프라인 (YOLO + 자세 → 2호기 전송)
cd embedded && uv run python scripts/vision_to_server.py \
  --be-url http://192.168.100.xxx:8000 \
  --cam-h 0.55 \
  --posture-interval 15

# STT 정확도 측정
cd embedded && uv run python -m voice.test_stt_accuracy

# KWS 라이브 테스트
cd embedded && uv run python -m voice.test_wake_live
```

### 2호기

```bash
# WS 서버 시작
cd embedded && uv run python -m network.server

# Ollama 서버 (별도 터미널)
ollama serve
```

---

## 9. Git 워크플로

```
master ← em (embedded 통합) ← feature 브랜치들
```

```bash
# 현재 브랜치 (embedded 작업)
git checkout em

# feature 브랜치 생성 (Jira 티켓 번호 기반)
git checkout -b S14P31D101-XXX-기능명

# em에 머지 후 master PR
```

> 커밋 prefix: `[S14P31D101-XXX] feat/fix/docs/chore: 내용`

---

## 10. 트러블슈팅

| 증상 | 원인 | 해결 |
|------|------|------|
| SSH `Connection refused` | Jetson 부팅 안 됨 | 전원 확인 후 재부팅 |
| SSH `Host not found` | WiFi 달라짐 | SSAFY-3F 재연결, IP 재확인 |
| `uv sync` 실패 | Python 버전 불일치 | `python3.12` 설치 확인 |
| Ollama OOM | ACT와 동시 실행 | `OLLAMA_KEEP_ALIVE=0` + 순차 실행 확인 |
| D456 카메라 안 잡힘 | USB 재연결 or udev | `lsusb` 확인, USB 재연결 |
| perception 로그 과다 | 5fps WS 로그 | 정상 동작 — INFO 필터됨 |
