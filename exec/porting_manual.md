# Jabis (잡이s) — 포팅 매뉴얼

> **Physical AI 기반 듀얼암 데스크 로봇** — GitLab 소스 클론 이후 빌드·배포 가이드

---

## 1. 시스템 환경

### 1-1. 장비 구성

| 장비 | 역할 | OS |
|------|------|-----|
| **PC (Galaxy Book / 개발 노트북)** | 백엔드(BE) + 프론트엔드(FE) 서버 실행 | Ubuntu 22.04 / Windows 11 |
| **Jetson 1호기 (Jetson Orin Nano)** | 1호기 임베디드 — 전면 카메라, 자세 감지, STT/TTS, 키워드 감지 | Ubuntu 22.04 (JetPack 6.2) |
| **Jetson 2호기 (Jetson Orin Nano)** | 2호기 임베디드 — 양팔 제어(SO-ARM101), Top 카메라(D456), LLM(Ollama), ACT 정책 | Ubuntu 22.04 (JetPack 6.2) |

### 1-2. 사용 JVM / WAS / 주요 런타임 및 버전

| 구분 | 제품 | 버전 | 비고 |
|------|------|------|------|
| **Python (BE)** | CPython | **3.12** | FastAPI 서버 |
| **Python (Embedded)** | CPython | **3.10** | Jetson 1호기·2호기 (aarch64 wheel 호환 기준) |
| **Node.js (FE)** | Node.js | **22 LTS** | React + Vite 빌드 |
| **패키지 관리 (BE/Embedded)** | uv | 최신 | `pip install uv` 또는 공식 인스톨러 |
| **패키지 관리 (FE)** | npm | 내장 (Node 22) | `--legacy-peer-deps` 옵션 사용 |
| **WAS (BE)** | uvicorn | ≥ 0.44.0 | FastAPI ASGI 서버 |
| **WAS (FE)** | Vite dev server | ≥ 8.0.4 | 개발/시연 서버 (포트 5173) |
| **컨테이너** | Docker + docker-compose | 최신 stable | BE·FE 동시 실행 |
| **DB** | SQLite | 3.x (시스템 기본) | `be/deskmate.db` 파일 |
| **LLM 서버** | Ollama | 최신 | 2호기 Jetson에서 실행 (포트 11434) |
| **IDE** | VS Code | 최신 stable | Remote-SSH 확장 권장 |
| **Git** | Git | ≥ 2.40 | |

### 1-3. 하드웨어 연결

| 장치 | 연결 방법 | 비고 |
|------|----------|------|
| Intel RealSense D456 (Top 카메라) | USB 3.0 → 2호기 Jetson | WS 8001로 1호기에 스트리밍 |
| Intel RealSense D405 (전면 카메라) | USB → 1호기 Jetson | 자세 감지용 |
| SO-ARM101 좌팔 | USB-Serial (`/dev/ttyACM0`) → 2호기 | Feetech 서보 |
| SO-ARM101 우팔 | USB-Serial (`/dev/ttyACM1`) → 2호기 | Feetech 서보 |
| 손목 카메라 L/R | USB → 2호기 Jetson | by-path 설정 필요 (`host.local.env`) |
| Jetson 1호기 ↔ 2호기 | LAN 직결 (192.168.10.x 대역) | |
| Jetson 2호기 ↔ PC | WiFi 또는 유선 | BE WebSocket 연결 |

---

## 2. 클론 및 빌드

### 2-1. 소스 클론

```bash
git clone https://lab.ssafy.com/s14-final/S14P31D101.git
cd S14P31D101
```

### 2-2. BE (백엔드) 빌드 및 실행

#### 방법 A — Docker (권장)

```bash
# 루트 디렉터리에서 실행
docker-compose up --build
# BE: http://localhost:8000
# FE: http://localhost:5173
```

#### 방법 B — 로컬 직접 실행

```bash
cd be

# 환경 변수 설정
cp .env.example .env
# .env 파일에서 BRAIN_PROVIDER, BRAIN_URL, BRAIN_MODEL, JETSON_WS_URL 설정

# 의존성 설치 (uv 필요)
pip install uv
uv sync --frozen

# 서버 실행
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 2-3. FE (프론트엔드) 빌드 및 실행

```bash
cd fe

