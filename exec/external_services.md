# 외부 서비스 정보

> 프로젝트 **Jabis (잡이s)** 에서 사용하는 외부 서비스 가입 및 활용 정보

---

## 1. Ollama (LLM 로컬 추론)

| 항목 | 내용 |
|------|------|
| **서비스 유형** | 로컬 LLM 실행 엔진 (오픈소스, 무료) |
| **사용 목적** | 로봇 대화 응답, 명령 해석 (NLU) |
| **실행 위치** | 2호기 Jetson Orin Nano (로컬, 인터넷 연결 불필요) |
| **설치 방법** | `curl -fsSL https://ollama.com/install.sh \| sh` |
| **가입 필요 여부** | **불필요** (완전 로컬 실행) |
| **사용 모델** | `qwen2.5:7b-q4` (기본값, `.env`에서 변경 가능) |
| **API 엔드포인트** | `http://localhost:11434/api/generate` |
| **포트** | 11434 |
| **비고** | BRAIN_PROVIDER=local 설정 시 사용. 모델 다운로드 용량 약 4-7GB |

```bash
# 설치 후 모델 다운로드
ollama pull qwen2.5:7b-q4

# 서비스 실행
ollama serve
```

---

## 2. Intel RealSense SDK

| 항목 | 내용 |
|------|------|
| **서비스 유형** | 오픈소스 카메라 드라이버/SDK |
| **사용 목적** | D456(Top 카메라), D405(전면 카메라) 제어 |
| **가입 필요 여부** | **불필요** |
| **설치 방법** | APT 저장소 등록 후 설치 (아래 참고) |
| **대상 장비** | 1호기(D405), 2호기(D456) Jetson |

```bash
# RealSense SDK 설치 (Ubuntu 22.04)
sudo mkdir -p /etc/apt/keyrings
curl -sSf https://librealsense.intel.com/Debian/librealsense.pgp \
  | sudo tee /etc/apt/keyrings/librealsense.pgp > /dev/null
echo "deb [signed-by=/etc/apt/keyrings/librealsense.pgp] \
  https://librealsense.intel.com/Debian/apt-repo $(lsb_release -cs) main" \
  | sudo tee /etc/apt/sources.list.d/librealsense.list
sudo apt update
sudo apt install -y librealsense2-dkms librealsense2-utils
```

---

## 3. HuggingFace (LeRobot 모델/체크포인트)

| 항목 | 내용 |
|------|------|
| **서비스 유형** | AI 모델 허브 |
| **사용 목적** | LeRobot v0.4.4 패키지 소스 설치, ACT 정책 체크포인트 다운로드 |
| **가입 필요 여부** | 선택 (공개 모델은 비회원 다운로드 가능) |
| **가입 URL** | https://huggingface.co/ |
| **LeRobot 소스** | `git+https://github.com/huggingface/lerobot@v0.4.4` |
| **비고** | 프라이빗 모델·데이터셋 사용 시 HF 토큰 필요 |

---

## 4. PyTorch CUDA 인덱스 (Jetson 전용)

| 항목 | 내용 |
|------|------|
| **서비스 유형** | PyPI 커스텀 인덱스 (무료) |
| **사용 목적** | Jetson Orin(SM_87) 호환 CUDA wheel 제공 |
| **가입 필요 여부** | **불필요** |
| **Jetson 미러** | `https://pypi.jetson-ai-lab.io/jp6/cu126/+simple/` |
| **공식 PyTorch** | `https://download.pytorch.org/whl/cu126` |
| **비고** | `uv sync` 시 pyproject.toml의 `[tool.uv.index]`로 자동 분기 |

