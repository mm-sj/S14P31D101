#!/usr/bin/env bash

set -euo pipefail

ENV_NAME="${LEROBOT_CONDA_ENV:-lerobot}"
PYTHON_VERSION="${LEROBOT_PYTHON_VERSION:-3.10}"

if ! command -v conda >/dev/null 2>&1; then
  echo "[error] conda command not found."
  echo "SSAFY Jupyter Hub에서는 보통 /opt/tljh/user/bin/conda 에 있습니다."
  return 1 2>/dev/null || exit 1
fi

CONDA_BASE="$(conda info --base)"
# shellcheck source=/dev/null
source "$CONDA_BASE/etc/profile.d/conda.sh"

if conda env list | awk '{print $1}' | grep -Fxq "$ENV_NAME"; then
  echo "[info] conda env already exists: $ENV_NAME"
else
  echo "[info] creating conda env: $ENV_NAME (python=$PYTHON_VERSION)"
  conda create -n "$ENV_NAME" "python=$PYTHON_VERSION" -y
fi

conda activate "$ENV_NAME"

python -m pip install --upgrade pip
python -m pip install "lerobot[feetech] @ git+https://github.com/huggingface/lerobot@v0.4.4"
python -m pip install "torch==2.10.0" "torchvision==0.25.0"

cat <<EOF

[done] environment is ready.

현재 셸에서는 이미 conda env가 활성화되어 있어야 합니다.
새 터미널을 열었다면 다시 실행하세요:

  conda activate $ENV_NAME

다음 단계:

  huggingface-cli login
  bash scripts/00_check_env.sh

EOF
