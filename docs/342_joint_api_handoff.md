# S14P31D101-342 — Joint API 핸드오프 문서

**브랜치**: `S14P31D101-342-joint-api`  
**작성**: 2026-05-13  
**상태**: 계획서 v3 작성 + Codex 검증 완료. 코드 변경 미진행. 학습자(김건호) 협의 대기.

다른 노트북에서 이어가거나 내일 작업 재개할 때 이 문서를 먼저 읽으세요.

---

## 1. 사용자가 원하는 최종 방향

```
양팔 robot (bi_so_follower) 항상 ready ─────────────────
                                                      │
                                                      ▼
                  ┌────────────────────────────────────┐
                  │ 정책 핫스왑 (load_policy socket)   │
                  │                                    │
                  │  ├─ left task: 왼팔 only 모델 swap │
                  │  ├─ right task: 오른팔 only 모델   │
                  │  └─ both task: 양팔 모델           │
                  │                                    │
                  │ swap 시간: 1~3초                   │
                  │ robot 은 재빌드 X                  │
                  └────────────────────────────────────┘
```

**핵심 원칙**:
- 학습 환경(robot config, dataset)은 **학습자(김건호) 영역, 안 건드림**
- 우리는 **inference 데몬 + 핫스왑** 만 손댐
- 정책 체크포인트 + `ds_meta` 만 받으면 robot 무관하게 로드
- worktree 격리 + em 머지 X (양팔 모델 도착 + 학습자 합의까지 보류)

---

## 2. 현재 상황 (출발점)

### 브랜치 상태
- 현재 브랜치: `S14P31D101-342-joint-api`
- working tree clean (계획서만 작성, 코드 변경 미진행)
- worktree 미생성 (`/home/gunho/jabis-342` 안 만듦)

### 직전 작업 (참고용 — 이 브랜치 외)
- `S14P31D101-362-mock-data-gemerator-serperate` 에서 MOCK_MODE 분리 + policy_daemon `_idle_stream_loop` 제거 작업 진행
- 카메라 빨/파 깜빡임 fix 커밋됨 (`7201100`)
- 본 342 브랜치는 별도, 깨끗한 출발점

### 양팔 ACT 모델 일정
- **내일부터 학습자(김건호)가 양팔 ACT 모델 학습/테스트 시작 예정**
- 운영 모델 종류 3가지: 왼팔 only / 오른팔 only / 양팔
- 현재는 left only 모델만 (`buds_left_o1_plus_fix_act_b64_ep20_cs80_as40_lr5e5`)

### 학습자 환경 보호 필요
- 오늘 ACT 가 갑자기 안 돌아 사용자가 하루 종일 디버깅
- 같은 코드 베이스 공유, 같은 머신 (2호기) 공유 가능성
- 학습자 영향 0 보장이 최우선

---

## 3. 사용자 핵심 질문 흐름 (시간순 요약)

1. ACT 모델 호출 위치 확인 → `policy_daemon.py`, `record_with_safety.py` 확정
2. `/api/ps` "누수 의심" CRITICAL 로그 의미 → `LLM_KEEP_ALIVE=-1` (영구 상주) 의도된 동작, 워치독 false-positive
3. 카메라 빨/파 깜빡임 + BE mock 데이터 → 별도 브랜치(362)에서 처리, 본 342 와 분리
4. 텔레메트리 오른팔 전부 0.0° 이상함 → 본 342 의 발단
5. "양팔로 ready 안 된단거?" → `policy_daemon` 한 팔만 잡고 있어서 텔레메트리만 손대도 양팔 안 됨
6. "처음 계획대로 + 머지 안 하면?" → worktree 격리로 학습자 영향 최소화 가능
7. "양팔 로딩 + 어느 모델이든 핫스왑?" → 가능. 1~3초 swap
8. "학습은 알아서, 정책만 로드?" → 가능. lerobot `make_policy(cfg, ds_meta=...)` + `policy.select_action()` 으로 robot 과 정책 분리
9. v3 계획서 작성 + Codex 검증
10. 다른 노트북에서 이어가기 → 본 문서로 핸드오프

---

## 4. 진단 결과 (왜 지금 코드가 안 되나)

### 텔레메트리 오른팔 0.0° 원인
- `policy_daemon.py:587-597` — `SELECTED_SIDE` 한 쪽만 실제 sync_read, 반대편은 0.0 패딩
- 학습된 정책이 left only 라 `policy_daemon` 이 왼팔만 robot 객체로 가짐
- `bus.sync_read` 가 한 팔의 6 모터 + gripper 만 반환

