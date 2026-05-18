# LeRobot GPU 학습 — 인수인계 / 핸드오프

마지막 갱신: 2026-05-10 (card_left_o1 한 사이클 완료 후)

새 사람(또는 새 작업 세션)이 새 dataset 학습부터 HF 업로드까지 시행착오 없이 이어받기 위한 문서입니다.
상세 절차의 why는 `embedded/training/lerobot_gpu/README.md`를 참조하세요. 이 파일은 **즉시 실행 가능한 커맨드 + 함정**에 집중합니다.

---

## 새 dataset 체크리스트 (6단계 핵심 흐름)

> 세부 설명은 `embedded/training/lerobot_gpu/README.md` §2–§5 참조. 여기서는 순서와 함정 포인트만 제시.

```
[ ] 0. CUDA 충돌 확인 (GPU 서버 공유 환경)
      nvidia-smi  →  Device 0 또는 1 중 비어있는 쪽 선택
      → CUDA_VISIBLE_DEVICES_VALUE=<선택한 번호>  (configs/_example_train.env 복사 후)

[ ] 1. Env 파일 준비 (로컬)
      cp configs/_example_train.env configs/<name>.env
      → DATASET_REPO_ID, EXPECTED_CAMERA_KEYS, STEPS_PER_EPOCH, TRAIN_STEPS,
         TRAIN_SAVE_FREQ, POLICY_REPO_ID (반드시 _ep<N>_ 포함), WANDB_PROJECT=jabis
      → POLICY_PUSH_TO_HUB=false  ← 반드시 false (§함정 2 참조)
      git commit + push

[ ] 2. GPU에서 dataset 점검
      git pull --ff-only
      bash scripts/00_check_env.sh
      bash scripts/10_inspect_dataset.sh configs/<name>.env --update
      → FAIL 뜨면 EXPECTED_CAMERA_KEYS 불일치. dataset 실제 키 확인 후 env 수정.

[ ] 3. 학습
      bash scripts/30_train.sh configs/<name>.env
      # 재개가 필요하면 (세션 끊김 등):
      bash scripts/31_resume_train.sh configs/<name>.env

[ ] 4. 학습 곡선 분석 → milestone epoch 선정
      # wandb UI 또는 Python API로 확인 (~/.netrc에 ssafy-d101 credential 있음):
      python3 - <<'PY'
      import wandb
      api = wandb.Api()
      # display_name 정확히 일치가 가장 안전. 없으면 regex로:
      runs = api.runs("ssafy-d101/jabis", filters={"display_name": "<TRAIN_JOB_NAME 값>"})
      run = sorted(runs, key=lambda r: r.created_at, reverse=True)[0]  # 최신 run
      hist = list(run.scan_history(keys=["_step","train/loss","train/l1_loss","train/grad_norm"]))
      # 5ep 단위로 샘플:
      SPE = <STEPS_PER_EPOCH 값>
      for ep in [5, 10, 15, 20, 30, 40, 50, 60]:
          h = min(hist, key=lambda x: abs(x["_step"]-ep*SPE))
          print(f"ep{ep:>3} step{h['_step']:>6}  loss={h['train/loss']:.5f}")
      PY

      # milestone 선정 가이드:
      # - 5ep당 loss 개선 < 5%면 그 시점이 수렴 후보
      # - 보통 5개 milestone (20/30/40/50/60 등) 골라 업로드 후 실로봇 평가
      # - val/eval loss 없는 한계 — 학습 후 실제 32_run_policy로 비교가 진실의 source

[ ] 5. 선택 epoch HF 업로드 + eval.env 자동 생성
      # cwd: embedded/training/lerobot_gpu/
      # (a) 가능한 epoch 목록 확인:
      bash scripts/41_upload_selected.sh configs/<name>.env --list
      # (b) 새 시리즈면 시드 eval 먼저 만들어 commit (§함정 4):
      ls ../../config/lerobot/eval_*<dataset_short>* 2>/dev/null \
        || echo "→ 시드 eval 수동 생성 필요"
      # (c) 원하는 epoch만 업로드 → ../../config/lerobot/eval_<repo>.env 자동 생성:
      bash scripts/41_upload_selected.sh configs/<name>.env 20 30 40 50 60

[ ] 6. 커밋 + 푸시 (eval.env들 포함)
      # repo 루트로 이동해서 git 작업 (cwd 헷갈림 방지):
      cd ~/S14P31D101
      git add embedded/training/lerobot_gpu/configs/<name>.env \
              embedded/config/lerobot/eval_*<dataset>*.env
      git commit -m "[S14P31D101-333] exp: <name> ep<N>/<M> HF 업로드 + eval env"
      git push origin S14P31D101-333-chore-lerobot_gpu-001-em
      # 브랜치 고정: S14P31D101-333-chore-lerobot_gpu-001-em (다른 브랜치 쓰지 말 것)
      # MR은 사용자가 명시할 때만 (gpu-commit skill 컨벤션)
```