# 의존성 설치
npm install --legacy-peer-deps

# 개발 서버 실행
npm run dev
# → http://localhost:5173

# 프로덕션 빌드 (선택)
npm run build
```

### 2-4. Embedded (임베디드) — Jetson 공통 설정

```bash
# Python 3.10 확인
python3 --version  # → Python 3.10.x

# 의존성 동기화
cd embedded
uv sync --locked

# ROS2 Humble 설치 (최초 1회)
./scripts/install_ros2_humble.sh

# 하드웨어 점검
./scripts/lerobot/00_check_hw.sh
```

### 2-5. 1호기 실행 (`j1.sh`)

```bash
# 루트 디렉터리에서
bash j1.sh
# → embedded/.venv/bin/python run_master.py --node j1 --backend-ip 192.168.10.2 ...
```

### 2-6. 2호기 실행 (`j2.sh`)

```bash
# 루트 디렉터리에서
bash j2.sh
# → uv run python run_master.py --node j2 ...
# 로그: /tmp/j2.log
```

---

## 3. 환경 변수 상세

### 3-1. BE 환경 변수 (`.env` — `be/` 디렉터리)

| 변수명 | 예시 값 | 설명 |
|--------|--------|------|
| `BRAIN_PROVIDER` | `local` | LLM 제공자 (`local` / `remote` / `cloud`) |
| `BRAIN_URL` | `http://localhost:11434/api/generate` | Ollama 또는 외부 LLM API 엔드포인트 |
| `BRAIN_MODEL` | `qwen2.5:7b-q4` | 사용할 LLM 모델명 |
| `JETSON_WS_URL` | `ws://192.168.100.230:9000/ws` | 2호기 WebSocket 주소 |
| `MOCK_MODE` | `false` | `true` 시 모의 데이터로 실행 |

### 3-2. Embedded 환경 변수 (`config/lerobot/teleop.env`)

| 변수명 | 예시 값 | 설명 |
|--------|--------|------|
| `LEADER_PORT` | `/dev/ttyACM0` | 리더 서보 포트 |
| `FOLLOWER_PORT` | `/dev/ttyACM1` | 팔로워 서보 포트 |
| `BACKEND_HOST` | `192.168.10.2` | 백엔드 서버 IP |
| `CAMERA_DAEMON_REMOTE_HOST` | `192.168.10.2` | 카메라 데몬 원격 호스트 |

### 3-3. Embedded 환경 변수 (`config/lerobot/host.local.env`)

| 변수명 | 예시 값 | 설명 |
|--------|--------|------|
| `WRIST_L_PATH` | `/dev/v4l/by-path/...` | 좌 손목 카메라 경로 (by-path 필수) |
| `WRIST_R_PATH` | `/dev/v4l/by-path/...` | 우 손목 카메라 경로 (by-path 필수) |

### 3-4. 실행 스크립트 내 환경 변수 (`j1.sh`, `j2.sh`)

| 변수명 | 기본값 | 설명 |
|--------|--------|------|
| `FRONT_CAM` | `on` | 전면 카메라 활성화 여부 |
| `TOUCH_PANEL` | `on` | 터치 패널 활성화 여부 |
| `SPEAKER_AND_MIC` | `on` | 스피커·마이크 활성화 여부 |
| `POSTURE_CONFIG` | `test` | 자세 설정 (`prod`=30분 / `test`=10초 세션) |
| `L_ARM` | `on` | 좌팔 활성화 여부 |
| `R_ARM` | `on` | 우팔 활성화 여부 |
| `L_ARM_CAM` | `on` | 좌 손목 카메라 활성화 여부 |
| `R_ARM_CAM` | `on` | 우 손목 카메라 활성화 여부 |
| `POLICY_DAEMON` | `on` | ACT 정책 데몬 활성화 여부 |
| `LD_LIBRARY_PATH` | `.venv/.../nvidia/cu12/lib:...` | CUDA libcudss 경로 (1호기, torch 2.10 dustynv) |
| `TASK_DEBUG_POSE_DIAG` | `1` | 자세 진단 디버그 활성화 (2호기) |
| `TASK_DEBUG_CSV` | `/tmp/task_motors.csv` | 자세 진단 CSV 출력 경로 (2호기) |
| `PYTHONUNBUFFERED` | `1` | Python 출력 버퍼링 비활성화 |

