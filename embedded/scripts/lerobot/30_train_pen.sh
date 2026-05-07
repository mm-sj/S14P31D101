#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RECORD_ENV="$ROOT_DIR/config/lerobot/record.env"
TRAIN_ENV="$ROOT_DIR/config/lerobot/train.env"

cd "$ROOT_DIR"

if ! command -v uv >/dev/null 2>&1; then
  echo "uv command not found."
  echo "먼저 ./scripts/bootstrap.sh 를 실행하세요."
  exit 1
fi

if [[ ! -f "$RECORD_ENV" ]]; then
  echo "record 설정 파일이 없습니다: $RECORD_ENV"
  echo "  cp config/lerobot/record.env.example config/lerobot/record.env"
  exit 1
fi

if [[ ! -f "$TRAIN_ENV" ]]; then
  echo "train 설정 파일이 없습니다: $TRAIN_ENV"
  echo "  cp config/lerobot/train.env.example config/lerobot/train.env"
  exit 1
fi

DATASET_REPO_ID_OVERRIDE="${DATASET_REPO_ID:-}"
DATASET_ROOT_OVERRIDE="${DATASET_ROOT:-}"

# shellcheck disable=SC1090
set -a
source "$RECORD_ENV"
# shellcheck disable=SC1090
source "$TRAIN_ENV"
set +a
[[ -n "$DATASET_REPO_ID_OVERRIDE" ]] && DATASET_REPO_ID="$DATASET_REPO_ID_OVERRIDE"
[[ -n "$DATASET_ROOT_OVERRIDE" ]] && DATASET_ROOT="$DATASET_ROOT_OVERRIDE"
# shellcheck disable=SC1091
source "$ROOT_DIR/scripts/lerobot/lib/dataset_env.sh"

load_last_dataset_if_needed

if [[ "${TRAIN_SMOKE:-false}" == "true" ]]; then
  TRAIN_STEPS="${SMOKE_TRAIN_STEPS:-100}"
  TRAIN_BATCH_SIZE="${SMOKE_TRAIN_BATCH_SIZE:-1}"
  TRAIN_NUM_WORKERS="${SMOKE_TRAIN_NUM_WORKERS:-0}"
  TRAIN_SAVE_FREQ="${SMOKE_TRAIN_SAVE_FREQ:-100}"
  TRAIN_LOG_FREQ="${SMOKE_TRAIN_LOG_FREQ:-10}"
  TRAIN_EVAL_FREQ="${SMOKE_TRAIN_EVAL_FREQ:-100}"
  POLICY_PUSH_TO_HUB=false
  WANDB_MODE=disabled
  echo "[smoke] TRAIN_STEPS=${TRAIN_STEPS} TRAIN_BATCH_SIZE=${TRAIN_BATCH_SIZE} TRAIN_NUM_WORKERS=${TRAIN_NUM_WORKERS}"
fi

export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"

: "${DATASET_REPO_ID:?DATASET_REPO_ID is required}"
: "${POLICY_TYPE:?POLICY_TYPE is required}"
: "${TRAIN_OUTPUT_DIR:?TRAIN_OUTPUT_DIR is required}"
: "${TRAIN_JOB_NAME:?TRAIN_JOB_NAME is required}"
: "${TRAIN_STEPS:?TRAIN_STEPS is required}"
: "${TRAIN_BATCH_SIZE:?TRAIN_BATCH_SIZE is required}"
: "${TRAIN_NUM_WORKERS:?TRAIN_NUM_WORKERS is required}"
: "${TRAIN_SAVE_FREQ:?TRAIN_SAVE_FREQ is required}"
: "${TRAIN_LOG_FREQ:?TRAIN_LOG_FREQ is required}"
: "${TRAIN_EVAL_FREQ:?TRAIN_EVAL_FREQ is required}"
: "${TRAIN_DEVICE:?TRAIN_DEVICE is required}"
: "${TRAIN_RESUME:?TRAIN_RESUME is required}"
: "${SAVE_CHECKPOINT:?SAVE_CHECKPOINT is required}"
: "${POLICY_PUSH_TO_HUB:?POLICY_PUSH_TO_HUB is required}"
: "${WANDB_MODE:?WANDB_MODE is required}"
: "${WANDB_PROJECT:?WANDB_PROJECT is required}"

