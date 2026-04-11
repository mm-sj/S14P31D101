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

PY_VERSION="$(python --version 2>/dev/null || true)"
echo "Current Python: ${PY_VERSION:-not found}"

if [[ "${CONDA_DEFAULT_ENV:-}" != "lerobot" ]]; then
  echo "info: conda 'lerobot' 환경이 아닙니다. uv가 자체 .venv를 사용하므로 대부분 문제없습니다."
fi

if ! grep -q 'lerobot @ git+https://github.com/huggingface/lerobot@4eecbad3' pyproject.toml; then
  cat <<'EOF'
warning: pyproject.toml에 LeRobot git pin이 아직 반영되지 않았습니다.

권장 명령:
  uv add "lerobot @ git+https://github.com/huggingface/lerobot@4eecbad3"
  uv lock

그 뒤 다시 이 스크립트를 실행하세요.
EOF
fi

uv sync

cat <<'EOF'
설치 동기화가 끝났습니다.

다음 단계:
  ./scripts/install_ros2_jazzy.sh
  ./scripts/check_ros2.sh
  ./scripts/check_hw.sh
  cp config/teleop/teleop.env.example config/teleop/teleop.env
  ./scripts/run_teleop.sh
EOF
