#!/usr/bin/env bash

# 이미 record 끝난 로컬 LeRobot dataset 을 HF Hub 로 사후 push 한다.
#
# 사용 예:
#   DATASET_REPO_ID=ssafy-d101/pick_key_left_001 ./scripts/lerobot/27_push_dataset_to_hub.sh
#   DATASET_REPO_ID=ssafy-d101/foo PRIVATE=false PUSH_VIDEOS=true ./scripts/lerobot/27_push_dataset_to_hub.sh
#
# 옵션:
#   DATASET_ROOT          로컬 dataset 경로 (기본: ~/.cache/huggingface/lerobot/<repo_id>)
#   PRIVATE               true (기본) | false  — repo private 여부
#   PUSH_VIDEOS           true (기본) | false
#   PUSH_PREFLIGHT_FORCE  true 면 preflight 위험 케이스도 강제 진행
#
# 동작:
#   1) lib/push_preflight.sh 의 preflight_push_target 으로 안전 체크
#   2) LeRobotDataset(repo_id, root).push_to_hub(...) — 표준 path.
#      v3.0 codebase tag 와 dataset card 까지 LeRobot 이 자동 처리한다.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found. 먼저 ./scripts/bootstrap.sh 를 실행하라." >&2
  exit 1
fi

: "${DATASET_REPO_ID:?DATASET_REPO_ID is required (e.g. DATASET_REPO_ID=ssafy-d101/foo)}"

DATASET_ROOT_DEFAULT="${HF_LEROBOT_HOME:-${HOME}/.cache/huggingface/lerobot}/${DATASET_REPO_ID}"
DATASET_ROOT="${DATASET_ROOT:-$DATASET_ROOT_DEFAULT}"
PRIVATE="${PRIVATE:-true}"
PUSH_VIDEOS="${PUSH_VIDEOS:-true}"

if [[ ! -d "$DATASET_ROOT" ]]; then
  echo "[error] dataset 경로가 없다: $DATASET_ROOT" >&2
  echo "        DATASET_ROOT 를 명시하거나 record 부터 다시 하라." >&2
  exit 1
fi
if [[ ! -f "$DATASET_ROOT/meta/info.json" ]]; then
  echo "[error] meta/info.json 이 없다 — LeRobot dataset 이 아니거나 손상되었다: $DATASET_ROOT" >&2
  exit 1
fi

if ! LOCAL_TOTAL="$(python3 - "$DATASET_ROOT/meta/info.json" <<'PY'
import json, sys
try:
    print(int(json.load(open(sys.argv[1])).get("total_episodes", 0)))
except Exception as exc:
    print(f"meta/info.json parse 실패: {exc!r}", file=sys.stderr)
    sys.exit(1)
PY
)"; then
  echo "[error] meta/info.json 을 파싱하지 못했다. dataset 손상 의심." >&2
  exit 1
fi

echo "[push] repo_id=${DATASET_REPO_ID}"
echo "[push] root=${DATASET_ROOT}"
echo "[push] local_total_episodes=${LOCAL_TOTAL} private=${PRIVATE} push_videos=${PUSH_VIDEOS}"

# shellcheck source=/dev/null
source "$ROOT_DIR/scripts/lerobot/lib/push_preflight.sh"
preflight_push_target "$DATASET_REPO_ID" "$LOCAL_TOTAL"

uv run python - "$DATASET_REPO_ID" "$DATASET_ROOT" "$PRIVATE" "$PUSH_VIDEOS" <<'PY'
import sys

from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = sys.argv[1]
root = sys.argv[2]
private = sys.argv[3].lower() == "true"
push_videos = sys.argv[4].lower() == "true"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=private, push_videos=push_videos)
print(f"[push] done: https://huggingface.co/datasets/{repo_id}")
PY
