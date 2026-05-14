# S14P31D101-342 — Joint API 핸드오프 문서

**브랜치**: `S14P31D101-342-joint-api`  
**작성**: 2026-05-13 / **v4 갱신**: 2026-05-14 / **v4.2 갱신**: 2026-05-14 (Codex 2차 리뷰 반영)  
**상태**: v4.2 plan 확정 — Codex GO (worktree 격리 전제). 양팔 모델 도착 + real metadata 정합성 테스트 통과 후 머지. 학습자 협의 = HF repo URL 1개만.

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

## 6. Codex 검증 결과 — **HIGH 위험, 6개 차단** (Phase 0 정찰로 모두 실제 코드 확정)

### 즉시 차단 FIX_NEEDED

1. **핫스왑 구조 자체가 없음** — ✅ 확정
   - `_handle_client` 는 `"run"` 명령만 처리 (`policy_daemon.py:536-543`)
     - `if request.get("action") != "run":` → 그 외 모든 action 은 `"unsupported action"` 으로 차단
   - `DaemonState.get_runtime()` 은 profile 바뀌면 `self.runtime.close()` 호출 후 `PolicyRuntime` 통째로 재생성 (`policy_daemon.py:513-522`)
     - `PolicyRuntime.__init__` 안에서 `make_robot_from_config` 까지 다시 호출 → robot 빌더가 매번 새로 동작
   - `PolicyRuntime.close()` 는 `robot.disconnect()` 만 호출 (`policy_daemon.py:341-344`)
     - `torch.cuda.empty_cache()` 없음, `policy.reset()` 없음
   - ACT fastpath 가 `policy._action_queue` 직접 참조 (`record_with_safety.py:131-145`)
     - swap 시 queue reset 안 하면 직전 정책 action 이 다음 정책에 흘러들어감

2. **슬라이서 자동화 단순화 실패** — ✅ 확정
   - `policy.config.input_features` 는 `{key: PolicyFeature(type, shape)}` 만 줌
   - state/action 의 motor **이름** 은 별도 메타 — `dataset.meta.features["observation.state"]["names"]`
   - 즉 v3 계획서 §2 "정책 슬라이서/매퍼" 는 `ds_meta` 의 `names` 필드까지 봐야 함

3. **Prefix 불일치 KeyError 위험** — ✅ 확정
   - `bi_so_follower._motors_ft` 는 `left_xxx` / `right_xxx` prefix 부여 (`bi_so_follower.py:73-76`)
   - `bi_so_follower.send_action` 은 `left_` / `right_` prefix 떼고 자식 arm 에 forward (`bi_so_follower.py:138-153`)
   - 단팔 학습 정책 dataset meta 의 motor names 가 **prefix 없는 키** (`shoulder_pan.pos` 등) 이면
     양팔 robot 의 `get_observation()` 반환 (`left_xxx/right_xxx`) ↔ 정책 입력 features 사이 명시적 prefix bridge 필수
   - **김건호님 확인 필요 항목** (§7 질문 2)

4. **record_loop 우회 비용 과소** — ✅ 확정
   - 현재 `PolicyRuntime.run` 은 `lerobot_record.record_loop` 를 직접 호출 (`policy_daemon.py:468-484`)
   - `record_loop` 안에서 preprocessor / postprocessor / `policy.reset()` / 30Hz timing / dataset frame append 까지 수행
   - 우회 시 모두 재구현 필요 → observation 정규화 / action denormalization 누락 시 immediate KeyError 또는 silent 잘못된 action

5. **`/tmp/policy_daemon.sock` 학습자 충돌** — ✅ 확정 (2군데 하드코딩)
   - `policy_daemon.py:26` — `SOCKET_PATH = Path("/tmp/policy_daemon.sock")` 하드코딩
   - `network/server.py:22` — `POLICY_DAEMON_SOCKET = Path("/tmp/policy_daemon.sock")` 하드코딩 (같은 경로 별도 정의)
   - 데몬 시작 시 `SOCKET_PATH.unlink()` (`policy_daemon.py:689-690`) → 학습자 데몬 죽임
   - 해결: 환경변수 `POLICY_DAEMON_SOCKET` 도입 + **두 파일 동시** override