---

## 함정 목록 (2026-05-10 card_left_o1 사이클에서 발견, 전부 수정 완료)

### 함정 1 — wandb project name 분산

`WANDB_PROJECT`는 반드시 `jabis`. 이전에 `javis` (오타), `team_em_lerobot` 등이 섞였던 이력이 있음.
`_example_train.env`에 `jabis`가 기본값으로 이미 박혀있으므로 복사하면 자동 반영됨.
확인: `grep WANDB_PROJECT configs/<name>.env` 결과가 `jabis`인지 체크.

### 함정 2 — POLICY_PUSH_TO_HUB=true 위험

`30_train.sh`에서 `POLICY_PUSH_TO_HUB=true`로 두면 학습 완료 시 "마지막 모델"을 `POLICY_REPO_ID` 이름 그대로 push함. 이 이름에 `_ep20_`처럼 특정 epoch가 박혀있으면 실제 학습된 epoch와 맞지 않을 수 있고, 41_upload_selected와 충돌.
**항상 `POLICY_PUSH_TO_HUB=false`로 두고 `41_upload_selected.sh`로만 업로드할 것.**

### 함정 3 — 41_upload_selected.sh의 `_ep<N>_` 치환 패턴 (컨벤션)

`POLICY_REPO_ID`에 `_ep<숫자>_` 패턴이 없으면 41_upload_selected.sh가 epoch별 repo 이름을 생성하지 못하고 즉시 abort.
- 올바른 예: `ssafy-d101/card_left_o1_act_b64_ep20_cs80_as40_lr5e5` (`_ep20_` 포함)
- 잘못된 예: `ssafy-d101/card_left_o1_act_b64_cs80_as40_lr5e5` (`_ep_` 없음)

env 작성 시 `_example_train.env`의 패턴 그대로 따라가면 자동 충족 (POLICY_REPO_ID 줄에 `_ep20_` 박혀있음). 41_upload는 이 `_ep20_`을 호출 시 지정한 epoch 번호로 치환해 epoch별 repo를 만듦.

### 함정 4 — 새 dataset 시리즈 eval 템플릿 부재

`41_upload_selected.sh`가 `eval_<repo>.env`를 자동 생성할 때, 같은 dataset 시리즈의 **기존 eval 템플릿**을 참조함.
**새 시리즈(dataset 이름이 처음 등장)면 템플릿이 없어 자동 생성이 실패**하거나 빈 파일이 남음.

대응: 첫 업로드 전에 `embedded/config/lerobot/` 안에 해당 dataset 이름 패턴의 eval.env가 있는지 확인.
없으면 ep20 기준 eval.env를 수동으로 먼저 만들고 git commit 후 41_upload_selected 실행.

```bash
ls embedded/config/lerobot/eval_*<dataset_short>* 2>/dev/null || echo "템플릿 없음 — 수동 생성 필요"
```

### 함정 5 — GPU 서버 다중 사용자 충돌

