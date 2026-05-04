# 17. LeRobot GPU 학습 로그 가이드

이 문서는 `training/lerobot_gpu` 번들에서 dataset을 검사하고 ACT policy를 학습할 때 보는 로그와 절차를 정리합니다.

현재 작업 기준:

```text
pen_v1:     오른팔 기준 기존 검증 자산
desk_clear: 왼팔 기준 실제 데스크 정리 작업
```

이 문서의 예시는 기본적으로 `desk_clear_*_left_*` 왼팔 dataset을 기준으로 듭니다. `pen_v1`은 오른팔 검증용이므로 이름과 policy를 섞지 않습니다.

## 1. 10번은 Smoke Train이 아님

`training/lerobot_gpu/scripts/10_inspect_dataset.sh`는 학습이 아니라 dataset inspect입니다.

하는 일:

- Hugging Face dataset을 로드할 수 있는지 확인
- `fps`, `total_episodes`, `total_frames` 확인
- camera key가 기대값과 맞는지 확인
- `action`, `observation.state` shape/name 확인

사용:

```bash
cd /home/gunho/project/em/embedded/training/lerobot_gpu

bash scripts/10_inspect_dataset.sh configs/keys_v2_inspect.env
```

성공 예:

```text
[expected camera check]
  expected: ['front', 'wrist_left', 'wrist_right']
  actual  : ['front', 'wrist_left', 'wrist_right']
  OK

OK
```

Smoke train은 `30_train.sh`에 smoke용 env를 넣어 실행합니다.

```bash
bash scripts/30_train.sh configs/keys_v2_smoke.env
```

## 2. Clean Dataset 설정

clean dataset은 오염된 시작 자세 episode를 제거해서 새로 만든 dataset입니다.

```text
ssafy-d101/desk_clear_keys_left_v1_clean
ssafy-d101/desk_clear_buds_left_v1_clean
```

camera key는 clean 여부와 상관없이 그대로입니다.

```bash
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"
```

아래처럼 쓰면 안 됩니다.

```bash
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right_clean"
```

## 3. Keys Left Train Env 예시

왼팔 desk clear 본 학습용 예시입니다.

```bash
CUDA_VISIBLE_DEVICES_VALUE=0

DATASET_REPO_ID=ssafy-d101/desk_clear_keys_left_v2
DATASET_ROOT=
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"

POLICY_TYPE=act
TRAIN_DEVICE=cuda

TRAIN_OUTPUT_DIR=outputs/keys_v2_train
TRAIN_JOB_NAME=desk_clear_keys_left_v2_act_v1
TRAIN_STEPS=10000
TRAIN_BATCH_SIZE=4
TRAIN_NUM_WORKERS=8
TRAIN_SAVE_FREQ=1000
TRAIN_LOG_FREQ=100
TRAIN_EVAL_FREQ=5000
TRAIN_RESUME=false
SAVE_CHECKPOINT=true

POLICY_REPO_ID=ssafy-d101/desk_clear_keys_left_v2_act_v1
POLICY_PRIVATE=true
POLICY_PUSH_TO_HUB=true

WANDB_MODE=disabled
WANDB_PROJECT=team_em_lerobot
WANDB_ENTITY=

ACT_DIM_MODEL=512
ACT_N_HEADS=8
ACT_DIM_FEEDFORWARD=2048
ACT_N_ENCODER_LAYERS=4
ACT_N_DECODER_LAYERS=1
ACT_CHUNK_SIZE=50
ACT_N_ACTION_STEPS=50
ACT_N_OBS_STEPS=1
TRAIN_LR=0.0001
```

진짜 smoke만 하려면 아래만 바꿉니다.

```bash
TRAIN_OUTPUT_DIR=outputs/keys_v2_smoke
TRAIN_JOB_NAME=desk_clear_keys_left_v2_act_smoke
TRAIN_STEPS=1000
TRAIN_BATCH_SIZE=1
TRAIN_NUM_WORKERS=0
TRAIN_SAVE_FREQ=500
TRAIN_LOG_FREQ=20
TRAIN_EVAL_FREQ=500
POLICY_PUSH_TO_HUB=false
POLICY_REPO_ID=
```

## 4. 권장 실행 순서

```bash
cd /home/gunho/project/em/embedded/training/lerobot_gpu

bash scripts/10_inspect_dataset.sh configs/keys_v2_inspect.env
bash scripts/30_train.sh configs/keys_v2_smoke.env
```

smoke가 통과하면 full 또는 short train을 실행합니다.

```bash
bash scripts/30_train.sh configs/keys_v2_train.env
```

