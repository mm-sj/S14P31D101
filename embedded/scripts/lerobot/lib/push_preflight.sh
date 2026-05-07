#!/usr/bin/env bash

# LeRobot dataset push_to_hub 안전장치.
#
# 호출:
#   preflight_push_target <repo_id> <local_total_episodes>
#
# 동작:
#   1) HfApi.repo_info 로 원격 repo 존재 여부 확인.
#   2) 존재하면 meta/info.json 다운로드 후 total_episodes 비교.
#   3) 로컬 < 원격 → exit 4 (원격 메타 오염 위험).
#      그 외 → 정보만 찍고 통과.
#
# return:
#   0  통과 (push 진행 가능)
#   4  중단 권고 (메타 오염 위험 또는 비정상 repo) — caller 가 종료해야 한다.
#   5  잘못된 인자
#   6  HF Hub 조회 실패 (네트워크/토큰)
#
# bypass:
#   PUSH_PREFLIGHT_FORCE=true 면 위험 케이스에서도 0 반환.
#
# 호출자는 PUSH_TO_HUB=true 일 때만 호출하면 된다.

preflight_push_target() {
  local repo_id="${1:-}"
  local local_total="${2:-0}"

  if [[ -z "$repo_id" ]]; then
    echo "[preflight] DATASET_REPO_ID 가 비어있다. push 대상 repo를 지정하라." >&2
    return 5
  fi

  echo "[preflight] HF Hub 조회: ${repo_id} (local total_episodes=${local_total})"

  local result
  if ! result="$(uv run python - "$repo_id" "$local_total" <<'PY'
import json
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi, get_token
from huggingface_hub.errors import (
    EntryNotFoundError,
    GatedRepoError,
    HfHubHTTPError,
    RepositoryNotFoundError,
)

repo_id = sys.argv[1]
api = HfApi()
token = get_token()


def _http_status(exc):
    return getattr(getattr(exc, "response", None), "status_code", None)


try:
    api.repo_info(repo_id=repo_id, repo_type="dataset")
except GatedRepoError as exc:
    print(f"STATUS=AUTH_FAILED\nMSG=gated repo: {exc}")
    sys.exit(0)
except RepositoryNotFoundError:
    # 토큰이 없으면 '실제 없음' 과 'private 권한 없음' 을 구분할 수 없다.
    if token is None:
        print("STATUS=AUTH_UNKNOWN\nMSG=no HF token; cannot tell missing-vs-private apart")
        sys.exit(0)
    print("STATUS=NEW")
    sys.exit(0)
except HfHubHTTPError as exc:
    code = _http_status(exc)
    if code in (401, 403):
        print(f"STATUS=AUTH_FAILED\nMSG=http {code}: {exc}")
        sys.exit(0)
    print(f"STATUS=ERROR\nMSG={exc!r}")
    sys.exit(0)
except Exception as exc:
    print(f"STATUS=ERROR\nMSG={exc!r}")
    sys.exit(0)

try:
    with tempfile.TemporaryDirectory() as tmp:
        info_path = api.hf_hub_download(
            repo_id=repo_id,
            filename="meta/info.json",
            repo_type="dataset",
            local_dir=tmp,
        )
        remote_total = int(json.loads(Path(info_path).read_text(encoding="utf-8")).get("total_episodes", 0))
except EntryNotFoundError as exc:
    print(f"STATUS=META_MISSING\nMSG={exc!r}")
    sys.exit(0)
except GatedRepoError as exc:
    print(f"STATUS=AUTH_FAILED\nMSG=gated repo: {exc}")
    sys.exit(0)
except HfHubHTTPError as exc:
    code = _http_status(exc)
    if code in (401, 403):
        print(f"STATUS=AUTH_FAILED\nMSG=http {code}: {exc}")
        sys.exit(0)
    print(f"STATUS=ERROR\nMSG={exc!r}")
    sys.exit(0)
except Exception as exc:
    print(f"STATUS=META_MISSING\nMSG={exc!r}")
    sys.exit(0)

print(f"STATUS=EXISTS\nREMOTE_TOTAL={remote_total}")
PY
  )"; then
    echo "[preflight] HF Hub 조회 자체가 실패했다 (uv/lerobot venv 확인)." >&2
    return 6
  fi

  local status="" remote_total=0 extra=""
  while IFS='=' read -r k v; do
    case "$k" in
      STATUS) status="$v" ;;
      REMOTE_TOTAL) remote_total="$v" ;;
      MSG) extra="$v" ;;
    esac
  done <<<"$result"

  case "$status" in
    NEW)
      echo "[preflight] OK — '${repo_id}' 은 신규 repo. push 시 새로 생성된다."
      return 0
      ;;
    AUTH_FAILED)
      echo "[preflight] ERROR — HF Hub 인증 실패 (${extra:-unknown})." >&2
      echo "[preflight] huggingface-cli login 또는 HF_TOKEN 으로 토큰을 설정한 뒤 다시 시도하라." >&2
      echo "[preflight] PUSH_PREFLIGHT_FORCE 로는 우회할 수 없다 (잘못된 repo 에 덮어쓰기 위험)." >&2
      return 6
      ;;
    AUTH_UNKNOWN)
      echo "[preflight] ERROR — HF 토큰이 없어 '없는 repo' 와 'private repo 권한 없음' 을 구분할 수 없다." >&2
      echo "[preflight] huggingface-cli login 또는 HF_TOKEN 을 설정해 다시 실행하라." >&2
      echo "[preflight] PUSH_PREFLIGHT_FORCE 로는 우회할 수 없다." >&2
      return 6
      ;;
    META_MISSING)
      echo "[preflight] WARN — repo는 있으나 meta/info.json 을 못 받았다 (${extra:-unknown})."
      echo "[preflight] WARN — 빈 repo 또는 비-LeRobot dataset 일 수 있다. 그대로 push 하면 덮어쓴다."
      if [[ "${PUSH_PREFLIGHT_FORCE:-false}" != "true" ]]; then
        echo "[preflight] 의도된 동작이면 PUSH_PREFLIGHT_FORCE=true 를 붙여 다시 실행하라."
        return 4
      fi
      echo "[preflight] PUSH_PREFLIGHT_FORCE=true — 강제 진행."
      return 0
      ;;
    EXISTS)
      echo "[preflight] remote total_episodes=${remote_total}, local=${local_total}"
      if (( local_total < remote_total )); then
        echo "[preflight] ERROR — 로컬 episode 수가 원격보다 적다."
        echo "[preflight] 이대로 push 하면 meta/* 가 작은 숫자로 덮여 원격 메타가 오염된다."
        echo
        echo "  의도된 누적이면:"
        echo "    1) 먼저 원격 dataset 을 로컬 cache 로 동기화하라:"
        echo "       uv run python -c \"from huggingface_hub import snapshot_download; snapshot_download('${repo_id}', repo_type='dataset', local_dir='\${HOME}/.cache/huggingface/lerobot/${repo_id}')\""
        echo "    2) RESUME=true 로 record 를 다시 실행하라."
        echo
        echo "  의도된 덮어쓰기면 PUSH_PREFLIGHT_FORCE=true 를 붙여라."
        if [[ "${PUSH_PREFLIGHT_FORCE:-false}" != "true" ]]; then
          return 4
        fi
        echo "[preflight] PUSH_PREFLIGHT_FORCE=true — 강제 진행."
      elif (( local_total == remote_total )); then
        echo "[preflight] OK — 로컬·원격 episode 수 동일. record 후 추가된 만큼 덧씌워진다."
      else
        echo "[preflight] OK — 로컬이 원격보다 $(( local_total - remote_total )) episode 많다. 갱신 push."
      fi
      return 0
      ;;
    ERROR)
      echo "[preflight] HF Hub 조회 오류: ${extra:-unknown}" >&2
      echo "[preflight] 토큰/권한/네트워크를 확인하라. 검증 없이 진행하려면 PUSH_PREFLIGHT_FORCE=true." >&2
      if [[ "${PUSH_PREFLIGHT_FORCE:-false}" == "true" ]]; then
        echo "[preflight] PUSH_PREFLIGHT_FORCE=true — 강제 진행."
        return 0
      fi
      return 6
      ;;
    *)
      echo "[preflight] 예상치 못한 응답: ${result}" >&2
      return 6
      ;;
  esac
}
