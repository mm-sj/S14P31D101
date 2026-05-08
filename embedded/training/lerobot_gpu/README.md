# LeRobot GPU Training Bundle

GPU 서버에서 SO-101 LeRobot policy를 학습하기 위한 최소 번들입니다.
로봇 하드웨어 제어, udev, ZMQ relay, calibration 파일은 이 폴더 범위가 아닙니다.

## 대상 환경

- 서버: SSAFY Jupyter Hub
- GPU: NVIDIA L40S, `CUDA_VISIBLE_DEVICES=0` 또는 `=1` (D101 할당: Device 0, 1)
- Python: 3.10
- 설치 방식: `conda + pip`
- Dataset 예시: `ssafy-d101/desk_clear_buds_left_o1`
- 기본 policy: `act`

팔 기준:

```text
pen_v1:     오른팔 기준 기존 검증 자산
desk_clear: 왼팔 기준 실제 데스크 정리 작업
```

## 빠른 시작

Jupyter terminal에서 이 폴더로 이동한 뒤 실행합니다.

```bash
source setup_env.sh
conda activate lerobot

bash scripts/00_check_env.sh
bash scripts/10_inspect_dataset.sh configs/buds_left_o1_inspect.env
bash scripts/30_train.sh configs/buds_left_o1_no_wrist_right_smoke.env
```

smoke train이 통과하면 `wrist_right` 카메라를 policy 입력에서 제외한 본 학습을 실행합니다.

```bash
bash scripts/30_train.sh configs/buds_left_o1_no_wrist_right_train.env
```

중간에 Jupyter 세션이 끊겼거나 학습을 재개해야 하면 같은 env 파일로 resume합니다.

```bash
bash scripts/31_resume_train.sh configs/buds_left_o1_no_wrist_right_train.env
```

## 파일 역할

| 파일 | 역할 |
|---|---|
| `setup_env.sh` | conda 환경 생성, LeRobot v0.4.4 설치 |
| `configs/buds_left_o1_inspect.env` | 왼팔 buds o1 dataset 검사 예시 |
| `configs/keys_v2_inspect.env` | 왼팔 desk clear dataset 검사 예시 |
| `configs/keys_v2_smoke.env` | 짧은 검증 학습용 설정 예시 |
| `configs/keys_v2_train.env` | 본 학습용 설정 예시 |
| `configs/buds_left_o1_no_wrist_right_smoke.env` | buds o1 `wrist_right` 제외 짧은 검증 학습용 설정 |
| `configs/buds_left_o1_no_wrist_right_train.env` | buds o1 `wrist_right` 제외 본 학습용 설정 |
| `configs/pen_v1_smoke.env` | 오른팔 pen 기존 검증 학습용 설정 |
| `configs/pen_v1_train.env` | 오른팔 pen 기존 본 학습용 설정 |
| `scripts/00_check_env.sh` | Python, torch, CUDA, HF 로그인 확인 |
| `scripts/10_inspect_dataset.sh` | HF dataset feature/episode 확인 |
| `scripts/30_train.sh` | `lerobot-train` 실행 |
| `scripts/31_resume_train.sh` | checkpoint resume 실행 |
| `scripts/40_upload_policy.sh` | 학습 산출물 수동 업로드 |

## Env 예시

`10_inspect_dataset.sh`용 최소 env:

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_o1
DATASET_ROOT=
EXPECTED_CAMERA_KEYS="front wrist_left wrist_right"
```

`30_train.sh`용 본 학습 env의 핵심 값:

```bash
DATASET_REPO_ID=ssafy-d101/desk_clear_buds_left_o1
TRAIN_OUTPUT_DIR=outputs/buds_left_o1_no_wrist_right_b16_20000_cs50_as_10_5e-5
TRAIN_JOB_NAME=buds_left_o1_act_no_wrist_right_b16_20000_cs50_as_10_5e-5
POLICY_REPO_ID=ssafy-d101/buds_left_o1_act_no_wrist_right_b16_20000_cs50_as_10_5e-5
POLICY_PUSH_TO_HUB=true
```

`TRAIN_OUTPUT_DIR`가 이미 존재하고 `TRAIN_RESUME=false`이면 LeRobot이 overwrite를 막습니다. 새 실험이면 output 이름을 바꾸고, 이어서 학습이면 `31_resume_train.sh`를 씁니다.

## 운영 규칙

- smoke train이 통과하기 전에는 full train을 돌리지 않습니다.
- 24시간 timeout에 대비해 `TRAIN_SAVE_FREQ`를 너무 크게 잡지 않습니다.
- `POLICY_PUSH_TO_HUB=true`를 켜려면 `POLICY_REPO_ID`를 반드시 설정합니다.
- 서버에 로봇 하드웨어 관련 파일을 복사하거나 실행하지 않습니다.
- dataset 업로드는 로봇 PC에서 `LeRobotDataset(...).push_to_hub()`로 처리합니다.
- `scripts/40_upload_policy.sh`는 dataset이 아니라 학습된 policy 수동 업로드용입니다.

## 업로드 방법

SSH가 없으면 Jupyter UI에서 `training/lerobot_gpu` 폴더를 zip으로 업로드합니다.
서버에서 git clone이 가능하다면 repo를 clone한 뒤 이 폴더만 사용해도 됩니다.
