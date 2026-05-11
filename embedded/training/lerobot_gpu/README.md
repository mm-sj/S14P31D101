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

---

# 운영 흐름 (2026-05-08T19:24+09:00 업데이트)

GPU 서버에서 실험을 반복적으로 돌리는 환경에 맞춰 정리된 현재 운영 흐름입니다.
위쪽 "빠른 시작" 섹션은 LeRobot 자체 사용법이고, 이 섹션은 **이 팀이 실제로 어떻게 굴리는가**를 다룹니다.

## 1. 운영 트래킹

| 항목 | 값 |
|---|---|
| Long-running 브랜치 | `S14P31D101-333-chore-lerobot_gpu-001-em` |
| Umbrella JIRA 티켓 | [S14P31D101-333](https://ssafy.atlassian.net/browse/S14P31D101-333) (parent: `S14P31D101-151` 모방학습) |
| HF org | https://huggingface.co/ssafy-d101 |
| wandb | entity `ssafy-d101`, project `jabis` |
| GPU host | `jupyter07` (jupyterhub) |

이 브랜치/티켓은 머지하지 않고 계속 갱신합니다. 매 실험마다 새 브랜치/티켓 만들지 마세요.
실험 결과는 JIRA-333 댓글에 누적합니다 (run, branch, commit, HF URL, metric).

## 2. Local ↔ GPU push/pull 사이클

```text
[로컬 노트북]
  1. 교시 데이터 수집
  2. dataset → ssafy-d101/<name>  (HF dataset push)
  3. <name>_train.env 작성  (configs/_example_train.env 복사 후 채우기)
  4. git commit + push                                                    │
                                                                          ▼
                                              origin/S14P31D101-333-...
                                                                          │
[GPU 서버 jupyter07]                                                       ▼
  5. git pull --ff-only
  6. bash scripts/10_inspect_dataset.sh configs/<name>_train.env --update
     → camera key, episodes/frames 자동 검증. OK 떠야 진행.
  7. bash scripts/30_train.sh configs/<name>_train.env
  8. bash scripts/41_upload_selected.sh configs/<name>_train.env <ep ...>
     → 원하는 epoch만 HF에 별도 repo로 업로드 + 매칭 eval.env 생성
  9. git commit + push (eval env들)                                       │
                                                                          ▼
                                              origin/S14P31D101-333-...
                                                                          │
[로컬]                                                                     ▼
  10. git pull --ff-only
  11. bash scripts/lerobot/32_run_policy.sh eval_<...>.env
```

## 3. Env 파일 컨벤션

per-dataset 만들 파일:

| 파일 | 만들기 | 용도 |
|---|---|---|
| `configs/<name>_train.env` | **항상** | 학습 설정. inspect/train 양쪽에 그대로 사용. |
| `configs/<name>_smoke.env` | **선택** | LeRobot 버전·학습 코드·아키텍처가 바뀐 경우만. 평소 hyperparam 튜닝엔 불필요. |
| `configs/<name>_inspect.env` | **만들지 마세요** | `train.env`로 대체 (10_inspect_dataset.sh가 같은 변수만 사용). |

### `_train.env` 필수 변수

`configs/_example_train.env`를 참고해 복사 후 수정. 핵심 변수:

| 변수 | 설명 |
|---|---|
| `DATASET_REPO_ID` | HF dataset 위치 |
| `EXPECTED_CAMERA_KEYS` | 학습이 기대하는 카메라 키 (예: `"front wrist_left"`) — inspect가 검증 |
| `STEPS_PER_EPOCH` | **새로 추가**. 1 epoch에 해당하는 step 수. `41_upload_selected.sh`가 epoch ↔ step 매핑에 씀. ≈ ceil(total_frames / TRAIN_BATCH_SIZE) |
| `TRAIN_STEPS` | 보통 `STEPS_PER_EPOCH * <원하는 총 epoch>` |
| `TRAIN_SAVE_FREQ` | 저장 주기 (step). epoch 단위로 떨어지게 잡기 (예: `STEPS_PER_EPOCH * 1` 또는 `* 5`) |
| `POLICY_REPO_ID` | `_ep<N>_` 패턴 필수. 41_upload가 N을 요청 epoch로 치환 |
| `POLICY_PUSH_TO_HUB` | **`false` 권장**. 30_train의 자동 push가 우리 epoch별 repo 컨벤션과 충돌 |

## 4. HuggingFace 업로드 컨벤션

**한 epoch = 한 repo**. revision/branch로 분리하지 않습니다 (32_run_policy.sh가 revision 인자를 안 받기 때문).

```text
ssafy-d101/<dataset>_act_b64_ep5_cs80_as40_lr5e5    ← 5ep 모델
ssafy-d101/<dataset>_act_b64_ep10_cs80_as40_lr5e5   ← 10ep
ssafy-d101/<dataset>_act_b64_ep15_cs80_as40_lr5e5   ← 15ep
ssafy-d101/<dataset>_act_b64_ep20_cs80_as40_lr5e5   ← 20ep
```

매 epoch 다 올리지 말고 보고 싶은 것만 선택 업로드:

```bash
# 가능한 epoch 먼저 확인
bash scripts/41_upload_selected.sh configs/key_left_o1.env --list

# 원하는 epoch만 업로드 (없는 epoch 요청 시 abort)
bash scripts/41_upload_selected.sh configs/key_left_o1.env 5 10 15 20
bash scripts/41_upload_selected.sh configs/key_left_o1.env 9 12 15      # 매칭 안 되면 abort
```

업로드되는 동시에 `embedded/config/lerobot/eval_<repo>.env`가 같은 디렉토리의 기존 eval 템플릿 기반으로 자동 생성됩니다 (POLICY_REPO_ID, EVAL_DATASET_PREFIX만 epoch에 맞춰 치환).

> 주의: 새 dataset 시리즈에는 매칭 eval 템플릿이 없을 수 있음. 이 경우 첫 ep20을 수동으로 한 번 만든 뒤 41_upload_selected를 돌리면 그 이후부터 자동 생성됨.

## 5. Commit / push

GPU 서버에선 `~/.claude/skills/gpu-commit/SKILL.md` 컨벤션 따름:

- 메시지: `[S14P31D101-333] <type>: <한글 제목>` (type: exp/eval/config/docs/chore/fix)
- 항상 `S14P31D101-333-chore-lerobot_gpu-001-em` 브랜치 위에서만 commit
- MR은 사용자 명시 시에만 (기본은 push까지). 머지하지 않고 계속 갱신.
- `Closes <KEY>` 미사용 (umbrella 티켓이라 close 안 함)

## 6. 운영 규칙 (위 "운영 규칙"과의 차이)

기존 README의 "운영 규칙" 중 일부는 갱신됐습니다:

- ~~smoke train이 통과하기 전에는 full train을 돌리지 않습니다~~ → **선택**. 코드/아키텍처 변경 시에만 권장.
- `TRAIN_SAVE_FREQ`는 너무 크게 잡지 않기 (24h timeout 대비) — 유효
- `POLICY_PUSH_TO_HUB=true`로 단일 자동 push하지 말기 — 권장은 **`false` 두고 41_upload_selected로 명시 업로드**
- dataset 업로드는 로봇 PC에서 — 유효
- `40_upload_policy.sh`는 단일 모델 수동 업로드용 (이전 컨벤션). 우리 epoch별 컨벤션엔 `41_upload_selected.sh` 사용.

## 7. 2026-05-10 업데이트 (card_left_o1 한 사이클 완료)

실제 운영 중 발견된 사항을 추가합니다. 즉시 실행 가능한 체크리스트와 함정 정리는
**`embedded/docs/handoff_LeRobot_GPU_학습.md`** 에 별도 정리되어 있습니다 (새 dataset 작업 시 그 문서부터 보세요).

### 7.1 wandb project name 통일 → `jabis`

이전까지 `javis` (오타), `team_em_lerobot`, `jabis`가 혼용되어 wandb run이 세 project에 분산됐습니다.
2026-05-10 커밋 `c07a791`로 `configs/*.env` 18개 + `_example_train.env` 전부 `jabis`로 통일했습니다.
새 env 파일은 `_example_train.env`를 복사하면 `jabis`가 기본값으로 들어갑니다.

### 7.2 41_upload_selected.sh 버그 4종 수정 완료

`41_upload_selected.sh`에서 발견된 버그 (epoch ↔ step 매핑 오류, `--list` 옵션 미동작, eval.env 경로 오류, `_ep<N>_` 치환 실패 케이스) 4종이 수정됐습니다. 수정 커밋 이후 버전 기준으로 동작합니다.

### 7.3 새 dataset 시리즈 — eval 템플릿 수동 선준비 필요

`41_upload_selected.sh`가 `eval_<repo>.env`를 자동 생성할 때 같은 dataset 이름 패턴의 기존 eval 템플릿을 복사합니다.
**dataset 이름이 처음 등장하는 시리즈**는 템플릿이 없어 자동 생성이 실패합니다.
첫 업로드 전에 `embedded/config/lerobot/` 안에 eval 템플릿이 있는지 확인하고, 없으면 ep20 기준으로 수동 생성 후 커밋하세요.

### 7.4 wandb.Api()로 학습 곡선 직접 분석 가능

`~/.netrc`에 `ssafy-d101` wandb credential이 있어 wandb UI를 거치지 않고 Python에서 직접 run 히스토리를 가져올 수 있습니다.
`reference_wandb_api.md` 메모리 파일에 스니펫이 있습니다. milestone epoch 선정 시 활용하세요.
