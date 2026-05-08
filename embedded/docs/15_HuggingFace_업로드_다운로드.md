# 15. Hugging Face 업로드 / 다운로드 가이드

이 문서는 LeRobot dataset과 policy를 Hugging Face Hub에 올리고 GPU 서버에서 쓰는 방법만 정리합니다.

중요한 원칙:

```text
dataset 업로드: 로봇 PC에서 LeRobotDataset(...).push_to_hub()
dataset 다운로드: GPU 서버에서 DATASET_REPO_ID를 env에 적으면 자동 캐시
policy 업로드: 학습 env의 POLICY_PUSH_TO_HUB=true 또는 scripts/40_upload_policy.sh
```

LeRobot dataset은 일반 파일 묶음이 아닙니다. `data/`, `videos/`, `meta/`가 서로 맞아야 하고, `meta/info.json`의 LeRobot schema tag도 맞아야 합니다. 그래서 dataset은 일반 파일 업로드 방식보다 `LeRobotDataset.push_to_hub()`를 사용합니다.

## 1. Repo 종류

Hugging Face repo는 종류가 나뉩니다.

```text
dataset: record한 학습 데이터
model:   학습된 policy/checkpoint
space:   앱/데모
```

우리 작업에서 자주 쓰는 이름 예시:

```text
dataset repo: ssafy-d101/desk_clear_keys_left_v2
policy repo:  ssafy-d101/desk_clear_keys_left_v2_act_v1
```

`desk_clear_keys_left_v2`는 원본 record dataset이고, `desk_clear_keys_left_v2_act_v1`는 그 dataset으로 학습한 ACT policy입니다. 둘을 같은 이름으로 섞지 않습니다.

팔 기준도 이름에 남깁니다.

```text
pen_v1:               오른팔 기준 기존 검증 자산
desk_clear_*_left_*:  왼팔 기준 실제 데스크 정리 작업
```

## 2. Dataset 업로드

record를 끝낸 뒤 로봇 PC에서 실행합니다.

예: keys v2 dataset 업로드

```bash
cd /home/gunho/project/em/embedded

uv run python - <<'PY'
from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = "ssafy-d101/desk_clear_keys_left_v2"
root = "/home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=True)
print("uploaded with LeRobot push_to_hub:", repo_id)
PY
```

예: keys v3 dataset 업로드

```bash
cd /home/gunho/project/em/embedded

uv run python - <<'PY'
from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = "ssafy-d101/desk_clear_keys_left_v3"
root = "/home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v3"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=True)
print("uploaded with LeRobot push_to_hub:", repo_id)
PY
```

업로드가 중간에 자주 끊기면 `upload_large_folder=True`를 붙입니다.

```bash
cd /home/gunho/project/em/embedded

uv run python - <<'PY'
from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = "ssafy-d101/desk_clear_keys_left_v2"
root = "/home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=True, upload_large_folder=True)
print("uploaded with LeRobot push_to_hub:", repo_id)
PY
```

주의:

- 방금 record한 dataset 이름과 `repo_id`, `root`의 마지막 경로가 같아야 합니다.
- `desk_clear_keys_left_v2`를 record했는데 `desk_clear_keys_left_v1`을 push하면 v1이 다시 올라갑니다.
- 5 episode인데 업로드 파일이 20개 넘게 보여도 정상일 수 있습니다. 예를 들어 5 episode, 카메라 3대면 `data parquet 5개 + video 15개 + meta 파일들`이 올라갑니다.

위 `uv run python` 흐름을 자동화한 두 가지 wrapper가 `scripts/lerobot/`에 있습니다. 둘 다 같은 `lib/push_preflight.sh`를 거쳐 원격 repo 상태(존재 여부, episode 수, 인증)를 먼저 확인합니다.

**(a) record 시점 자동 push** — `PUSH_TO_HUB=true`로 record를 시작하면 `20_record_pen.sh`가 record 직전에 preflight를 실행합니다. `26_record_left_no_wrist_right.sh`, `23_record_task_session.sh`가 결국 `20`을 호출하므로 이들도 자동으로 적용됩니다.

```bash
PUSH_TO_HUB=true ./scripts/lerobot/20_record_pen.sh
# 또는 26_record_left_no_wrist_right.sh 등 상위 wrapper
```

preflight 분기:

```text
신규 repo:                 안내 후 통과
원격 있음 + 로컬 == 원격:  통과 (record 후 차이만 덧씌워짐)
원격 있음 + 로컬 > 원격:   통과 (갱신 push)
원격 있음 + 로컬 < 원격:   abort  (원격 메타 오염 위험)
HF 토큰 없음 / 401·403:    abort  (잘못된 repo 덮어쓰기 방지)
```

