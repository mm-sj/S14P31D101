#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  cat <<'EOF'
uv가 설치되어 있지 않습니다.

설치 예시:
  curl -LsSf https://astral.sh/uv/install.sh | sh

설치 후 새 셸을 열거나 PATH를 다시 로드한 뒤 다시 실행하세요.
EOF
  exit 1
fi

PY_VERSION="$(python3 --version 2>/dev/null || python --version 2>/dev/null || true)"
echo "Current Python: ${PY_VERSION:-not found}"

if [[ "$PY_VERSION" != Python\ 3.10* ]]; then
  cat <<'EOF'
warning: 팀 표준 Python 버전은 3.10입니다.
warning: Jetson Orin Nano / Ubuntu 22.04 / ROS 2 Humble 기준으로 환경을 맞추고 있습니다.
warning: 다른 Python 버전에서도 일부 동작할 수 있지만, lockfile 및 wheel 호환성 검증 기준은 3.10입니다.
EOF
fi

if [[ "${CONDA_DEFAULT_ENV:-}" != "lerobot" ]]; then
  echo "info: conda 'lerobot' 환경이 아닙니다. uv가 자체 .venv를 사용하므로 대부분 문제없습니다."
fi

if ! grep -Fq 'lerobot[feetech] @ git+https://github.com/huggingface/lerobot@v0.4.4' pyproject.toml; then
  cat <<'EOF'
warning: pyproject.toml에 LeRobot Feetech 의존성이 아직 반영되지 않았습니다.

권장 명령:
  uv add "lerobot[feetech] @ git+https://github.com/huggingface/lerobot@v0.4.4"
  uv lock

그 뒤 다시 이 스크립트를 실행하세요.
EOF
fi

uv sync --locked

cat <<'EOF'
설치 동기화가 끝났습니다.

- 이 스크립트는 `uv sync --locked` 를 실행합니다.
- 현재 lockfile 기준으로 `lerobot[feetech]` 와 `feetech-servo-sdk` (`scservo_sdk`) 까지 함께 설치합니다.

다음 단계:
  python3 --version   # 팀 표준: 3.10
  ./scripts/install_ros2_humble.sh
  ./scripts/check_ros2.sh
  cp config/lerobot/teleop.env.example config/lerobot/teleop.env
  ./scripts/lerobot/00_check_hw.sh
  ./scripts/lerobot/10_run_teleop.sh
EOF
