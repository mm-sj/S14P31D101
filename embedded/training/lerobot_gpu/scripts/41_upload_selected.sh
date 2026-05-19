#!/usr/bin/env bash
# Upload selected-epoch checkpoints to HF (one repo per epoch) and generate
# a single eval_*.env (for the MAX of the requested epochs only). Strict epoch
# matching — aborts if any requested epoch has no saved checkpoint.
#
# eval.env 정책: 한 호출당 1개만 생성 (요청한 epoch 중 최대값 기준).
# 다른 epoch을 평가하려면 그 eval.env 안의 POLICY_REPO_ID만 손으로 바꿔서 재사용하세요.
# 자동 생성을 끄려면 SKIP_EVAL_ENV=true 로 호출.
#
# Usage:
#   41_upload_selected.sh <env-file> <ep1> [<ep2> ...]
#   41_upload_selected.sh <env-file> --list
#
# Examples:
#   41_upload_selected.sh configs/key_left_o1.env --list
#   41_upload_selected.sh configs/key_left_o1.env 5 10 15 20
#   41_upload_selected.sh configs/key_left_o1.env 10 12 15      # 12 없으면 abort
#
# Required env vars (in <env-file>):
#   TRAIN_OUTPUT_DIR, TRAIN_JOB_NAME, POLICY_REPO_ID
#   STEPS_PER_EPOCH    ← 1 epoch당 step 수 (dataset마다 다름, 새로 추가)
#   TRAIN_SAVE_FREQ    ← 저장 주기 (step)
# Optional:
#   POLICY_PRIVATE=true|false  (default true)
#   SINGLE_TASK                 (eval.env 작성에 쓰임)
#   EXPECTED_CAMERA_KEYS        (eval.env CAMERA_MODE 추론에 쓰임)

set -euo pipefail

err() { echo "41_upload_selected: $*" >&2; }
die() { err "$1"; exit "${2:-1}"; }