---

## 4. 배포 시 특이사항

### 4-1. Jetson aarch64 전용 주의사항

- **Python 버전**: Jetson(aarch64)은 `cp310` wheel만 제공되므로 반드시 **Python 3.10** 사용
- **torch (dustynv 미러)**: `download.pytorch.org/whl/cu126` SBSA wheel은 Orin(SM_87)에서 `cudaErrorNoKernelImageForDevice` 발생. 반드시 `pypi.jetson-ai-lab.io/jp6/cu126` 미러 사용
- **ctranslate2**: PyPI 공식 wheel은 aarch64+CUDA 미지원. `jetson-wheels/ctranslate2-4.7.1-cp310-cp310-linux_aarch64.whl` 로컬 wheel 사용
- **mediapipe**: `0.10.14`까지만 aarch64 wheel 존재. protobuf를 `<4`로 강제 고정 필요
- **libcudss**: `j1.sh`에서 `LD_LIBRARY_PATH`에 `.venv/.../nvidia/cu12/lib` 추가 필수
- **opencv-python**: Jetson에서는 `platform_machine == 'aarch64'` marker로 PyPI 설치 제외. CUDA 최적화 시스템 OpenCV 사용

### 4-2. 네트워크 설정

- Jetson 1호기: `192.168.10.1` (LAN 직결 대역)
- Jetson 2호기: `192.168.10.2` (LAN 직결 대역, BE WebSocket 호스트 역할)
- BE 서버: `192.168.10.2` (또는 PC 별도 IP)
- FE 서버: BE와 동일 호스트 또는 별도 포트

### 4-3. wrist 카메라 by-path 설정 (2호기)

`embedded/config/lerobot/host.local.env` 파일에 wrist 카메라 경로를 **by-path**로 설정해야 합니다.  
정수 인덱스 사용 시 D456(Top 카메라)의 `/dev/video*` 노드를 잘못 점유해 Top 카메라가 `EBUSY`로 오류 발생.

```bash
# /dev/v4l/by-path/ 에서 실제 경로 확인
ls /dev/v4l/by-path/
```

### 4-4. Docker 컨테이너 실행 시 주의

- BE 컨테이너는 `.venv` 디렉터리를 볼륨 마운트에서 제외 (`/app/.venv`)
- FE 컨테이너는 `node_modules`를 볼륨 마운트에서 제외 (`/app/node_modules`)
- `docker-compose.yml`의 네트워크 설정 없음 → 기본 bridge 네트워크 사용

### 4-5. Ollama (LLM) 별도 실행 필요

```bash
# 2호기 Jetson에서 Ollama 실행
ollama serve

# 모델 다운로드 (최초 1회, 약 4-7GB)
ollama pull qwen2.5:7b-q4
```

---

## 5. DB 접속 정보 및 주요 파일 목록

| 항목 | 값 |
|------|-----|
| **DB 종류** | SQLite |
| **DB 파일 위치** | `be/deskmate.db` |
| **DB URL** | `sqlite:///./deskmate.db` |
| **ORM** | SQLModel (Pydantic + SQLAlchemy 기반) |
| **테이블** | `objects`, `history`, `object_mode_positions`, `posture_history` |

### 주요 설정 파일 목록

| 파일 경로 | 용도 |
|----------|------|
| `be/.env` | BE 서버 환경 변수 (Git 미추적) |
| `be/.env.example` | BE 환경 변수 템플릿 |
| `embedded/config/lerobot/teleop.env` | 임베디드 서보/포트 설정 |
| `embedded/config/lerobot/teleop.env.example` | 임베디드 설정 템플릿 |
| `embedded/config/lerobot/host.local.env` | 카메라 by-path 등 호스트별 설정 (Git 미추적) |
| `embedded/calibration/lerobot/shared/` | 팀 공용 캘리브레이션 값 |
| `docker-compose.yml` | BE + FE 컨테이너 구성 |
| `j1.sh` | 1호기 Jetson 실행 스크립트 |
| `j2.sh` | 2호기 Jetson 실행 스크립트 |
| `m.sh` | PC 통합 시뮬레이션(Mock 모드) 실행 스크립트 |
| `run_master.py` | 전체 서비스 마스터 실행 파일 |
