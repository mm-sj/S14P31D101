# History — eval_env_refactor

## 2026-05-22 12:10 Asia/Seoul
- Jira **S14P31D101-375** 발급 — unified pipeline wrapper (SP 5). Epic: 모방학습. Sprint 47932 추가.
- `embedded/scripts/lerobot/validate_eval_env.py` 신규 작성. filename ↔ POLICY_REPO_ID ↔ EVAL_DATASET_PREFIX 정합성 + 시드 템플릿(WARN) / 통합 profile(PASS) 마커 인식.
- Codex 리뷰 반영: production/ 디렉토리 추가 검사 (daemon 실사용 6개 파일 — policy_daemon.py:99-106). SCAN_DIRS = [root, production/].
- dry-run 결과: **170 files | PASS=166 / WARN=4 / ERROR=0**, exit code 2.
- WARN 4개: 시드 템플릿 zombie (이전 295 머지에서 의도적으로 박은 ep20 → 실제 ep5/15/30/150 가리키는 파일들).
- 후속 PR 항목 (codex 권장, 이번 commit 에 포함 X): shell-source 일관 parse_env, ARM_SIDE↔CAMERA_MODE/AUX_CAMERA cross-check, explicit metadata 마커.
- 41_upload_selected.sh fallback 제거 patch는 **고위험 (공유 런타임, embedded/AGENTS.md 룰)** → 사용자 사전 합의 후 별도 commit.

## 2026-05-22 11:48 Asia/Seoul
- Plan 큰 그림 업데이트. 사용자가 본질을 다시 짚음: "이 구조 자체가 효율적인가" + "녹화→학습→테스트 사이클이 너무 오래 걸려, 16개 진입점이 헷갈림".
- Codex 추가 검증 결과 (`codex_inputs/structure_efficiency_audit.md`, `wrapper_plan_review.md`):
  - 39 unique dataset → 184 eval env (4.7x 누적). 비효율 맞으나 운영(ops) 문제이지 ML 강제 아님.
  - HF Hub 정석: 1 repo per dataset family + ep tag (immutable). branch는 mutable 위험.
  - LeRobot v0.4.4는 `@<rev>` 문법을 코드상 미파싱. `--policy.revision` 없음. eval.env.example의 `@ep20` 주석은 실제 작동 X. → refactor 2-4일.
  - 진짜 분기 dimension: ARM_SIDE/CAMERA_MODE/POLICY_TYPE/AUX_*/LEROBOT_ROI_ENABLE. halfL/halfR/masked는 dataset lineage이지 runtime 분기 아님.
  - 사용자 안전 질문 "카메라 이름 변경이 ROI에 영향?" → Claude 답 partial truth. `LEROBOT_CAM_MODE` enum이 실제 기하 변환 결정. wrapper에 숨겨야 함.
  - dispatch: 33_roi와 33_smooth는 mutually exclusive 아님 (둘 다 켤 수 있음). 61이 30+41 tmux 호출하므로 61 우선.
  - wrapper 누락 verb: inspect/validate/review/calibrate/rest-pose/aux-pose/daemon.
  - 작업량: 4일 → 5-6일 (wizard 포함). 372 wrapper 선행 권장 (fallback 오염 차단).
- 신규 Phase 추가: S14P31D101-375 wrapper (이번 세션 발급 예정).
- 우선순위 재배치: 372 → 375 wrapper → 373 → 374. 총 ~8-9일.
- Locked decisions 추가: 카메라 키 sacred / LEROBOT_CAM_MODE sacred (wrapper에 숨김).

## 2026-05-21 17:54 Asia/Seoul
- Plan created. Goal: 184개 eval env / 51개 train env 운영의 안전성·일관성 강화 + ROI default 전환.
- Branch: S14P31D101-372-fix-eval_env_validator-001-em (em 8f7514b 기반, 2_em 워크트리).
- Source: Codex review session (env_refactor_audit) — Claude 평가의 "통합·삭제" 본능을 Codex가 코드 깊이 읽고 교정. 핵심 발견: (1) eval_buds_left_la1_ep20 같은 파일에서 filename/POLICY_REPO_ID/EVAL_DATASET_PREFIX가 어긋나는 zombie 파일 존재. (2) 41_upload_selected.sh fallback이 임의 template 잡아 ARM_SIDE/CAMERA_MODE 오염 위험.
- Jira 3개 일괄 생성: S14P31D101-372 (validator+fallback, 모방학습, SP 3), -373 (ROI default, 모방학습, SP 2), -374 (cleanup+docs, 환경세팅, SP 2).
- Locked decisions: HF repo ↔ eval env 1:1 유지 / production vs root 통합 X / _template_*는 코드 의존 보존 / 기존 182개 env 손 안 댐.
- Next: validator 스크립트 골격 설계 → 184개 dry-run 점검 → 자동 수정 vs quarantine 정책 결정.