이미 train을 돌렸고 loss가 정상적으로 내려가면 중단하지 않아도 됩니다.

## 5. 학습 로그 해석

예:

```text
step:600 smpl:2K ep:3 epch:0.10 loss:2.038 grdn:81.220 lr:1.0e-04 updt_s:0.095 data_s:0.003
```

각 항목 의미:

```text
step    optimizer update 횟수. 모델 파라미터를 몇 번 바꿨는지.
smpl    지금까지 본 sample 수. 대략 step x batch_size.
ep      episode 기준 진행량.
epch    epoch. 전체 dataset을 한 바퀴 보면 1.0.
loss    모델 예측 action과 dataset action의 오차 기반 학습 목적값.
grdn    gradient norm. 이번 update에서 파라미터를 움직이려는 힘의 크기.
lr      learning rate. 한 update에서 움직이는 크기.
updt_s  한 step의 forward/backward/optimizer update 시간.
data_s  data loader에서 batch를 가져오는 시간.
```

현재 예시 해석:

```text
loss: 2.403 -> 2.038
```

loss가 내려가고 있으므로 학습은 정상적으로 진행 중입니다.

```text
data_s: 0.003
```

데이터 로딩 병목은 아닙니다.

```text
updt_s: 0.095
```

한 step이 약 0.095초라 GPU 학습 속도도 정상 범위입니다.

## 6. 어떤 값을 봐야 하나

우선순위:

```text
1. loss
2. grdn
3. data_s
4. updt_s
```

판단:

- `loss`가 장기적으로 내려가면 정상입니다.
- `loss`가 잠깐 튀는 것은 흔합니다.
- `grdn`이 초반에 큰 것은 가능하지만, 계속 수백/수천으로 폭발하면 문제입니다.
- `data_s`가 `updt_s`보다 커지면 데이터 로딩이 병목입니다.
- `data_s=0.003` 같은 값이면 데이터 로딩은 문제가 아닙니다.

## 7. 왜 이런 지표가 생겼나

이 지표들은 한 사람이 한 번에 만든 것이 아니라, 최적화와 딥러닝 실무가 쌓이면서 생긴 운영 계기판입니다.

`loss`:

- 예측과 정답의 차이를 하나의 숫자로 만들기 위해 필요합니다.
- 이 값을 줄이는 방향으로 모델을 학습합니다.
- 최소제곱법 같은 오래된 통계/최적화 전통에서 이어진 개념입니다.

`gradient`, `learning rate`:

- loss를 줄이려면 어느 방향으로 파라미터를 바꿔야 하는지 알아야 합니다.
- gradient는 그 방향과 크기입니다.
- learning rate는 그 방향으로 얼마나 크게 움직일지 정합니다.
- gradient descent는 Cauchy의 steepest descent 계열로 거슬러 올라갑니다.

`stochastic / mini-batch 학습`:

- 전체 데이터를 매번 다 보면 너무 느립니다.
- 일부 batch만 보고 근사 gradient를 계산해서 빠르게 업데이트합니다.
- Robbins-Monro의 stochastic approximation 이후 신경망 학습에 널리 결합됐습니다.

`backpropagation`:

- 신경망의 여러 layer에 대해 gradient를 효율적으로 계산하는 방법입니다.
- Rumelhart, Hinton, Williams의 1986년 논문으로 대중화됐습니다.
- 현대 딥러닝에서 loss를 줄이는 핵심 계산 경로입니다.

`step`, `epoch`, `data_s`, `updt_s`:

- 이론 지표라기보다 학습 운영 지표입니다.
- 학습이 진행되는지, GPU가 노는지, data loader가 막히는지 확인하려고 학습 스크립트가 출력합니다.

## 8. Clean Dataset을 쓸 때 주의

clean dataset을 새로 만들었다면 학습 env도 반드시 clean repo를 봐야 합니다.

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_v1_clean
```

policy도 clean 이름으로 올리는 것이 좋습니다.

```bash
POLICY_REPO_ID=ssafy-d101/desk_clear_buds_left_v1_act_v1_clean
```

기존 `desk_clear_buds_left_v1_act_v1`에 덮어쓰면 어떤 dataset으로 학습했는지 추적이 어려워집니다.

왼팔/오른팔 기준도 이름에 남깁니다.

```text
pen_v1_act_v1                         오른팔 pen 검증용
desk_clear_keys_left_v2_act_v1         왼팔 keys 정리용
desk_clear_buds_left_v1_act_v1_clean   왼팔 buds clean dataset 학습용
```