### Gripper 105% 원인
- `policy_daemon.py:585` — raw 그대로 송출
- calibration max 가 풀 오픈 위치보다 보수적으로 잡혀 풀 오픈 시 100% 초과
- FE UI 는 0~100 가정 → 불일치
- **해결**: FE 에서 `Math.max(0, Math.min(100, gripper))` 1줄. ACT action 경로엔 영향 X
- **본 342 스코프 외, 별도 소형 티켓 권장**

---

## 5. 계획서 v3 요약

### 설계 핵심
1. **양팔 robot 항상 ready** — `bi_so_follower` 한 번 빌드 후 평생 유지
2. **정책 핫스왑** — socket 명령 `load_policy <profile>` 으로 모델만 swap (1~3초)
3. **`SELECTED_SIDE=both` 안 씀** — profile 핫스왑으로 우회
4. **`record_loop` 우회** — 직접 inference 루프 작성, `policy.select_action()` 만 호출
5. **슬라이서 자동화** — 정책의 `policy.config.input_features` 보고 양팔 observation 슬라이싱, action 키 보고 sync_write
6. **gripper clamp 분리** — display only, FE 1줄, 별도 소형 티켓
7. **격리** — git worktree + 학습자 보호 룰

### Phase 분해 (v3 시점)
| Phase | 내용 | 시간 |
|-------|------|------|
| 0 | 정찰 (코드 0 수정) | 1시간 |
| 1 | `bi_so_follower` 양팔 robot 빌더 통일 | 1시간 |
| 2 | 정책 슬라이서/매퍼 (record_loop 우회) | 3~4시간 |
| 3 | `load_policy` socket 명령 추가 | 1~2시간 |
| 4 | 회귀 + 통합 검증 | 1~2시간 |
| 5 | gripper clamp (별도 티켓) | 1분 |

---

## 6. Codex 검증 결과 — **HIGH 위험, 6개 차단**

### 즉시 차단 FIX_NEEDED

1. **핫스왑 구조 자체가 없음**
   - `_handle_client` 는 `"run"` 명령만 처리 (`policy_daemon.py:532-543`)
   - `DaemonState.get_runtime()` 은 profile 바뀌면 runtime 전체 재생성 — robot 유지 X (`policy_daemon.py:513-521`)
   - GPU 메모리 해제 로직 없음
   - ACT fastpath 가 `policy._action_queue` 직접 참조 — swap 시 queue reset 필수 (`record_with_safety.py:131-145`)

2. **슬라이서 자동화 단순화 실패**
   - `policy.config.input_features` 는 `{key: PolicyFeature(type, shape)}` 만 줌
   - state/action 의 motor 이름은 별도 메타 (`features["observation.state"]["names"]`)
   - 즉 ds_meta 의 names 필드까지 봐야 매핑 가능

3. **Prefix 불일치 KeyError 위험**
   - `bi_so_follower` observation/action 은 항상 `left_xxx` / `right_xxx` prefix (`bi_so_follower.py:73-94`)
   - 단팔 학습 정책은 **prefix 없는 키** (`shoulder_pan.pos` 등) — warm dataset metadata 확인됨
   - 양팔 robot ↔ 한팔 정책 사이 명시적 prefix bridge 필수

4. **record_loop 우회 비용 과소**
   - `record_loop` 가 제공하던 preprocessor / postprocessor / `policy.reset()` 모두 직접 재구현 필요
   - 우회 시 observation 정규화 / action denormalization 누락 위험

5. **`/tmp/policy_daemon.sock` 학습자 충돌**
   - 데몬 시작 시 unlink → 학습자 데몬 socket 죽음
   - 해결: `POLICY_DAEMON_SOCKET=/tmp/policy_daemon_342.sock` env override

6. **Swap 중 양팔 holding 보장 X**
   - close 는 disconnect 만 수행, holding sync 별도 구현 없음
   - bi_so_follower left/right 순차 disconnect → swap 중 free-floating 가능

### Camera key 불일치 (놓친 위험)
- LeRobot adapter: `front/wrist_left/wrist_right` 기준 (`lerobot_camera_adapter.py:28-33`)
- bimanual 녹화 스크립트: left arm 에 `front/wrist_left`, right arm 에 `wrist` (`28_record_bimanual_task_session.sh:302-320`)
- 양팔 robot 빌더 통일 시 camera key normalization 필요

