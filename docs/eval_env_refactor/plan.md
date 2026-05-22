# LeRobot 사이클 운영 리팩토링 (record → train → eval)

- **Jira**: S14P31D101-372 / -373 / -374 / -375
- **Branch**: S14P31D101-372-fix-eval_env_validator-001-em
- **Worktree**: /home/gunho/project/2_em
- **Status**: Phase 1 진행 — 372 validator 작성
- **Last update**: 2026-05-22 11:48 Asia/Seoul

## Goal
녹화 → ROI 변환 → HF push → 학습 → 테스트 사이클을 빠르게 돌리도록 운영 단순화. 16개 진입점(record 4 / train 4 / eval 5 / upload 3)을 통합 wrapper로 추상화하고, env 정합성·ROI default·archive 정책을 함께 정리. 카메라 키와 dataset-model 계약은 sacred로 유지.

## Locked decisions
- **카메라 키 이름 변경 금지** — dataset image_features ↔ robot.cameras 키 sync 필수. 변경하면 학습된 모델 못 씀. (`apply_roi_patch.py`, `policy_daemon.py:348-398 validate_arm_side`)
- **HF repo ↔ eval env 1:1 유지** — `embedded/training/lerobot_gpu/README.md:175` 운영 규약. (Codex 검증)
- **`production/` vs root/ 통합 X** — daemon=production / CLI 32=root 책임 분담. (`runtime/policy_daemon.py:101`, `32_run_policy.sh:32`)
- **`_template_cropped/masked_train.env` 보존** — `61_mask_and_train.sh:114` 코드 의존.
- **HF 1 repo + tag 통합은 장기 과제** — 41이 `_ep<N>_` repo명 abort 의존. 인프라 전면 수정 필요. (Codex)
- **기존 182개 ROI 꺼진 eval env는 그대로** — 새 env부터 ROI true 적용. (사용자 결정)
- **`LEROBOT_CAM_MODE`는 sacred** — `apply_roi_patch.py:45-48`이 roi-center / roi-half-left / roi-half-right enum으로 실제 기하 변환 결정. wrapper는 `--arm left/right` → enum 매핑만, 사용자 노출 X. (Codex)

## Open questions
- `--roi`와 `--smooth` 동시 활성 정책: 33_smooth가 env-gated ROI와 같이 켜지는데(`33_run_policy_smooth.sh:828-843`), wrapper에서 둘 다 허용할지 / 명시 거부할지?
- wizard가 새 task 시작 시 어떤 파일 자동 생성해야 하는가? (train env / eval env / dataset prefix)
- 41 fallback 제거 후 신규 dataset 첫 ep 학습 흐름은 어떻게 부트스트랩?

## Phases

### Phase 0 — work-plan 큰 그림 반영 [IN PROGRESS]
- 카메라 키 sacred 가드, 372 우선 결정, wrapper 비전 반영

### Phase 1 — S14P31D101-372 (validator + 41 fallback 제거) [TODO] (SP 3, 2일)
**Codex 권장: wrapper보다 먼저 끝내야 함** — 41 fallback이 잘못된 eval template을 오염시킬 수 있어 wrapper가 그 위에 올라가면 오염 전파.
- `embedded/scripts/lerobot/validate_eval_env.py` — filename ↔ POLICY_REPO_ID ↔ EVAL_DATASET_PREFIX 정합성. 시드 템플릿 패턴 인식 (경고만, error X).
- 184개 env 전수 dry-run → 깨진 파일 보고
- `41_upload_selected.sh` fallback 로직 제거 → fail-fast로 abort

### Phase 2 — S14P31D101-375 (unified pipeline wrapper) [TODO] (SP 5-6, 5-6일)
**신규 발급 예정**. 372 머지 후 시작.
- `./run.sh record/push/train/eval/cycle/wizard <task> <arm> [options]`
- 기존 16개 스크립트는 백엔드로 유지 (내부 호출)
- 추가 verb: `inspect` / `validate` / `review` / `calibrate` / `rest-pose` / `aux-pose` / `daemon` (Codex 권장)
- 카메라 키 / POLICY_REPO_ID 형식 / ROI hook 메커니즘 / HF push naming은 변경 안 함
- `LEROBOT_CAM_MODE` enum은 wrapper 안에 숨김, 사용자 API는 `--arm left/right`

### Phase 3 — S14P31D101-373 (ROI default true 전환) [TODO] (SP 2, 0.5일)
- `eval.env.example`, `eval_TEMPLATE_both.env`, `scaffold_eval_env.py`, `41_upload_selected.sh` 4곳 통일
- 기존 182개 env는 손대지 않음

### Phase 4 — S14P31D101-374 (cleanup + production/root docs) [TODO] (SP 2, 0.5일)
- `_Copy3.env` 류 노트북 잔재 정리
- `embedded/config/lerobot/README.md` 책임 분담 명문화 (daemon=production / CLI=root)
- `_template_cropped/masked_train.env`는 코드 의존이라는 점 명시

총 ~8-9일.

## Next action
1. ~~Jira S14P31D101-375 wrapper 이슈 발급~~ ✅ 완료 (2026-05-22)
2. `embedded/scripts/lerobot/validate_eval_env.py` 골격 작성 → dry-run으로 184개 점검
3. 깨진 파일 + 시드 템플릿 패턴 보고 → 결과 보고 후 사용자 결정 받기

## ML wrapper 흔한 함정 (Codex 경고 — 작업 중 항상 점검)
- `LEROBOT_CAM_MODE` 같은 env fallback이 잘못된 값을 조용히 전파 → eval 시점에야 기하 오류 발견
- train과 eval의 camera path 불일치도 학습은 완료, inference만 깨짐
- epoch repo명과 eval.env의 `POLICY_REPO_ID` 1:1 계약이 깨지면 41이 wrong model을 덮어씀

## References
- [history.md](./history.md)
- Codex 검증 자료: `/home/gunho/project/_cleanup_backup_2026-05-21/codex_inputs/`
  - `structure_efficiency_audit.md` — 184개 구조 비효율 평가
  - `wrapper_plan_review.md` — wrapper 계획 + 카메라 안전성 검증
- Jira: [S14P31D101-372](https://ssafy.atlassian.net/browse/S14P31D101-372) / [-373](https://ssafy.atlassian.net/browse/S14P31D101-373) / [-374](https://ssafy.atlassian.net/browse/S14P31D101-374) / [-375](https://ssafy.atlassian.net/browse/S14P31D101-375)
- 핵심 코드:
  - `embedded/scripts/lerobot/runtime/apply_roi_patch.py` — `LEROBOT_ROI_ENABLE` + `LEROBOT_CAM_MODE` hook
  - `embedded/scripts/lerobot/scaffold_eval_env.py` — 수동 eval env 생성
  - `embedded/training/lerobot_gpu/scripts/41_upload_selected.sh` — 학습 후 자동 eval env + fallback 위험
  - `embedded/scripts/lerobot/32_run_policy.sh` — eval env 소비 (root만)
  - `embedded/scripts/lerobot/runtime/policy_daemon.py` — eval 소비 (production만)
  - 16개 진입점: record 4 (20/23/26/28) / train 4 (30/31/61/62) / eval 5 (32/33_no_wrist/33_roi/33_smooth/34) / upload 3 (27/40/41)
