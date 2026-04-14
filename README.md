# Jabis (잡이s)

Physical AI 기반 듀얼암 데스크 로봇

> 잡다(grab) + 복수형 s — 두 팔로 다양한 물건을 잡는 AI 비서 로봇

---

## 시스템 구성

```
┌─────────────────────────────────────────────────────┐
│                    웹 대시보드 (fe)                   │
│   모드 전환 / 물체 등록 / 설정 / E-Stop / 디지털 트윈    │
└────────────────────────┬────────────────────────────┘
                         │ REST + WebSocket
                         ▼
┌──────────────────────────────────────────────────────┐
│                   백엔드 (be) — FastAPI               │
│             Galaxy Book 또는 Jetson 2호기             │
└─────────┬──────────────────────────────┬─────────────┘
          │                              │
          ▼                              ▼
┌─────────────────────┐    ┌─────────────────────────┐
│   1호기 (Jetson)     │LAN │   2호기 (Jetson)        │
│   D456 뎁스카메라     │직결 │   LLM (올라마 7B)       │
│   YOLO 디텍팅        │    │   ACT 정책 실행          │
│   MediaPipe 자세     │    │   양팔 제어 (L/R)        │
│   Sherpa 키워드      │    │   충돌 방지 레이어        │
│   Whisper STT       │    │                         │
│   Kokoro TTS        │    │                         │
└─────────────────────┘    └─────────────────────────┘
```

---

## 디렉토리 구조

```
S14P31D101/
├── fe/                 # 웹 대시보드 (React + TypeScript + Vite)
├── be/                 # 백엔드 API 서버 (FastAPI, Python 3.12)
├── embedded/           # 임베디드 실행 레이어 (LeRobot, ROS2, Python 3.10)
├── ai/                 # AI 모델 관련 (LLM, ACT 정책)
├── docs/               # 프로젝트 문서
│   ├── api_contract.md # BE ↔ 2호기 API 계약 문서
│   └── scenario_flow.md# 시나리오 흐름도
├── Dockerfile          # BE 컨테이너 빌드
├── docker-compose.yml  # BE 서비스 실행
└── jira_tool.py        # Jira 이슈 관리 스크립트
```

| 모듈 | 역할 |
|------|------|
| `fe` | 웹 대시보드 — 디지털 트윈, 모드 전환, E-Stop, 태스크 시각화, 설정 |
| `be` | API 서버 — 웹 ↔ 로봇 중계, DB 관리, WebSocket 릴레이 |
| `embedded` | 로봇 제어 — LeRobot 서보 제어, 비전(YOLO/MediaPipe), STT/TTS, ROS2 |
| `ai` | AI 모델 — LLM 추론, ACT 정책 학습/실행 |
| `docs` | 문서 — API 계약, 시나리오 흐름도 |

---

## Quick Start

### BE (백엔드)

**Docker (권장)**

```bash
docker-compose up --build
```

BE 서버가 `http://localhost:8000`에서 실행됩니다.

**로컬 실행**

```bash
cd be
pip install uv
uv sync --frozen
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### FE (프론트엔드)

```bash
cd fe
npm install
npm run dev
```

### Embedded (임베디드)

> Jetson Orin Nano / Ubuntu 22.04 기준. 상세 설정은 `embedded/README.md` 참고.

#### 1. Intel RealSense SDK 설치 (D456 카메라)

```bash
# RealSense SDK 저장소 등록
sudo mkdir -p /etc/apt/keyrings
curl -sSf https://librealsense.intel.com/Debian/librealsense.pgp | sudo tee /etc/apt/keyrings/librealsense.pgp > /dev/null
echo "deb [signed-by=/etc/apt/keyrings/librealsense.pgp] https://librealsense.intel.com/Debian/apt-repo `lsb_release -cs` main" | \
  sudo tee /etc/apt/sources.list.d/librealsense.list

# SDK 설치
sudo apt update
sudo apt install -y librealsense2-dkms librealsense2-utils

# 설치 확인 (카메라 연결 후)
realsense-viewer
```

> Intel RealSense Viewer 프로그램 설치: [공식 다운로드](https://drive.google.com/file/d/17pB4PvUEa-AYORuEtTnsNfCMUJNL8Knc/view?usp=drive_link)

#### 2. Python 의존성 및 ROS2 설치

```bash
cd embedded
./scripts/bootstrap.sh              # Python 의존성 설치 (pyrealsense2 포함)
./scripts/install_ros2_humble.sh    # ROS2 Humble 설치
```

#### 3. 하드웨어 점검 및 실행

```bash
./scripts/lerobot/check_hw.sh      # 서보/카메라 점검
./scripts/lerobot/run_teleop.sh    # teleop 실행
```

---

## 환경 변수

프로젝트 루트의 `.env` 파일에 설정합니다.



임베디드 환경 변수는 `embedded/config/lerobot/teleop.env` 에서 관리합니다.

---

## 의존성 요약

| 모듈 | 언어 | 주요 의존성 |
|------|------|------------|
| `fe` | TypeScript | React, Vite |
| `be` | Python 3.12 | FastAPI, uvicorn |
| `embedded` | Python 3.10 | LeRobot, MediaPipe, OpenCV, YOLO, ROS2 Humble |

---

## 주요 문서

| 문서 | 설명 |
|------|------|
| [docs/api_contract.md](docs/api_contract.md) | BE ↔ 2호기 API 계약 (상태/명령 포맷, 매핑 테이블, 에러 코드) |
| [docs/scenario_flow.md](docs/scenario_flow.md) | 시나리오 흐름도 (음성 명령, 자율 트리거, E-Stop 등) |
| [embedded/README.md](embedded/README.md) | 임베디드 환경 설정 및 실행 가이드 |

---

## 팀 JobUps (잡업s)

| 이름 | 역할 | 담당 |
|------|------|------|
| 오창민 | FE | 프론트엔드 + 디지털 트윈 (React, R3F, URDF) |
| 김강연 | BE | 백엔드 (FastAPI, API 설계) |
| 박소연 | BE + Embedded | 통합 + ACT 파이프라인 |
| 신재혁 | Embedded | 컴퓨터 비전 + AI (YOLOv8, MediaPipe, D456) |
| 김건호 | Embedded | 로봇팔 HW + 교시 수집 (SO-ARM101, LeRobot) |
| 김현준 | AI | LLM + 음성 파이프라인 (Ollama, STT/TTS) |