6. **Swap 중 양팔 holding 보장 X** — ✅ 확정
   - `bi_so_follower.disconnect()` 는 left/right 순차 disconnect (`bi_so_follower.py:156-158`)
   - 각 `so_follower.disconnect()` 는 `bus.disconnect(disable_torque_on_disconnect)` 호출 (`so_follower.py:225-226`)
   - 기본 `disable_torque_on_disconnect=True` → torque drop → free-floating
   - **swap 은 robot disconnect 없이 policy 객체만 교체해야 함** (양팔 robot ready 원칙 정합)

### Camera key 불일치 (Codex 가 놓친 7번째 위험) — ✅ 확정

| 위치 | 카메라 키 |
|------|----------|
| `lerobot_camera_adapter.py:28-33` (`LEROBOT_TO_DAEMON_ID`) | `front` / `wrist_left` / `wrist_right` (단팔 robot 가정) |
| `policy_daemon.py:155-188` (`_build_robot_cameras`) | `front` + `wrist_left` + `wrist_right` (단일 robot.cameras flat) |
| `28_record_bimanual_task_session.sh:295-306` | left arm 에 `front`+`wrist`, right arm 에 `wrist` (per-arm nested) |
| `bi_so_follower._cameras_ft` (`bi_so_follower.py:78-86`) | left_arm 카메라 키에 `left_` prefix, right_arm 카메라 키에 `right_` prefix |

→ 양팔 robot 빌더 통일 시 `bi_so_follower` 가 `left_front`/`left_wrist`/`right_wrist` 노출.
   adapter 의 `LEROBOT_TO_DAEMON_ID` 매핑 키도 prefixed 형태 확장 필요.

### 추가 발견 (정찰 중)

- **현재 default profile** 은 `desk_clear_left` (`policy_daemon.py:676`) — 핸드오프 §2 "현재 운영 left only" 가 `buds_left_o1_plus_fix_act_b64_ep20_cs80_as40_lr5e5` 라고 적힌 건 옛 정보. 다른 노트북에서 봐도 헷갈리지 말 것.
- **bimanual eval env 파일 0개** — `embedded/config/lerobot/eval_*.env` 전부 단팔 left/right. 양팔 정책 도착 시 `eval_<task>_both.env` 신규 추가 필요.
- **eval_desk_clear_left.env** 가 base, `_a1_act_b96_ep*_cs80_as40_lr75e6.env` variant 11개 존재 — 학습자가 시연 직전까지 epoch 다양화 작업 중일 가능성. 학습자 영역 건드림 금지.

### 일정 재평가 (v4)

| Phase | v3 | v4 (정찰 후) | 비고 |
|-------|----|----|------|
| 0 정찰 | 1h | **DONE** | 본 v4 작성으로 종료 |
| 1 양팔 robot 빌더 통일 | 1h | **2~3h** | camera key normalization + per-arm calibration 로드 검증 |
| 2 슬라이서 + record_loop 우회 | 3~4h | **6~8h** | ds_meta `names` 매핑 + preprocessor/postprocessor/reset 재구현 |
| 3 `load_policy` socket | 1~2h | **3h** | policy 핸들 교체 + queue reset + cuda.empty_cache + socket path env |
| 4 회귀 + 통합 | 1~2h | **3~4h** | swap 중 holding 유지 검증 + 학습자 데몬 격리 검증 |
| 5 FE gripper clamp | 1min | 1min | **별도 소형 티켓 권장** |

현실 견적: **2일 풀타임 작업** (v3 1~2일 → v4 2일).

---

## 7. 다음 단계 — v4 결정

### 옵션 매트릭스

| 옵션 | 설명 | 추천도 |
|------|------|--------|
| **A. v4 단독 진행** | Codex 6개 fix 반영, 학습자 협의 없이 가설 기반 구현 | ⚠️ KeyError 위험 (§6-3 prefix) |
| **B. 학습자(김건호)와 협의 먼저** | 양팔 ACT robot config + ds_meta motor names prefix 확인 후 v4 코드 진행 | ✅ **강추** |
| **C. 스코프 대폭 축소 (병행)** | FE gripper clamp 1줄만 즉시. 양팔 작업은 B 답 후 별도 일정 | ✅ 안전 (학습자 영향 0) |

