# 19. LeRobot 왼팔 Task wrist_right 제외 Ablation 계획

이 문서는 왼팔 desk clear task에서 오른팔 손목 카메라(`wrist_right`)가 과적합을 유발하는지 검증하기 위한 공유 업무계획서입니다.

ROI/front crop 실험은 변경 범위가 커서 이번 작업에서 제외합니다. ZMQ relay도 이번 학습 ablation 범위에서 사용하지 않습니다.

## 목표

- 원본 dataset `ssafy-d101/desk_clear_buds_left_o1`는 보존합니다.
- ACT policy 입력에서 `observation.images.wrist_right`만 제외한 모델을 학습합니다.
- 기존 3-camera baseline과 동일 조건으로 비교해 `wrist_right`의 기여 또는 과적합 가능성을 판단합니다.

## 코드 근거

LeRobot 0.4.4 기준:

- `policy.input_features`가 비어 있을 때만 dataset 전체 feature를 policy 입력으로 채웁니다.
- 명시된 visual feature가 dataset visual feature의 subset이면 검증을 통과합니다.
- ACT forward는 `config.image_features`에 포함된 카메라만 `OBS_IMAGES`로 모델에 넣습니다.
- 단, `LeRobotDataset.__getitem__`은 dataset metadata의 모든 video key를 디코딩하므로 `input_features` 방식은 I/O 절감이 아니라 policy input ablation입니다.

## 이번 변경

- `training/lerobot_gpu/scripts/30_train.sh`:
  - `POLICY_INPUT_FEATURES` env가 있으면 `--policy.input_features=...`로 전달합니다.
- `scripts/lerobot/30_train_pen.sh`:
  - 로컬 학습 wrapper에도 같은 옵션을 전달할 수 있게 맞췄습니다.
- `training/lerobot_gpu/configs/buds_left_o1_inspect.env`:
  - target dataset 검사 설정입니다.
- `training/lerobot_gpu/configs/buds_left_o1_no_wrist_right_smoke.env`:
  - no-wrist-right smoke train 설정입니다.
- `training/lerobot_gpu/configs/buds_left_o1_no_wrist_right_train.env`:
  - no-wrist-right 본 학습 설정입니다.

## 실행 순서

### 1. Dataset 검사

GPU 서버에서 먼저 원본 dataset feature를 확인합니다.

```bash
source setup_env.sh
conda activate lerobot

bash scripts/10_inspect_dataset.sh configs/buds_left_o1_inspect.env --update
```

기대 카메라:

```text
front wrist_left wrist_right
```

### 2. No-wrist-right smoke train

```bash
bash scripts/30_train.sh configs/buds_left_o1_no_wrist_right_smoke.env
```

확인할 것:

- `lerobot-train` command에 `--policy.input_features=...`가 출력되는지
- 초기 step에서 batch/model shape 에러가 없는지
- output config의 input feature에 `wrist_right`가 없는지

### 3. No-wrist-right 본 학습

```bash
bash scripts/30_train.sh configs/buds_left_o1_no_wrist_right_train.env
```

비교 기준:

- baseline: `ssafy-d101/buds_left_o1_act_b16_20000_cs50_as_10_5e-5`
- ablation: `configs/buds_left_o1_no_wrist_right_train.env`

동일하게 유지할 것:

- dataset repo
- train steps
- batch size
- ACT architecture
- learning rate
- seed 기본값

달라지는 것:

- policy input visual features: `front + wrist_left`
- policy repo/output/job name

## 결과 기록 양식

실험이 끝나면 이 문서 또는 별도 로그 문서에 아래 값을 남깁니다.

```text
experiment:
  baseline_policy:
  ablation_policy:
  dataset_repo_id:
  train_steps:
  batch_size:
  train_loss_final:
  eval_success_rate:
  eval_episode_count:
  observed_failure_modes:
  conclusion:
```

## 다음 단계

1. no-wrist-right 모델이 baseline과 비슷하거나 더 안정적이면 실제 eval에서 오른팔 카메라 의존도를 낮춘 구성을 우선합니다.
2. 학습 속도와 저장 비용도 줄여야 하면 `lerobot-edit-dataset --operation.type remove_feature --new_repo_id ...`로 파생 dataset을 따로 만듭니다.
3. ROI/front crop은 이번 ablation과 분리합니다. 적용하려면 dataset 전처리와 runtime direct camera crop을 별도 작업으로 설계합니다.
