#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ -f "$RECORD_ENV" ]]; then
  # shellcheck disable=SC1090
  source "$RECORD_ENV"
fi

# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/dataset_env.sh"

if [[ "${1:-}" != "" && "${1:-}" != --* ]]; then
  DATASET_REPO_ID="$1"
  shift
fi

if [[ "${1:-}" != "" && "${1:-}" != --* ]]; then
  DATASET_ROOT="$1"
  shift
fi

load_last_dataset_if_needed

: "${DATASET_REPO_ID:?DATASET_REPO_ID is required. 예: DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_v1_clean ./scripts/lerobot/25_review_dataset.sh}"

if [[ -z "${DATASET_ROOT:-}" ]]; then
  DATASET_ROOT="$HOME/.cache/huggingface/lerobot/${DATASET_REPO_ID}"
fi

PHYSICAL_REPLAY_COMMAND=$(
  printf 'DATASET_REPO_ID=%q DATASET_ROOT=%q ./scripts/lerobot/31_replay_pen.sh {episode}' \
    "$DATASET_REPO_ID" "$DATASET_ROOT"
)

echo "[review] repo : $DATASET_REPO_ID"
echo "[review] root : $DATASET_ROOT"
echo
echo "키:"
echo "  d     : 현재 episode 삭제 표시 후 다음 episode"
echo "  u     : 현재 episode 삭제 표시 해제"
echo "  →/Enter: 다음 episode"
echo "  ←     : 이전 episode"
echo "  r     : 현재 episode 영상 다시 보기"
echo "  Space : 일시정지/재생"
echo "  m     : 현재 episode를 실제 follower arm으로 replay (31_replay_pen.sh, 별도 확인문 있음)"
echo "  q/Esc : 종료 후 삭제 후보 확인"
echo

CMD=(
  uv
  run
  python
  scripts/lerobot/diagnostics/review_dataset_episodes.py
  "--repo-id=${DATASET_REPO_ID}"
  "--root=${DATASET_ROOT}"
  "--physical-replay-command=${PHYSICAL_REPLAY_COMMAND}"
)

CMD+=("$@")

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'
"${CMD[@]}"
