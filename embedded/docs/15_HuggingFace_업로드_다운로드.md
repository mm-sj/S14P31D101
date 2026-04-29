# 15. Hugging Face 업로드 / 다운로드 가이드

이 문서는 일반 Hugging Face Hub 파일 업로드/다운로드와 LeRobot dataset/policy 업로드/다운로드를 구분합니다.

## 1. 용어

Hugging Face repo는 세 종류가 있습니다.

```text
dataset: 학습 데이터
model:   학습된 policy/checkpoint
space:   앱/데모
```

LeRobot dataset은 일반 파일 묶음이 아니라 아래 구조를 가진 dataset repo입니다.

```text
meta/info.json
meta/stats.json
meta/tasks.parquet
data/...
videos/...
```

LeRobot `0.4.4`는 dataset schema revision/tag로 `v3.0`을 사용합니다. 이 `v3.0`은 우리 데이터셋 버전이 아니라 LeRobot dataset 포맷 버전입니다.

## 2. 로그인

로컬 `embedded` 프로젝트 환경에서는 아래를 기본으로 씁니다.

```bash
cd /home/gunho/project/em/embedded

uv run huggingface-cli whoami
uv run huggingface-cli login --token <HF_TOKEN>
```

GPU 서버에서는 conda 환경 안에서 실행합니다.

```bash
cd training/lerobot_gpu
conda activate lerobot

huggingface-cli whoami
huggingface-cli login --token <HF_TOKEN>
```

`hf`는 newer CLI 이름이고, `huggingface-cli`는 호환되는 기존 이름입니다. 환경에 따라 둘 중 하나만 있을 수 있습니다.

## 3. 일반 HF 업로드 / 다운로드

일반 파일이나 폴더는 `huggingface-cli upload`로 올릴 수 있습니다.

```bash
huggingface-cli upload \
  ssafy-d101/<repo_name> \
  <local_path> \
  . \
  --repo-type=dataset \
  --private
```

다운로드는 아래처럼 합니다.

```bash
huggingface-cli download \
  ssafy-d101/<repo_name> \
  --repo-type=dataset \
  --local-dir <local_dir>
```

단, LeRobot dataset은 일반 업로드보다 다음 섹션의 `push_to_hub()`를 우선합니다.

## 4. LeRobot Dataset 업로드

권장 방식은 LeRobot의 `push_to_hub()`입니다. 이 경로는 파일 업로드뿐 아니라 LeRobot dataset schema tag(`v3.0`)도 함께 만듭니다.

예: keys dataset 업로드

```bash
cd /home/gunho/project/em/embedded

uv run python - <<'PY'
from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = "ssafy-d101/desk_clear_keys_left_v1"
root = "/home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v1"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=True)
print("uploaded with LeRobot push_to_hub")
PY
```

업로드가 자주 끊기거나 데이터가 크면:

```bash
uv run python - <<'PY'
from lerobot.datasets.lerobot_dataset import LeRobotDataset

repo_id = "ssafy-d101/desk_clear_keys_left_v1"
root = "/home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v1"

ds = LeRobotDataset(repo_id=repo_id, root=root)
ds.push_to_hub(private=True, upload_large_folder=True)
print("uploaded with LeRobot push_to_hub")
PY
```

일반 `huggingface-cli upload`로 LeRobot dataset을 올렸다면 `v3.0` tag가 자동으로 안 붙을 수 있습니다. 그때는 아래를 한 번 실행합니다.

```bash
uv run python - <<'PY'
from pathlib import Path
import json
from huggingface_hub import HfApi

repo_id = "ssafy-d101/desk_clear_keys_left_v1"
root = Path.home() / ".cache/huggingface/lerobot" / repo_id
tag = json.loads((root / "meta/info.json").read_text())["codebase_version"]

HfApi().create_tag(repo_id=repo_id, tag=tag, repo_type="dataset", exist_ok=True)
print(f"tag {tag} ok")
PY
```

## 5. GPU 서버에서 LeRobot Dataset 받기

대부분 직접 다운로드하지 않습니다. `DATASET_REPO_ID`만 env에 적으면 `lerobot-train` 또는 inspect 스크립트가 HF에서 자동으로 받습니다.

예: `configs/keys_v1_smoke.env`

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_keys_left_v1
DATASET_ROOT=
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"
```

검사:

```bash
cd training/lerobot_gpu
conda activate lerobot

bash scripts/10_inspect_dataset.sh configs/keys_v1_smoke.env
```

학습:

```bash
bash scripts/30_train.sh configs/keys_v1_smoke.env
bash scripts/30_train.sh configs/keys_v1_train.env
```

직접 다운로드해야 할 때만:

```bash
mkdir -p ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v1

huggingface-cli download \
  ssafy-d101/desk_clear_keys_left_v1 \
  --repo-type=dataset \
  --local-dir ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v1
```

## 6. Policy 업로드

학습 env에서 아래를 켜면 train 종료 시 policy를 HF model repo로 올립니다.

```bash
POLICY_PUSH_TO_HUB=true
POLICY_REPO_ID=ssafy-d101/desk_clear_keys_left_v1_act_v1
POLICY_PRIVATE=true
```

수동 업로드는 GPU bundle 스크립트를 씁니다.

```bash
cd training/lerobot_gpu

bash scripts/40_upload_policy.sh \
  configs/keys_v1_train.env \
  outputs/keys_v1_train/desk_clear_keys_left_v1_act_v1
```

## 7. 자주 나는 에러

`RevisionNotFoundError: Your dataset must be tagged with a codebase version`

```text
원인: HF dataset repo에 LeRobot schema tag(v3.0)가 없음
해결: LeRobot push_to_hub()로 다시 올리거나 create_tag 실행
```

`FileExistsError: Output directory ... already exists and resume is False`

```text
원인: GPU 서버의 TRAIN_OUTPUT_DIR 폴더가 이미 있음
해결: resume 하거나 TRAIN_OUTPUT_DIR을 새 이름으로 바꿈
주의: checkpoint 폴더를 바로 삭제하지 말 것
```

`Failed to spawn: hf`

```text
원인: 현재 환경에 hf CLI가 없음
해결: huggingface-cli를 쓰거나, embedded 폴더에서 uv run huggingface-cli 사용
```

## 8. 권장 순서

로컬 record 이후:

```text
1. ./scripts/lerobot/22_inspect_dataset.sh
2. LeRobotDataset(...).push_to_hub(private=True)
3. GPU 서버에서 scripts/10_inspect_dataset.sh
4. smoke train
5. full train
```