CMD=(
  uv
  run
  lerobot-train
  "--dataset.repo_id=${DATASET_REPO_ID}"
  "--policy.type=${POLICY_TYPE}"
  "--output_dir=${TRAIN_OUTPUT_DIR}"
  "--job_name=${TRAIN_JOB_NAME}"
  "--steps=${TRAIN_STEPS}"
  "--batch_size=${TRAIN_BATCH_SIZE}"
  "--num_workers=${TRAIN_NUM_WORKERS}"
  "--save_freq=${TRAIN_SAVE_FREQ}"
  "--log_freq=${TRAIN_LOG_FREQ}"
  "--eval_freq=${TRAIN_EVAL_FREQ}"
  "--policy.device=${TRAIN_DEVICE}"
  "--resume=${TRAIN_RESUME}"
  "--save_checkpoint=${SAVE_CHECKPOINT}"
  "--policy.push_to_hub=${POLICY_PUSH_TO_HUB}"
  "--wandb.mode=${WANDB_MODE}"
  "--wandb.project=${WANDB_PROJECT}"
)

if [[ -n "${DATASET_ROOT:-}" ]]; then
  CMD+=("--dataset.root=${DATASET_ROOT}")
fi

if [[ -n "${WANDB_ENTITY:-}" ]]; then
  CMD+=("--wandb.entity=${WANDB_ENTITY}")
fi

if [[ -n "${POLICY_REPO_ID:-}" ]]; then
  CMD+=("--policy.repo_id=${POLICY_REPO_ID}")
fi

if [[ -n "${POLICY_INPUT_FEATURES:-}" ]]; then
  CMD+=("--policy.input_features=${POLICY_INPUT_FEATURES}")
fi

if [[ -n "${ACT_DIM_MODEL:-}" ]]; then
  CMD+=("--policy.dim_model=${ACT_DIM_MODEL}")
fi

if [[ -n "${ACT_N_HEADS:-}" ]]; then
  CMD+=("--policy.n_heads=${ACT_N_HEADS}")
fi

if [[ -n "${ACT_DIM_FEEDFORWARD:-}" ]]; then
  CMD+=("--policy.dim_feedforward=${ACT_DIM_FEEDFORWARD}")
fi

if [[ -n "${ACT_N_ENCODER_LAYERS:-}" ]]; then
  CMD+=("--policy.n_encoder_layers=${ACT_N_ENCODER_LAYERS}")
fi

if [[ -n "${ACT_N_DECODER_LAYERS:-}" ]]; then
  CMD+=("--policy.n_decoder_layers=${ACT_N_DECODER_LAYERS}")
fi

if [[ -n "${ACT_CHUNK_SIZE:-}" ]]; then
  CMD+=("--policy.chunk_size=${ACT_CHUNK_SIZE}")
fi

if [[ -n "${ACT_N_ACTION_STEPS:-}" ]]; then
  CMD+=("--policy.n_action_steps=${ACT_N_ACTION_STEPS}")
fi

if [[ -n "${ACT_N_OBS_STEPS:-}" ]]; then
  CMD+=("--policy.n_obs_steps=${ACT_N_OBS_STEPS}")
fi

if [[ -n "${TRAIN_LR:-}" ]]; then
  CMD+=("--policy.optimizer_lr=${TRAIN_LR}")
fi

printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'
echo "[info] PYTORCH_CUDA_ALLOC_CONF=${PYTORCH_CUDA_ALLOC_CONF}"
"${CMD[@]}"