### 권고: **B + C 병행**

- **C (지금 가능)**: 별도 소형 티켓으로 FE gripper 100% 클램프 1줄. 본 342 머지/배포 영향 없음.
- **B (학습자 답 대기)**: 아래 5개 질문 확인. 답 받으면 §6 의 Fix #2 / #3 / #7 가 단단해짐.

### 김건호님께 물어볼 질문 (Phase 0 정찰 검증 결과 기반)

1. **양팔 ACT 평가 시 robot 종류**: `bi_so_follower` 그대로 가시나요, 아니면 별도 robot 클래스 만드시나요?
2. **dataset motor names prefix**: 양팔 dataset 의 `observation.state.names` 가 `left_shoulder_pan.pos` 식의 prefixed 인가요, 아니면 `shoulder_pan.pos` unprefixed 인가요?
   - 이게 prefix bridge 필요 여부의 핵심 (§6-3)
3. **camera key 패턴**: `bi_so_follower._cameras_ft` 가 `left_front/left_wrist/right_wrist` 로 노출되는데, 학습 dataset 의 camera key 와 일치하나요?
   - 28_record_bimanual 패턴(left arm 에 front+wrist, right arm 에 wrist) 그대로면 일치 (§6-7)
4. **데몬 운영 방식 합의**: 양팔 robot 항상 잡고 정책만 swap (1~3초 핫스왑) vs 정책마다 데몬 재시작 — 어느 쪽 선호?
   - 1안이면 본 342 진행. 2안이면 본 342 스코프 대폭 축소 (env 토글 추가 정도)
5. **단팔 정책 양팔 robot 위에서 실행 의도**: 단팔 only 정책 평가 시에도 양팔 robot 빌더 위에서 돌릴 계획? 아니면 단팔 정책은 단팔 robot 로 평가?
   - 1안이면 §6-3 prefix bridge 필수
   - 2안이면 핫스왑 시 robot 도 함께 교체 → 양팔 항상 ready 원칙 포기

### 김건호님 답 대기 중 안전 작업 (코드 0 변경 보장)

- ✅ Phase 0 정찰 (본 v4 작성으로 완료)
- ✅ §6 6+1 위험 확정 문서화
- ⏳ 별도 티켓: FE gripper clamp 1줄 — 본 342 브랜치 외부
- ⏳ 별도 티켓: `POLICY_DAEMON_SOCKET` env 도입 (소형) — 학습자 데몬 격리 용도, 본 342 머지 전 선행 가능

---

## 8. 핸드오프 메모 (다른 노트북 / 내일 작업 시)

### 컨텍스트 복구 한 줄 (v4)
```
S14P31D101-342 joint-api. v4 = Phase 0 정찰 완료, Codex HIGH 위험 6개 + camera
key 1개 모두 실제 코드로 확정. 추천 B+C 병행: B = 김건호님께 §7 질문 5개,
C = FE gripper clamp 별도 소형 티켓. 본 342 코드 변경 0건 유지.
상세 docs/342_joint_api_handoff.md §6/§7.
```

### 작업 환경
- 브랜치: `S14P31D101-342-joint-api` (현재 working tree clean)
- worktree: 미생성 (`/home/gunho/jabis-342` 만들 예정이었음)
- 머신 전역 자원 격리 룰 미적용 — 본 342 의 첫 코드 변경 시 `POLICY_DAEMON_SOCKET` env 도입 필수 (§6-5)

### 코드 변경 안 함 (v4 시점)
- `policy_daemon.py` 미수정
- `network/server.py` 미수정
- `bi_so_follower.py` 미수정 (어차피 .venv 안 — 직접 수정 금지)
- 본 문서(`docs/342_joint_api_handoff.md`)만 v4 갱신

---

## 9. 참고 파일 (Phase 0 정찰로 라인 번호 갱신)

