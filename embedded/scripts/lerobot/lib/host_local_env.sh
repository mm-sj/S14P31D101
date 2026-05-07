#!/usr/bin/env bash
# host-local hardware bindings (gitignored) 를 source.
# 다른 *.env (robot.env / record.env / teleop.env) 들이 source 되기 전에 entry script
# 에서 가장 먼저 호출해야 한다 — robot.env 안의 `EVAL_WRIST_*="${HOST_WRIST_*:-}"`
# 같은 fallback 표현이 source-time 에 평가되므로 HOST_* 가 미리 set 되어 있어야 한다.
# 형식/가이드는 config/lerobot/host.local.env.example 참조.

__HOST_LOCAL_ENV_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
__HOST_LOCAL_ENV_ROOT_DIR="$(cd "$__HOST_LOCAL_ENV_LIB_DIR/../../.." && pwd)"
__HOST_LOCAL_ENV_FILE="$__HOST_LOCAL_ENV_ROOT_DIR/config/lerobot/host.local.env"

if [[ -f "$__HOST_LOCAL_ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$__HOST_LOCAL_ENV_FILE"
  set +a
else
  echo "[host_local_env][warn] host.local.env 가 없습니다: $__HOST_LOCAL_ENV_FILE" >&2
  echo "[host_local_env][warn] config/lerobot/host.local.env.example 을 복사하고 by-path 를 채우세요." >&2
fi
