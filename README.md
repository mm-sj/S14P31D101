<div align="center">

# 🦾 Jabis · 잡이s

### 말하면 듣고, 책상을 보고, 두 팔로 정리하는 Physical AI 데스크 로봇

<img src="docs/readme/robot.gif" width="560" alt="양팔 로봇이 책상 위 물건을 정리하는 모습">

> **잡다(grab) + 복수형 s** — 두 팔로 다양한 물건을 잡는 AI 비서 로봇

🏆 **SSAFY 14기 자율 프로젝트 우수상**

[![홍보 영상](https://img.shields.io/badge/▶_홍보_영상-YouTube-red?style=for-the-badge&logo=youtube)](https://www.youtube.com/watch?v=pIx2FC31FqI)

</div>

<br>

## 📑 목차

1. [프로젝트 개요](#1️⃣-프로젝트-개요)
2. [서비스 소개](#2️⃣-서비스-소개)
3. [개발 환경](#3️⃣-개발-환경)
4. [시스템 아키텍처](#4️⃣-시스템-아키텍처)
5. [기술적 도전과 해결](#5️⃣-기술적-도전과-해결)
6. [실행 방법](#6️⃣-실행-방법)
7. [문서](#7️⃣-문서)

<br>

## 1️⃣ 프로젝트 개요

### 📅 개발 기간

| 구분 | 기간 |
| :--: | :--: |
| 전체 | 2026.04.08 ~ 2026.05.21 (7주) |

### 👥 팀 JobUps (잡업s)

| 이름 | 역할 | 담당 |
| :--: | :--: | :-- |
| 오창민 | FE | 웹 대시보드 · 디지털 트윈 (React, R3F, URDF) |
| 김강연 | BE | 백엔드 (FastAPI, API 설계) |
| 박소연 | BE · Embedded | 통신 · 통합, ACT 파이프라인 |
| 신재혁 | Embedded | 컴퓨터 비전 · AI (YOLOv8, MediaPipe, RealSense) |
| 김건호 | Embedded | 로봇팔 HW · 교시 데이터 수집 (SO-ARM101, LeRobot) |
| 김현준 | AI | LLM · 음성 파이프라인 (Ollama, STT/TTS) |

### 💡 기획 의도

책상은 하루에도 몇 번씩 용도가 바뀝니다. 일할 때, 영화 볼 때, 게임할 때, 나갈 때마다 필요한 물건과 놓일 자리가 다르고, 그걸 매번 사람이 직접 옮깁니다.

**Jabis**는 책상 위에 올라간 **양팔 로봇**이 사용자의 음성이나 터치 한 번으로 **책상을 지금 할 일에 맞게 재배치**하는 데스크 비서입니다.
카메라로 책상 위 물체와 사용자의 자세를 보고, LLM이 명령을 해석하고, 모방학습(ACT) 정책으로 두 팔이 물건을 집어 옮깁니다.

그리고 로봇이 지금 무엇을 보고 어떻게 움직이는지 사람이 한눈에 확인할 수 있도록, 로봇의 관절·인식·자세 데이터를 실시간 3D로 보여주는 **웹 대시보드와 디지털 트윈**을 함께 만들었습니다.

<br>

## 2️⃣ 서비스 소개

### 🔁 모드 전환 — 책상을 지금 할 일에 맞게

웹 대시보드 우측 상단 드롭다운, 1호기의 터치패널, 또는 음성으로 모드를 바꾸면 양팔이 모드에 맞게 물건을 재배치합니다. 대시보드 레이아웃도 모드에 맞게 함께 바뀝니다.

| 모드 | 로봇팔 동작 | 대시보드 |
| :--: | :-- | :-- |
| 🎯 **집중** | 거북목 · 졸음 자세를 감지해 피드백 | 졸음 감지 · 자세 수치 · 집중 타이머 · 실시간 자세 추이 |
| 🎬 **영화** | 마우스 · 카메라를 책상 안쪽 가장자리로 정리 | 졸음 감지 · 자세 수치 · 타이머 |
| 🎮 **게임** | 게이밍 키보드 · 마우스 세팅 | 물체 감지 현황 · 세션 타이머 · 시스템 로그 |
| 🚪 **외출** | 버즈 · 카드키를 트레이에 정리 | 카메라 4대 보안 대기 화면 |

<br>

### 🧊 디지털 트윈 — 실측 책상 위의 양팔 로봇

실측 책상(1200 × 600 × 700 mm) 3D 모델 위에 **SO-ARM101 URDF** 양팔 로봇을 올리고, WebSocket으로 들어오는 관절 각도를 실시간으로 반영합니다.
탑뷰 카메라의 YOLO 인식 결과는 책상 위 **3D 박스**로 세워 로봇이 무엇을 보고 있는지 바로 확인할 수 있습니다.

<p align="center">
  <img src="docs/readme/digital-twin.gif" width="720" alt="디지털 트윈 — 양팔 로봇과 인식 물체 3D 박스">
</p>

<br>

### 📡 실시간 모니터링 — 카메라 4대와 양팔 텔레메트리

탑뷰(D456) · 전면(D405) · 좌우 손목 카메라 4대의 MJPEG 스트림과, 양팔 6축 관절 각도 · 그리퍼 개폐 상태를 실시간으로 보여줍니다.
하단 시스템 로그에는 카메라 연결, 모드 전환, 작업 진행 상황이 쌓입니다.

<p align="center">
  <img src="docs/readme/dashboard-idle.jpg" width="720" alt="대기 모드 대시보드">
</p>

<p align="center">
  <img src="docs/readme/camera-telemetry.jpg" width="380" alt="카메라 4대와 양팔 텔레메트리 패널">
</p>

<br>

### 🛑 안전 장치 — E-Stop과 작업 승인

- **E-Stop**: 대시보드 어디서든 누를 수 있는 긴급 정지 버튼. BE를 거쳐 2호기 · 1호기 · 대시보드에 동시에 전달되고, 해제 전까지 모드 전환이 막힙니다.
- **작업 승인**: 로봇이 스스로 판단한 동작은 실행 전에 대시보드에 카드로 띄워, 사용자가 확인하거나 취소할 수 있습니다.
- **LLM 엔진 전환**: 상단 드롭다운에서 명령 해석에 쓸 LLM을 바꿀 수 있습니다.

<br>

### 📊 자세 리포트

집중 모드에서 쌓인 자세 데이터를 날짜별로 모아, 정상 자세 비율 · 거북목 감지 횟수 · 이상 자세가 많았던 시간대 · 시간대별 추이 · 최근 이상 감지 이력을 보여줍니다.

<p align="center">
  <img src="docs/readme/report.jpg" width="720" alt="자세 리포트 화면">
  <br><sub>개발용 mock 데이터로 렌더링한 화면</sub>
</p>

<br>

## 3️⃣ 개발 환경

**Frontend**
`React 19` `TypeScript` `Vite` `React Three Fiber` `drei` `Three.js` `urdf-loader` `Zustand` `react-use-websocket` `Recharts` `Tailwind CSS` `shadcn/ui` `Axios`

**Backend**
`Python 3.12` `FastAPI` `uvicorn` `SQLModel` `SQLite` `WebSocket` `httpx` `uv` `Docker`

**Embedded · AI**
`Python 3.10` `Jetson Orin Nano ×2` `LeRobot` `ACT (모방학습)` `SO-ARM101` `ROS2 Humble` `Intel RealSense D456 / D405` `YOLOv8 (Ultralytics)` `MediaPipe` `Ollama` `faster-whisper` `sherpa-onnx` `openWakeWord` `ZeroMQ` `PyTorch`

<br>

## 4️⃣ 시스템 아키텍처

```mermaid
flowchart TB
    subgraph Web["🖥️ 웹 대시보드 (FE)"]
        FE["React + R3F<br/>디지털 트윈 · 모드 전환 · E-Stop · 리포트"]
    end

    subgraph Server["⚙️ 백엔드 (BE)"]
        BE["FastAPI<br/>웹 ↔ 로봇 중계 · DB · WebSocket 릴레이"]
    end

    subgraph J1["🔎 Jetson 1호기 — 인식 · 음성"]
        J1a["D405 전면 카메라 → MediaPipe 자세 감지"]
        J1b["Top 스트림 수신 → YOLO 물체 감지"]
        J1c["키워드 감지 · Whisper STT · TTS"]
        J1d["터치패널"]
    end

    subgraph J2["🦾 Jetson 2호기 — 판단 · 제어"]
        J2a["D456 Top + 좌우 손목 카메라"]
        J2b["Ollama LLM"]
        J2c["ACT 정책 실행"]
        J2d["양팔 서보 제어 (SO-ARM101 L/R)"]
    end

    FE <-->|"REST + WebSocket"| BE
    BE <-->|"WebSocket · 카메라 업로드"| J1
    BE <-->|"WebSocket"| J2
    J1 <-->|"LAN 직결 WS<br/>perception · stt_command · e_stop"| J2
```

- **2대의 Jetson에 역할 분리** — 1호기는 보고 듣는 일(비전 · 음성), 2호기는 판단하고 움직이는 일(LLM · ACT · 서보)을 맡고, 두 기기는 LAN 직결 WebSocket으로 인식 결과와 음성 명령을 주고받습니다.
- **BE는 중계 허브** — 대시보드와 두 Jetson 사이의 상태 · 명령 · 카메라 스트림을 모으고 다시 뿌립니다. E-Stop은 BE에서 세 곳에 동시에 전파됩니다.
- **FE는 고빈도 데이터 소비자** — 관절 각도(약 20Hz)와 YOLO 인식(약 5Hz)을 WebSocket으로 받아 60fps 3D 씬에 반영합니다.

<br>

## 5️⃣ 기술적 도전과 해결

### 📦 실시간 인식 박스가 깜빡이던 문제 — 렌더링을 React 밖으로

**문제**
탑뷰 카메라의 YOLO 인식 결과(약 5Hz)가 WebSocket으로 들어올 때마다 3D 박스 목록 전체가 다시 렌더링됐습니다. 여기에 YOLO가 한두 프레임씩 물체를 놓치면 박스가 사라졌다 다시 생기면서 화면이 깜빡였습니다.

**해결**
- Zustand `subscribe`로 인식 결과를 **React 렌더링 밖에서** 받아 `ref`의 `Map`에 저장
- 박스의 위치와 크기는 `useFrame` 안에서 **lerp로 직접** 움직이고, React 리렌더는 새 물체가 생기거나 오래 안 보인 물체를 지울 때만 발생
- 마지막 감지 후 박스 유지 시간을 처음엔 800ms로 뒀다가, 실제 로봇에서 YOLO가 놓치는 구간을 보고 **2초(5Hz 기준 10프레임)** 로 늘림

**배운 점** 고빈도 실시간 데이터는 React 상태로 흘려보내지 않고, 화면에 필요한 변화만 React에 알리는 편이 낫다.

<br>

### 🤖 실제 로봇처럼 부드럽게 움직이는 디지털 트윈

| 문제 | 해결 |
| :-- | :-- |
| 관절 데이터는 20Hz, 화면은 60fps라 로봇이 뚝뚝 끊겨 움직임 | 들어온 관절 값 사이를 렌더 프레임마다 **lerp 보간** |
| 그리퍼 모터 각도와 URDF 링키지 관절 각도가 1:1로 대응하지 않음 | 실측 **룩업 테이블**을 만들어 선형 보간으로 변환 |
| URDF는 Z-up, Three.js는 Y-up | 로봇 루트에서 **좌표계 변환** |
| YOLO bbox는 픽셀 좌표라 3D에 바로 못 올림 | 탑뷰 픽셀 → **책상 평면 미터 좌표**로 변환하고, 물체 종류별 높이를 추정해 3D 박스로 세움 |
| 매 프레임 관절 탐색 · 정적 메시 행렬 계산 비용 | 조인트 참조를 **한 번만 찾아 캐싱**, 움직이지 않는 책상 메시는 `matrixAutoUpdate` 끔 |

<br>

## 6️⃣ 실행 방법

> 전체 빌드 · 배포 절차는 [포팅 매뉴얼](exec/porting_manual.md), 시연 순서는 [시연 시나리오](exec/demo_scenario.md)를 참고하세요.

<details>
<summary><b>Quick Start 펼치기</b></summary>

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



</details>

<br>

## 7️⃣ 문서

| 문서 | 설명 |
| :-- | :-- |
| [포팅 매뉴얼](exec/porting_manual.md) | 장비 구성 · 런타임 버전 · 빌드 및 실행 |
| [시연 시나리오](exec/demo_scenario.md) | Jetson 실행 순서 · 모드 전환 시연 흐름 |
| [외부 서비스](exec/external_services.md) | 사용한 외부 서비스 정리 |
| [API 계약](docs/api_contract.md) | BE ↔ 2호기 상태 · 명령 포맷, 매핑 테이블, 에러 코드 |
| [API 구현 현황](docs/api_summary.md) | 엔드포인트 · WebSocket 메시지 타입 정리 |
| [시나리오 흐름도](docs/archive/scenario_flow.md) | 음성 명령, 자율 트리거, E-Stop 흐름 |
| [YOLO × LeRobot](docs/yolo_lerobot) | ROI 전처리 · 인식 파이프라인 실험 기록 |
| [Embedded README](embedded/README.md) | 임베디드 환경 설정 및 실행 가이드 |
| [Git 워크플로우](docs/git_workflow.md) | 브랜치 · 커밋 규칙 |
