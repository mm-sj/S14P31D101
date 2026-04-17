#!/bin/bash
set -e

echo "=============================="
echo " DeskMate 개발 환경 세팅 시작"
echo "=============================="

# 1. uv 설치 확인
if ! command -v uv &> /dev/null; then
  echo "[설치] uv 설치 중..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.cargo/bin:$PATH"
else
  echo "[확인] uv 설치됨 $(uv --version)"
fi

# 2. BE 의존성 설치
echo "[BE] 의존성 설치 중..."
cd be
uv sync
cd ..

# 3. .env 파일 없으면 자동 복사
if [ ! -f be/.env ]; then
  echo "[BE] .env 파일 생성 중 (.env.example 복사)..."
  cp be/.env.example be/.env
  echo "[BE] be/.env 파일을 확인하고 값을 수정해주세요!"
else
  echo "[확인] be/.env 이미 존재함"
fi

# 4. npm install (Husky 세팅)
echo "[Husky] npm install 중..."
npm install

# 5. Docker 확인
if ! command -v docker &> /dev/null; then
  echo "[경고] Docker가 설치되지 않았습니다. Docker Desktop을 설치해주세요."
else
  echo "[확인] Docker 설치됨 $(docker --version)"
fi

echo ""
echo "=============================="
echo " 세팅 완료!"
echo " 실행: docker compose up -d"
echo "=============================="