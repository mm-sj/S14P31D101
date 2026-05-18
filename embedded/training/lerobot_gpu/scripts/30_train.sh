#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${1:-$ROOT_DIR/configs/pen_v1_smoke.env}"
TRAIN_RESUME_OVERRIDE="${TRAIN_RESUME:-}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[error] env file not found: $ENV_FILE"
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "$ENV_FILE"
set +a

if [[ -n "$TRAIN_RESUME_OVERRIDE" ]]; then
  TRAIN_RESUME="$TRAIN_RESUME_OVERRIDE"
fi

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES_VALUE:-${CUDA_VISIBLE_DEVICES:-0}}"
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

if [[ "$POLICY_PUSH_TO_HUB" == "true" && -z "${POLICY_REPO_ID:-}" ]]; then
  echo "[error] POLICY_PUSH_TO_HUB=true 이면 POLICY_REPO_ID 가 필요합니다."
  exit 1
fi

CMD=(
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
if [[ -n "${POLICY_REPO_ID:-}" ]]; then
  CMD+=("--policy.repo_id=${POLICY_REPO_ID}")
fi
if [[ -n "${POLICY_PRIVATE:-}" ]]; then
  CMD+=("--policy.private=${POLICY_PRIVATE}")
fi
if [[ -n "${POLICY_INPUT_FEATURES:-}" ]]; then
  CMD+=("--policy.input_features=${POLICY_INPUT_FEATURES}")
fi
if [[ "${WANDB_MODE}" != "disabled" ]]; then
  CMD+=("--wandb.enable=true")
fi
if [[ -n "${WANDB_ENTITY:-}" ]]; then
  CMD+=("--wandb.entity=${WANDB_ENTITY}")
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

# resume=true 일 때 lerobot-train 은 --config_path 를 필수로 요구한다 (validate 단계에서
# "A config_path is expected when resuming a run" ValueError). 마지막 체크포인트의
# train_config.json 을 자동 첨부.
if [[ "${TRAIN_RESUME}" == "true" ]]; then
  RESUME_CONFIG="${TRAIN_OUTPUT_DIR}/checkpoints/last/pretrained_model/train_config.json"
  if [[ ! -f "$RESUME_CONFIG" ]]; then
    echo "[error] TRAIN_RESUME=true 인데 config 없음: $RESUME_CONFIG"
    exit 1
  fi
  CMD+=("--config_path=$RESUME_CONFIG")
fi

# LOG_DIR 을 OUTPUT_DIR 안에 두면 lerobot-train validate 의 output_dir.is_dir()
# 체크에 항상 걸려 FileExistsError 가 난다 (resume=False 일 때). 별도 위치로 분리.
LOG_DIR="outputs/_train_logs/${TRAIN_JOB_NAME}"
mkdir -p "$LOG_DIR"
LOG_FILE="${LOG_DIR}/train_$(date +%Y%m%d_%H%M%S).log"

echo "[info] env file: $ENV_FILE"
echo "[info] CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
echo "[info] PYTORCH_CUDA_ALLOC_CONF=$PYTORCH_CUDA_ALLOC_CONF"
echo "[info] log file: $LOG_FILE"
printf 'Running:'
printf ' %q' "${CMD[@]}"
printf '\n'

"${CMD[@]}" 2>&1 | tee -a "$LOG_FILE"