# === 인자 파싱 ===
[[ $# -ge 2 ]] || die "usage: 41_upload_selected.sh <env-file> <ep1> [<ep2> ...] | --list" 1
ENV_FILE="$1"; shift
[[ -f "$ENV_FILE" ]] || die "env file not found: $ENV_FILE" 1

LIST_ONLY=false
if [[ "$1" == "--list" ]]; then
  LIST_ONLY=true
  EPOCHS=()
else
  EPOCHS=("$@")
fi

# === env 로드 ===
set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a

: "${TRAIN_OUTPUT_DIR:?TRAIN_OUTPUT_DIR is required in env}"
: "${TRAIN_JOB_NAME:?TRAIN_JOB_NAME is required in env}"
: "${POLICY_REPO_ID:?POLICY_REPO_ID is required in env}"
: "${STEPS_PER_EPOCH:?STEPS_PER_EPOCH is required in env (1 epoch당 step 수)}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CKPT_DIR="$ROOT_DIR/$TRAIN_OUTPUT_DIR/checkpoints"
[[ -d "$CKPT_DIR" ]] || die "checkpoints dir not found: $CKPT_DIR" 1

# === 가능한 epoch 스캔 ===
declare -A EP_TO_STEP
declare -A STEP_TO_DIR

for d in "$CKPT_DIR"/*/; do
  base=$(basename "$d")
  [[ "$base" == "last" ]] && continue
  step_file="$d/training_state/training_step.json"
  [[ -f "$step_file" ]] || continue
  step=$(python3 -c "import json; print(json.load(open('$step_file'))['step'])")
  # exact epoch만 매칭 (mid-epoch 저장 제외)
  if (( step % STEPS_PER_EPOCH == 0 )); then
    ep=$(( step / STEPS_PER_EPOCH ))
    EP_TO_STEP[$ep]=$step
    STEP_TO_DIR[$step]="$d"
  fi
done

[[ "${#EP_TO_STEP[@]}" -gt 0 ]] || die "no checkpoint matches integer epoch (step % STEPS_PER_EPOCH == 0). 체크: STEPS_PER_EPOCH=$STEPS_PER_EPOCH" 1

AVAIL_SORTED=$(printf '%s\n' "${!EP_TO_STEP[@]}" | sort -n)
echo "[info] checkpoint dir : $CKPT_DIR"
echo "[info] STEPS_PER_EPOCH: $STEPS_PER_EPOCH"
echo "[info] 가능한 epoch:"
while IFS= read -r ep; do
  echo "         ep $ep  →  step ${EP_TO_STEP[$ep]}"
done <<< "$AVAIL_SORTED"

if [[ "$LIST_ONLY" == true ]]; then
  exit 0
fi

# === 요청 epoch 검증 ===
MISSING=()
for ep in "${EPOCHS[@]}"; do
  [[ "$ep" =~ ^[0-9]+$ ]] || die "epoch는 정수여야 함: $ep" 1
  [[ -n "${EP_TO_STEP[$ep]:-}" ]] || MISSING+=("$ep")
done

if [[ "${#MISSING[@]}" -gt 0 ]]; then
  err "요청한 epoch 중 체크포인트 없음: ${MISSING[*]}"
  err "가능한 epoch만 골라서 다시 호출해주세요."
  err "(혹은 학습 시 TRAIN_SAVE_FREQ를 더 잘게 잡아서 재학습)"
  exit 2
fi

# === POLICY_REPO_ID에 _ep<N>_ 패턴이 있어야 epoch별로 이름 변경 가능 ===
if ! [[ "$POLICY_REPO_ID" =~ _ep[0-9]+_ ]]; then
  die "POLICY_REPO_ID에 _ep<N>_ 패턴 필요 (epoch별 repo 이름 생성용): $POLICY_REPO_ID" 1
fi

PRIVATE_FLAG=()
[[ "${POLICY_PRIVATE:-true}" == "true" ]] && PRIVATE_FLAG=(--private)

CONFIG_DIR="$ROOT_DIR/../../config/lerobot"
[[ -d "$CONFIG_DIR" ]] || die "config dir not found: $CONFIG_DIR" 1

# === eval template 찾기 (같은 시리즈의 ep* 매칭, 없으면 첫 번째 eval) ===
# REPO_BASE_GLOB: POLICY_REPO_ID에서 _ep<N>_을 _ep*_로 치환하면 같은 시리즈의 어느
# epoch 템플릿이든 매치됨 (예: card_left_o1_act_b64_ep*_cs80_as40_lr5e5).
REPO_BASE_GLOB=$(echo "$POLICY_REPO_ID" | sed -E 's/_ep[0-9]+_/_ep*_/' | sed 's|.*/||')

shopt -s nullglob
_candidates=("$CONFIG_DIR"/eval_${REPO_BASE_GLOB}.env)
TEMPLATE="${_candidates[0]:-}"
if [[ -z "$TEMPLATE" ]]; then
  _all=("$CONFIG_DIR"/eval_*.env)
  for f in "${_all[@]}"; do
    [[ "$(basename "$f")" == "eval_buds_left.env" ]] && continue
    TEMPLATE="$f"
    break
  done
fi
shopt -u nullglob
[[ -n "$TEMPLATE" && -f "$TEMPLATE" ]] || err "[warn] eval template 못 찾음 → eval.env 생성 스킵"

# 템플릿을 메모리에 보관 — 루프에서 같은 파일을 덮어쓸 수 있어서 매번 디스크에서
# 읽으면 두 번째 epoch부터 빈 파일을 읽게 됨 (chicken-and-egg).
TEMPLATE_CONTENT=""
if [[ -n "$TEMPLATE" && -f "$TEMPLATE" ]]; then
  TEMPLATE_CONTENT=$(cat "$TEMPLATE")
fi

UPLOADED=()
EVAL_CREATED=()

for ep in "${EPOCHS[@]}"; do
  step="${EP_TO_STEP[$ep]}"
  src="${STEP_TO_DIR[$step]}/pretrained_model"
  [[ -d "$src" ]] || die "pretrained_model dir 없음: $src" 1

  REPO=$(echo "$POLICY_REPO_ID" | sed -E "s/_ep[0-9]+_/_ep${ep}_/")

  echo
  echo "=== [ep $ep / step $step] → $REPO ==="
  hf upload "$REPO" "$src" . \
    --repo-type=model "${PRIVATE_FLAG[@]}" \
    --commit-message "$TRAIN_JOB_NAME ${ep}ep (step $step)"
  UPLOADED+=("$REPO")
done

# === eval.env 생성: 요청 epoch 중 max 1개만 (관리 단순화) ===
# SKIP_EVAL_ENV=true 로 호출하면 끔.
if [[ -n "$TEMPLATE_CONTENT" && "${SKIP_EVAL_ENV:-}" != "true" ]]; then
  MAX_EP=$(printf '%s\n' "${EPOCHS[@]}" | sort -n | tail -1)
  MAX_STEP="${EP_TO_STEP[$MAX_EP]}"
  MAX_REPO=$(echo "$POLICY_REPO_ID" | sed -E "s/_ep[0-9]+_/_ep${MAX_EP}_/")
  MAX_REPO_LOCAL=$(echo "$MAX_REPO" | sed 's|.*/||')
  EVAL_FILE="$CONFIG_DIR/eval_${MAX_REPO_LOCAL}.env"
  awk -v repo="$MAX_REPO" -v eval_prefix="ssafy-d101/eval_${MAX_REPO_LOCAL}" -v ep="$MAX_EP" -v step="$MAX_STEP" '
    /^POLICY_REPO_ID=/ { print "POLICY_REPO_ID=" repo; next }
    /^EVAL_DATASET_PREFIX=/ { print "EVAL_DATASET_PREFIX=" eval_prefix; next }
    !header_done && /^# .*policy inference 설정\./ { print "# " repo " (ep" ep "/step" step ") policy inference 설정."; header_done=1; next }
    { print }
  ' <<< "$TEMPLATE_CONTENT" > "$EVAL_FILE"
  echo
  echo "  ✅ eval env (max ep $MAX_EP only): $EVAL_FILE"
  EVAL_CREATED+=("$EVAL_FILE")
fi

# === 결과 요약 ===
cat <<DONE

────────────────────────────────────────
✅ 완료: ${#UPLOADED[@]}개 epoch 업로드

업로드된 repo:
$(printf '  - https://huggingface.co/%s\n' "${UPLOADED[@]}")

DONE

if [[ "${#EVAL_CREATED[@]}" -gt 0 ]]; then
  cat <<DONE
생성된 eval env (${#EVAL_CREATED[@]}개):
$(printf '  - %s\n' "${EVAL_CREATED[@]}")

다음 단계 (gpu-commit 흐름):
  cd $(realpath --relative-to="$PWD" "$ROOT_DIR/..") && \\
    git add config/lerobot/ && \\
    git commit -m "[S14P31D101-333] eval: $(echo "$POLICY_REPO_ID" | sed -E 's/_ep[0-9]+_/_/' | sed 's|.*/||') 선택 epoch (${EPOCHS[*]}) eval 프로파일 추가" && \\
    git push origin S14P31D101-333-chore-lerobot_gpu-001-em
DONE
fi