### 일정 재평가
- Phase 0 1시간 → **부족**. policy_daemon + record_with_safety + lerobot_record + bi_so_follower + camera adapter + HF cache metadata 까지 봐야 함
- Phase 2 3~4시간 → **낙관적**. preprocessor/postprocessor/reset/dataset frame 변환 직접 재구현 부담
- 현실적: **1~2일 작업**

---

## 7. 다음 단계 (결정 대기)

### 옵션 매트릭스

| 옵션 | 설명 | 추천도 |
|------|------|--------|
| **A. v4 로 계속 다듬기** | Codex 6개 fix 반영, 정찰 → 단계별 dry-run 추가. 학습자 협의 없이 진행 | ⚠️ 위험 |
| **B. 학습자(김건호)와 협의 먼저** | 양팔 ACT robot config + ds_meta motor names prefix 확인. 그 위에서 v4 작성 | ✅ **강추** |
| **C. 스코프 대폭 축소** | 오늘은 gripper clamp 1줄(FE)만, 양팔 작업은 학습자 패턴 확정 후 별도 일정 | ✅ 안전 |

### 추천: **B + C**
- **C** 로 오늘 시연 안정성 확보 (gripper clamp FE 1줄, 학습자 영향 0)
- **B** 로 김건호님께 질문 (아래 항목)
- 답 받으면 v4 (또는 v3 수정) 진행

### 김건호님께 물어볼 질문 (Phase 0 정찰 결과 + Codex 검증 기반)

1. 양팔 ACT 학습/평가 시 robot 은 `bi_so_follower` 사용하시나요?
2. 학습 데이터셋의 motor names 이 `left_xxx` / `right_xxx` prefix 부여되어 있나요, 아니면 unprefixed (`shoulder_pan.pos`) 인가요?
3. 양팔 robot config 의 camera key 패턴은? (`front` + `wrist_left` + `wrist_right` 인지, bimanual 스크립트처럼 left arm 에 `front/wrist_left`, right arm 에 `wrist` 인지)
4. 데몬을 양팔 항상 잡고 정책 핫스왑할 계획이 있나, 아니면 정책마다 데몬 재시작?
5. 학습된 정책의 `ds_meta` 어디 저장되고 어떻게 로드하나?

---

## 8. 핸드오프 메모 (다른 노트북 / 내일 작업 시)

### 컨텍스트 복구 한 줄
```
S14P31D101-342 joint-api. v3 계획서 + Codex 검증 HIGH 위험 (6개 차단).
다음: 김건호님께 양팔 robot config (bi_so_follower?) + ds_meta motor names prefix
관행 확인 후 v4. 오늘 안전 작업: FE gripper 100% 클램프 1줄 (별도 티켓).
상세는 docs/342_joint_api_handoff.md 참조.
```

### 작업 환경
- 브랜치: `S14P31D101-342-joint-api`
- worktree: 미생성 (`/home/gunho/jabis-342` 만들 예정이었음)
- 머신 전역 자원 격리 룰 미적용 (Codex 권고: `POLICY_DAEMON_SOCKET` env override 필요)

### 코드 변경 안 함
- `policy_daemon.py` 미수정
- 어떤 파일도 수정 안 됨
- 본 문서만 새로 추가

---

## 9. 참고 파일

| 파일 | 내용 |
|------|------|
| `embedded/scripts/lerobot/runtime/policy_daemon.py:548-620` | `_joint_stream_loop` (현재 한 팔만 sync_read) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py:506-528` | `DaemonState.get_runtime` (profile 바뀌면 runtime 재생성) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py:532-543` | `_handle_client` (현재 `"run"` 명령만) |
| `embedded/scripts/lerobot/runtime/record_with_safety.py:106-145` | ACT fastpath patch + queue 직접 참조 |
| `embedded/.venv/lib/python3.10/site-packages/lerobot/robots/bi_so_follower/bi_so_follower.py:30-158` | 양팔 robot 클래스 |
| `embedded/scripts/lerobot/runtime/28_record_bimanual_task_session.sh:302-337` | bimanual 녹화 스크립트 (양팔 robot config 패턴 참조) |
| `embedded/config/lerobot/eval_buds_left_o1_plus_fix_act_b64_ep20_cs80_as40_lr5e5.env` | 현재 운영 left only 정책 env |

---

## 10. 스코프 외 (이번 티켓 X)

- 학습 환경 / 학습자 데몬 / 학습자 env 파일 — 건드림 X
- gripper 105% — 별도 소형 티켓 (FE display clamp)
- em / master 머지 — 양팔 모델 도착 + 학습자 합의 후
- 별도 telemetry sender 분리 (책무 분리 리팩토링) — 시연 후