| 파일 | 라인 | 내용 |
|------|----|------|
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 26 | `SOCKET_PATH` 하드코딩 (§6-5) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 155-188 | `_build_robot_cameras` — single-robot 카메라 키 (§6-7) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 275-339 | `PolicyRuntime.__init__` — robot/policy/processor 동시 초기화 |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 341-344 | `PolicyRuntime.close` — disconnect 만 (GPU cache 미해제, §6-1) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 455-503 | `PolicyRuntime.run` — `record_loop` 직접 호출 (§6-4) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 513-522 | `DaemonState.get_runtime` — profile 변경 시 통째 재생성 (§6-1) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 532-551 | `_handle_client` — `"run"` action 만 (§6-1) |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 593-669 | `_joint_stream_loop` — 한 팔만 sync_read + 반대편 0.0 패딩 |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 676 | default profile = `desk_clear_left` |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 689-691 | unlink + bind (§6-5 학습자 충돌 지점) |
| `embedded/scripts/lerobot/runtime/record_with_safety.py` | 106-162 | `apply_act_queue_fastpath_patch` — `policy._action_queue` 직접 참조 (§6-1) |
| `embedded/network/server.py` | 22 | `POLICY_DAEMON_SOCKET` 별도 하드코딩 (§6-5 동시 override 대상) |
| `embedded/.venv/.../bi_so_follower/bi_so_follower.py` | 38-66 | `__init__` — left/right config 분리 + cameras flat merge |
| `embedded/.venv/.../bi_so_follower/bi_so_follower.py` | 68-95 | `_motors_ft` / `_cameras_ft` — `left_/right_` prefix 부여 (§6-3, §6-7) |
| `embedded/.venv/.../bi_so_follower/bi_so_follower.py` | 122-153 | `get_observation` / `send_action` — prefix 부여/제거 (§6-3) |
| `embedded/.venv/.../bi_so_follower/bi_so_follower.py` | 155-158 | `disconnect` — left/right 순차 (§6-6 free-floating) |
| `embedded/.venv/.../so_follower/so_follower.py` | 225-226 | `bus.disconnect(disable_torque_on_disconnect)` (§6-6 torque drop) |
| `embedded/scripts/lerobot/28_record_bimanual_task_session.sh` | 292-307 | per-arm `front+wrist` / `wrist` 카메라 build (§6-7) |
| `embedded/vision/lerobot_camera_adapter.py` | 28-33 | `LEROBOT_TO_DAEMON_ID` — `front/wrist_left/wrist_right` (§6-7) |
| `embedded/config/lerobot/eval_desk_clear_left.env` | — | 현재 운영 default profile env (`buds_left_*` 아님) |

---

## 13. Codex 2차 리뷰 (v4.1 → v4.2, 2026-05-14)

v4 plan 에 대한 Codex 첫 리뷰에서 BLOCKER 2 + RISK 3 차단 사유 지적. 박소연이 v4.1 로 5개 수정 → Codex 2차 리뷰 → **GO with guardrails** + 4개 추가 보강 → v4.2 확정.

### 1차 리뷰 BLOCKER/RISK 5개 → v4.1 fix (모두 cover)

| # | 이전 지적 | v4.1 fix | 2차 판정 |
|---|----------|---------|---------|
| Q1 | inference_loop 가 record_loop 책무 누락 | `policy/pre/post.reset()` + `build_dataset_frame` 사용 | ✅ Fully covered |
| Q2 | swap 시 dataset_features 불일치 | swap 마다 features 재계산 | ⚠️ 순서 명시 필요 → 4개 보강 #1 |
| Q3 | ARM_SIDE heuristic 위험 | `observation.state.names` exact match | ✅ Fully covered |
| Q4 | `_action_queue.clear()` 만으론 부족 | `new_policy.reset()` 으로 temporal_ensembler 통합 | ✅ Fully covered |
| Q5 | `.bus.sync_read` 직접 = lerobot 내부 API | `get_observation()` | ⚠️ FPS risk → 4개 보강 #3 |

### 2차 리뷰 추가 보강 4개 → v4.2

| # | 보강 | 위치 |
|---|------|------|
| 1 | `swap_policy` 단계 순서 명시 (make_policy 호출은 ds_meta 빌드 **후**) | implementation_plan §5 |
| 2 | `_build_dataset_features(robot, policy_cfg, arm_side)` — bridge-facing schema 생성 | implementation_plan §3 |
| 3 | 텔레메트리는 `get_observation()` ❌ (카메라 read 부담 20Hz × 3cams) → 로컬 telemetry adapter 로 `.bus.sync_read` 캡슐화 | implementation_plan §6 |
| 4 | "김건호 협의 0" 표현 약화 → "schema 3종 명시 + fail-fast" 가 정확 | implementation_plan §11 + handoff §11 |