`config/lerobot/record.env`의 `PUSH_TO_HUB`은 기본 `false`입니다. 명령 앞에 `PUSH_TO_HUB=true`를 붙이거나 env 파일 한 줄을 수정해서 켭니다.

위험 케이스를 의도적으로 우회해야 할 때만 `PUSH_PREFLIGHT_FORCE=true`를 추가합니다. 인증 실패는 force로도 통과되지 않습니다.

**(b) 사후 업로드 wrapper** — record가 끝났는데 push만 따로 하고 싶을 때 씁니다.

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_keys_left_v2 \
  ./scripts/lerobot/27_push_dataset_to_hub.sh
```

내부에서 같은 preflight를 거친 뒤 `LeRobotDataset(...).push_to_hub(private=True, push_videos=True)` 표준 path로 푸시합니다 (§2 위의 `uv run python` 한 줄짜리와 결과가 같고 v3.0 schema tag도 자동 처리됩니다). 옵션은 env 변수로 넘깁니다.

```text
DATASET_ROOT          기본: ~/.cache/huggingface/lerobot/<repo_id>
PRIVATE               기본: true
PUSH_VIDEOS           기본: true
PUSH_PREFLIGHT_FORCE  기본: false
```

## 3. GPU 서버에서 Dataset 사용

GPU 서버에서 dataset을 직접 내려받는 명령을 따로 실행하지 않습니다. `DATASET_REPO_ID`를 env 파일에 적고 `10_inspect_dataset.sh`나 `30_train.sh`를 실행하면 LeRobot/HF cache로 자동 로드됩니다.

캐시 위치:

```text
~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2
```

GPU 서버 기본 준비:

```bash
cd /home/j-k14d101/S14P31D101/embedded/training/lerobot_gpu

source setup_env.sh
conda activate lerobot
bash scripts/00_check_env.sh
```

`lerobot-train: command not found`가 나오면 conda env가 활성화되지 않았거나 `setup_env.sh`가 끝까지 안 된 상태입니다. 위 3줄부터 다시 확인합니다.

## 4. Inspect Env 예시

`10_inspect_dataset.sh`는 학습이 아닙니다. HF dataset을 열 수 있는지, camera key와 shape가 맞는지 확인합니다.

예: `configs/keys_v2_inspect.env`

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_keys_left_v2
DATASET_ROOT=
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"
```

실행:

```bash
cd /home/j-k14d101/S14P31D101/embedded/training/lerobot_gpu
conda activate lerobot

bash scripts/10_inspect_dataset.sh configs/keys_v2_inspect.env
```

성공하면 대략 아래처럼 camera check가 OK로 나와야 합니다.

```text
[expected camera check]
  expected: ['front', 'wrist_left', 'wrist_right']
  actual  : ['front', 'wrist_left', 'wrist_right']
  OK

OK
```

## 5. Smoke Train Env 예시

smoke train은 진짜 학습을 짧게 돌려서 데이터 로딩, GPU, loss 계산, checkpoint 저장이 되는지 보는 용도입니다. 좋은 모델을 만들기 위한 설정이 아닙니다.

예: `configs/keys_v2_smoke.env`

```bash
CUDA_VISIBLE_DEVICES_VALUE=0

DATASET_REPO_ID=ssafy-d101/desk_clear_keys_left_v2
DATASET_ROOT=
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"

POLICY_TYPE=act
TRAIN_DEVICE=cuda

TRAIN_OUTPUT_DIR=outputs/keys_v2_smoke
TRAIN_JOB_NAME=desk_clear_keys_left_v2_act_smoke
TRAIN_STEPS=1000
TRAIN_BATCH_SIZE=1
TRAIN_NUM_WORKERS=0
TRAIN_SAVE_FREQ=500
TRAIN_LOG_FREQ=20
TRAIN_EVAL_FREQ=500
TRAIN_RESUME=false
SAVE_CHECKPOINT=true

POLICY_REPO_ID=
POLICY_PRIVATE=true
POLICY_PUSH_TO_HUB=false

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

실행:

```bash
cd /home/j-k14d101/S14P31D101/embedded/training/lerobot_gpu
conda activate lerobot

bash scripts/30_train.sh configs/keys_v2_smoke.env
```

## 6. Full Train Env 예시

smoke가 통과하면 full train을 실행합니다.

예: `configs/keys_v2_train.env`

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

실행:

```bash
cd /home/j-k14d101/S14P31D101/embedded/training/lerobot_gpu
conda activate lerobot