같은 `j-k14d101` 계정을 팀원이 함께 쓸 경우:
- `nvidia-smi`로 Device 사용 현황 확인 후 `CUDA_VISIBLE_DEVICES_VALUE` 설정
- `TRAIN_OUTPUT_DIR` 이름이 겹치면 LeRobot이 overwrite 거부 → `outputs/` 디렉토리명을 명확히 구분
- 학습 전 팀 메신저로 GPU 점유 여부 확인 (Device 0: 기본 사용자, Device 1: 여분)

---

## ⚠️ epoch 개념 (먼저 읽기)

`lerobot-train`은 **step 기반**입니다. `--epochs` 인자가 없고 `--steps=N`만 받음. "epoch"은 사람이 프레임 수로 환산한 **가상 단위**예요.

- `STEPS_PER_EPOCH = ceil(total_frames / TRAIN_BATCH_SIZE)` ← env 작성 시 사람이 직접 계산해서 박음
- `TRAIN_STEPS = STEPS_PER_EPOCH × 원하는 epoch` ← env에서 곱해서 박음
- `TRAIN_SAVE_FREQ`는 `STEPS_PER_EPOCH`의 배수로 설정 (epoch 경계에 저장 떨어지게)
- `30_train.sh`는 `STEPS_PER_EPOCH`을 **읽지 않음**. `41_upload_selected.sh`만 사용 — 저장된 step 체크포인트를 `step / STEPS_PER_EPOCH`으로 epoch 번호 역매핑.

따라서 dataset 프레임 수 / batch가 바뀌면 `STEPS_PER_EPOCH`을 다시 계산해서 env에 반영해야 epoch ↔ step 매핑이 맞습니다.

---

## 핵심 변수 빠른 참조

| 변수 | 설명 | 주의 |
|---|---|---|
| `STEPS_PER_EPOCH` | ≈ ceil(total_frames / batch_size) | `41_upload_selected.sh`가 이 값으로 epoch ↔ step 매핑 |
| `TRAIN_SAVE_FREQ` | epoch 단위로 떨어지게 | `STEPS_PER_EPOCH`의 배수로 설정 |
| `POLICY_REPO_ID` | `_ep<N>_` 반드시 포함 | 없으면 41_upload abort |
| `POLICY_PUSH_TO_HUB` | 항상 `false` | 41_upload_selected로만 업로드 |
| `WANDB_PROJECT` | `jabis` | 오타/다른 값 절대 금지 |
| `CUDA_VISIBLE_DEVICES_VALUE` | `0` 또는 `1` | 팀과 조율 후 설정 |

---

## 운영 트래킹 요약

| 항목 | 값 |
|---|---|
| 브랜치 | `S14P31D101-333-chore-lerobot_gpu-001-em` |
| JIRA | S14P31D101-333 (umbrella, 머지 안 함, close 안 함) |
| 커밋 형식 | `[S14P31D101-333] <type>: <한글>` |
| HF org | `ssafy-d101` |
| wandb | entity `ssafy-d101`, project `jabis` |
| GPU host | `jupyter07` (jupyterhub) |

실험 결과는 JIRA-333 댓글에 누적: run name, commit hash, HF URL, 선정 epoch, metric.

---

## 관련 문서

- `embedded/training/lerobot_gpu/README.md` — 운영 흐름 상세 (§1 트래킹, §2 push/pull 사이클, §3 env 컨벤션, §4 HF 업로드 컨벤션, §5 commit/push, §7 변경 이력)
- `embedded/training/lerobot_gpu/configs/_example_train.env` — 학습 env 템플릿 (복사용 source)
- `embedded/docs/15_HuggingFace_업로드_다운로드.md` — HF 인증/업로드 일반
- `embedded/docs/17_LeRobot_GPU_학습_로그_가이드.md` — wandb/로그 해석 가이드
- `embedded/docs/handoff_STT_TTS_파이프라인.md` — 다른 모듈 핸드오프 (포맷 참고용)