### Codex 최종 판정

| 항목 | 판정 |
|------|------|
| 구현 시작 | ✅ **GO** (worktree 격리 안에서) |
| em / master 머지 | ⛔ NO-GO until real single-arm + real dual-arm policy 정합성 테스트 통과 |
| 일정 (2~2.5일) | 코드는 plausible, HW 검증 포함 시 tight |
| 김건호 협의 0 | ❌ "협의 0" 너무 강함. "schema 3종 안에서 자유 + fail-fast" 가 정확 |

상세 v4.2 변경: `docs/342_joint_api_implementation_plan.md` §2/§3/§5/§6 + 부록 A/D.

---

## 10. 스코프 외 (이번 티켓 X)

- 학습 환경 / 학습자 데몬 / 학습자 env 파일 — 건드림 X
- gripper 105% — 별도 소형 티켓 (FE display clamp)
- em / master 머지 — 양팔 모델 도착 + 학습자 합의 후
- 별도 telemetry sender 분리 (책무 분리 리팩토링) — 시연 후

---

## 11. v4 최종 결정 매트릭스 (2026-05-14)

§7의 5개 질문 박소연 자체 결정으로 완료. 김건호 ↔ 박소연 인터페이스:
- **HF repo URL 1개** (학습 완료 후 슬랙 1줄)
- **+ 암묵적 schema 계약**: 모델이 left/right/both 3종 schema 중 하나 따름
- **schema 어긋남 = daemon `validate_arm_side` fail-fast** (silent 사고 X, 부팅 거부)

→ "협의 0" 이 아니라 "**3종 schema 안에서 자유 + 검증으로 강제**" 가 정확 (Codex 2차 리뷰 반영, §13).

| # | 질문 | 결정 | 의의 |
|---|------|------|------|
| Q1 | 양팔 robot 클래스 | **`bi_so_follower` 그대로** | 별도 클래스 안 만듦. 28_record_bimanual 패턴 일관 |
| Q2 | 단팔 정책 운영 방식 | **양팔 robot 위에서 hot-swap** | 양팔 robot 항상 ready 원칙 확정 → bridge 필수 (§6-3) |
| Q3-a | 기존 단팔 env 변경 | **불필요** | 42/42 파일 이미 `ARM_SIDE=left\|right` 명시 (grep 확인됨) |
| Q3-b | 단팔 정책 inference 중 반대편 팔 | **현재 위치 hold** | 가장 안전. bridge 가 last measured position 으로 채워서 send_action |
| Q4 | 양팔 정책 ARM_SIDE 값 | **`ARM_SIDE=both`** | 기존 left/right 와 짝 맞음 |
| Q5 | env 작성 분업 | **scaffold 스크립트로 박소연 단독** | `scaffold_eval_env.py` 가 HF policy config 에서 ARM_SIDE/CAMERA_MODE 자동 추출 |

### Bridge 동작 사양 (Q1+Q2+Q3-b 결정 기반)

```
bridge.process_observation(obs):
    if ARM_SIDE == "both":
        return obs  # passthrough
    elif ARM_SIDE == "left":
        # bi_so_follower 가 "left_xxx" / "left_front" / "left_wrist" 로 줌
        return {strip_prefix("left_", k): v for k, v in obs.items() if k.startswith("left_")}
        # 카메라 키도 함께 rename: left_front → front, left_wrist → wrist_left (정책 학습 키와 일치)
    elif ARM_SIDE == "right":
        return {strip_prefix("right_", k): v for k, v in obs.items() if k.startswith("right_")}
        # right_wrist → wrist_right

bridge.process_action(action, last_robot_state):
    if ARM_SIDE == "both":
        return action  # passthrough
    elif ARM_SIDE == "left":
        result = {f"left_{k}": v for k, v in action.items()}
        # 반대편 팔: 직전 측정값 그대로 (= 현재 위치 hold)
        result.update({k: v for k, v in last_robot_state.items() if k.startswith("right_")})
        return result
    elif ARM_SIDE == "right":
        # 좌우 대칭
        ...
```