bash scripts/30_train.sh configs/keys_v2_train.env
```

학습이 끊겼고 checkpoint가 남아 있으면 resume 전용 스크립트를 씁니다.

```bash
bash scripts/31_resume_train.sh configs/keys_v2_train.env
```

## 7. Policy 업로드

full train env에서 아래처럼 설정하면 학습 종료 시 policy repo로 자동 push됩니다.

```bash
POLICY_REPO_ID=ssafy-d101/desk_clear_keys_left_v2_act_v1
POLICY_PRIVATE=true
POLICY_PUSH_TO_HUB=true
```

이미 학습은 끝났지만 자동 push를 못 했을 때만 40번을 씁니다. 40번은 dataset 업로드용이 아니라 policy 업로드용입니다.

```bash
cd /home/j-k14d101/S14P31D101/embedded/training/lerobot_gpu
conda activate lerobot

bash scripts/40_upload_policy.sh configs/keys_v2_train.env
```

기본 local path는 env의 아래 두 값을 합친 경로입니다.

```text
${TRAIN_OUTPUT_DIR}/${TRAIN_JOB_NAME}
```

다른 경로를 올려야 하면 두 번째 인자로 직접 줍니다.

```bash
bash scripts/40_upload_policy.sh \
  configs/keys_v2_train.env \
  outputs/keys_v2_train/desk_clear_keys_left_v2_act_v1
```

## 8. 캐시 확인과 갱신

GPU 서버에서 이미 같은 `DATASET_REPO_ID`를 열어본 적이 있으면 cache가 남아 있을 수 있습니다.

확인:

```bash
ls ~/.cache/huggingface/lerobot/ssafy-d101/
ls ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2/meta/
```

inspect가 계속 예전 데이터처럼 보이면 우선 repo id가 맞는지 확인합니다.

```bash
rg -n "DATASET_REPO_ID|TRAIN_OUTPUT_DIR|TRAIN_JOB_NAME|POLICY_REPO_ID" configs/keys_v2_train.env
```

정말 cache를 새로 받고 싶으면 기존 cache를 바로 지우기보다 이름을 바꿔 백업합니다.

```bash
mv ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2 \
   ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2_old_$(date +%Y%m%d_%H%M%S)

bash scripts/10_inspect_dataset.sh configs/keys_v2_inspect.env
```

## 9. 자주 나는 에러

`RevisionNotFoundError: Your dataset must be tagged with a codebase version`

```text
원인: dataset repo가 LeRobot schema tag를 갖고 있지 않음
해결: 로봇 PC에서 LeRobotDataset(...).push_to_hub(private=True)로 다시 업로드
```

`FileExistsError: Output directory ... already exists and resume is False`

```text
원인: GPU 서버의 TRAIN_OUTPUT_DIR 폴더가 이미 있음
해결 1: 새 실험이면 TRAIN_OUTPUT_DIR/ TRAIN_JOB_NAME을 새 이름으로 변경
해결 2: 이어서 학습이면 scripts/31_resume_train.sh 사용
주의: checkpoint가 필요한 폴더를 바로 삭제하지 말 것
```

`lerobot-train: command not found`

```text
원인: conda env가 활성화되지 않았거나 setup_env.sh가 끝까지 안 됨
해결: source setup_env.sh, conda activate lerobot, bash scripts/00_check_env.sh 순서로 확인
```

`[preflight] ERROR — 로컬 < 원격. 메타 오염 위험.`

```text
원인: 같은 repo_id 의 원격 dataset 이 로컬 cache 보다 episode 가 많음
     (다른 머신에서 이미 누적된 repo 에 빈 cache 로 push 하려는 상황)
해결 1: 의도된 누적이면 snapshot_download 후 RESUME=true 로 record 재시작
해결 2: 의도적 덮어쓰기면 PUSH_PREFLIGHT_FORCE=true
```

`[preflight] ERROR — HF Hub 인증 실패` 또는 `토큰이 없어 ... 구분할 수 없다`

```text
원인: huggingface-cli login 안 됨 / HF_TOKEN 미설정 / private repo 권한 없음
해결: huggingface-cli login 또는 HF_TOKEN 설정 후 다시 실행
주의: PUSH_PREFLIGHT_FORCE 로도 우회 불가 (잘못된 repo 덮어쓰기 방지)
```

## 10. 권장 순서

로컬 record 이후:

```text
1. 로봇 PC에서 dataset review/inspect
2. 로봇 PC에서 LeRobotDataset(...).push_to_hub(private=True)
3. GPU 서버에서 scripts/10_inspect_dataset.sh <inspect-env>
4. GPU 서버에서 scripts/30_train.sh <smoke-env>
5. GPU 서버에서 scripts/30_train.sh <train-env>
6. 학습 종료 후 policy repo 확인
7. 로봇 PC에서 eval env를 policy repo id에 맞춰 실행
```