### 자동 생성 검증 — 실제 HF repo 로 검증 완료

박소연이 `ssafy-d101/mouse_right_o1_act_b96_ep30_cs80_as40_lr75e6` 의 `config.json` 실제로 받아보고 확인:
- `observation.state.shape=[6]` → 단팔 자동 감지
- `observation.images.wrist_right` 만 있고 `wrist_left` 없음 → `ARM_SIDE=right` 자동 감지
- `CAMERA_MODE=front_wrist_right`, `AUX_CAMERA_ARM_ENABLE=false` 자동 도출

→ scaffold 로직 검증 완료. 양팔 정책도 동일 방식 (state_dim=12 + 카메라 prefix → ARM_SIDE=both).

---

## 12. v4 Phase 분해 (실제 작업 시 따라갈 순서)

worktree (`/home/gunho/jabis-342`) 만든 후 진행. 각 phase 끝마다 commit.

### Phase 1 — `POLICY_DAEMON_SOCKET` env 도입 (소형, 선행 가능)
- `policy_daemon.py:26` SOCKET_PATH 를 env override 가능하게
- `network/server.py:22` 동일 변경
- 본 342 머지 전에라도 학습자 격리 효과 즉시. 별 티켓 권장.

### Phase 2 — `scaffold_eval_env.py` 작성 + `eval_TEMPLATE_both.env` 1회 작성
- HF config.json 만 받아서 ARM_SIDE/CAMERA_MODE 자동 추출
- 기존 `eval_card_left_*.env` 형식 그대로 출력
- 단독으로 test 가능 (이미 있는 `mouse_right_o1_*` 정책으로 dry-run)

### Phase 3 — `bi_so_follower` 운영 어댑터 + camera key normalization
- `_build_robot_cameras` 양팔용 분기 (front + wrist_left + wrist_right → bi_so_follower 가 자동 prefix 적용)
- `LEROBOT_TO_DAEMON_ID` 매핑 확장 (prefixed 키 추가)
- 결과: daemon 이 ARM_SIDE 와 상관없이 항상 bi_so_follower 빌드 가능

### Phase 4 — Bridge 레이어 + record_loop 우회
- `bridge.py` 신규 (§11 사양)
- `PolicyRuntime.run` 의 record_loop 호출을 직접 inference 루프로 교체
- preprocessor/postprocessor/policy.reset/dataset frame 변환 모두 재구현
- 가장 큰 작업. dry-run 으로 단팔 정책 회귀 먼저.

### Phase 5 — `load_policy` socket 명령 + validate_arm_side
- `_handle_client` 에 `"load_policy"` action 추가
- 핫스왑 시 `policy._action_queue.clear()` + `torch.cuda.empty_cache()`
- `validate_arm_side()` 함수 (§6-2 추가 안전망) — boot 시 + swap 시 호출
- robot disconnect 절대 없음 (§6-6)

### Phase 6 — 통합 회귀
- 단팔 left 정책 → bi_so_follower 위에서 동작 (반대편 hold) 확인
- 단팔 right 정책 핫스왑 → robot 그대로, 정책만 교체
- 양팔 정책 도착 후 핫스왑 → 카메라 키/모터 키 자동 정합 확인
- 텔레메트리 양팔 동시 0.0° 패딩 제거 (`_joint_stream_loop` 의 SELECTED_SIDE 분기 제거 + 양팔 sync_read)

### Phase 7 — FE gripper clamp (별도 소형 티켓, 시연 직전 안전망)
- `Math.max(0, Math.min(100, gripper))` 1줄. 본 342 와 분리.

### 예상 일정
- Phase 1: 30분 (소형)
- Phase 2: 1~2시간 (HF API + 정책 1개로 검증)
- Phase 3: 2~3시간 (양팔 robot 빌더 검증)
- Phase 4: 5~7시간 (record_loop 우회 + bridge 작성)
- Phase 5: 2~3시간 (socket + validate + queue reset)
- Phase 6: 3~4시간 (회귀)
- **합계: 1.5~2일** (v3 1~2일 견적과 동일)
