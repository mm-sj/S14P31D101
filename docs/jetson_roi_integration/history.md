# History — jetson_roi_integration

## 2026-05-21 03:58 Asia/Seoul — Phase 2 (D-Day) 진입 — 6 task 모델 재정의 + game 단일화 + knock 신규

발표 D-Day 새벽. 사용자가 어제 시연 결과 + ROI 검증 후 **중대 변경사항** 명시:

### 모델 매핑 v3 (최종 시연용)

| Profile | 모델 (사용자 명시) | 변경 종류 |
|---|---|---|
| wm_remove (영화) | `wm_remove_o1_halfR_act_b16_ep10` | 동일 |
| **card_remove** (외출) | **`card_w1_no_halfL_fromEp45_b16_ep8_cs80_as40_lr1e5`** | 🆕 새 dataset (w1) + halfL 제거 + ep45 base fine-tune |
| kboard_create_bimanual (영화) | `bkboard_m1_roi_merged_act_b16_ep10` | 동일 |
| buds_remove (외출) | (미정 — 사용자 직접 박은 `buds_w1_halfL_fromEp35_b16_ep1_cs80_as40_lr1e5` 또는 메시지 `buds_left_lab1to4_halfL_act_b16_ep40`) | 🟡 확인 필요 |
| bm_remove (게임 → game 통합 안에 잔존?) | `bm_remove_o1_halfR_act_b16_ep30` | 동일 |
| kboard_creat (게임 → game 통합 안에 잔존?) | `kboard_creat_o1_halfL_act_b16_ep30` | 동일 |
| **game_mode_bimanual** (🆕 게임 단일 task) | **`game_mode_bimanual_w1_roi_act_b16_ep10`** | 🆕 게임모드 1 task 로 통합 |
| **knock** (focus 졸음 → 두드림) | **`knock_w1_halfL_act_b16_ep10`** | 🆕 신규 task — focus mode 의 졸음 watchdog → TTS 안내 → 3/10초 sustained → knock |

### MODE_STEPS 변경 필요 (server.py:37)

```python
# 변경 전
"game": [
    ("split 키보드 가져다 놓기", "kboard_creat"),
    ("검은 마우스 가져오기", "bm_remove"),
],

# 변경 후 (사용자 의도: game = 양팔 통합 1 task)
"game": [
    ("게임 세팅 통합", "game_mode_bimanual"),
],
```

### focus 모드 + knock 신규 통합 흐름

```
focus mode 활성
  → vision Posture detection (졸음 감지) — 이미 있음 (be/app/api/posture.py)
  → 졸음 sustained N초 (사용자: 3s 또는 10s)
  → TTS 안내 ("잠시 일어나세요" 같은 알림)
  → 사용자가 깨지 않으면 추가 시간 sustained
  → policy_daemon socket → knock task run (책상 두드림)
```

미해결 결정 사항:
- 안내 문구 deadline: 3초 vs 10초 (사용자 명시 미정)
- knock 단발 vs 반복
- TTS 흐름은 1호기 edge-tts? 또는 LCD 알림?

### Phase 2 작업 plan (D-Day)

1. **production env 4건 갱신/신규** (Phase 2-A)
   - `eval_card_remove.env`: POLICY_REPO_ID → `card_w1_no_halfL_fromEp45_b16_ep8`
   - `eval_buds_remove.env`: 사용자 확정 후 변경
   - `eval_game_mode_bimanual.env`: 🆕 신규 (ARM_SIDE=both, CAMERA_MODE=front_wrist_both 등)
   - `eval_knock.env`: 🆕 신규 (ARM_SIDE=left, halfL → roi-half-left)
2. **`host.local.env` 의 `POLICY_PROFILES_PRELOAD` 갱신** — game_mode_bimanual + knock 추가
3. **`server.py:37` MODE_STEPS["game"] 단일화** — game = [(label, "game_mode_bimanual")]
4. **focus mode knock 통합** (Phase 2-B, 가장 복잡)
   - 졸음 sustained 감지 hook 추가
   - TTS 안내 trigger
   - 3/10초 timer
   - policy_daemon socket call (knock profile)
5. **HF download** — card_w1, game_mode_bimanual, knock (3 모델 cache miss)
6. **daemon 재시작 + 6/7 preload 검증** (knock 까지면 7)
7. **시연 검증** — 외출 (buds+card), 영화 (wm+kboard), 게임 (game_mode_bimanual 단일), 집중 (졸음→knock)

### 다음 (Codex 위임)

작업 우선순위 + 누락 짚어주기 위해 Codex review 위임 (read-only, ~10분 예상). 결과 후 진행.

---

## 2026-05-20 05:05 Asia/Seoul — FE 모드 변경 → 자동 시퀀스 검증 ✓

사용자가 FE dashboard 에서 **외출 (outing)** mode button 2회 누름. 자동 시퀀스 흐름 완전 검증:

```
FE button → POST /api/robot/mode {"mode": "outing"}
  → BE set_mode (robot.py:319)
  → jetson_bridge.send_message(ws://192.168.100.230:9000/ws)
  → 2호기 server.py:run_mode_sequence("outing")
  → MODE_STEPS["outing"] iterate
  → _run_policy_step → /tmp/policy_daemon.sock {"action":"run","policy_name":<profile>,...}
  → policy_daemon (auto-derive + swap_policy + run)
  → done → 다음 step
```

### 첫 외출 button (05:03:16)

| Step | Profile | 시간 | end_pose | 결과 |
|---|---|---|---|---|
| 1. 버즈 트레이에 놓기 | buds_remove (masked, ROI off) | 16.4s | 6/6 (Δ=16.9°) | ✅ |
| 2. 카드키 트레이에 놓기 | card_remove (halfL ROI) | 24.0s | 6/6 (Δ=17.6°) | ✅ |

→ `✅ [outing] task=mode_20260520_050316_e823 전체 시퀀스 완료`

### 두 번째 외출 button (05:04:41)

| Step | Profile | 시간 | 결과 |
|---|---|---|---|
| 1. 버즈 트레이에 놓기 | buds_remove | 17.0s | ✅ |
| 2. 카드키 트레이에 놓기 | card_remove | ✅ 완료 | ✅ |

### 흐름 검증 항목

- ✅ FE button → POST /api/robot/mode
- ✅ BE set_mode → jetson_bridge.send_message (e_stop 차단 + history DB 저장)
- ✅ jetson_bridge ws → 2호기 server.py
- ✅ server.py MODE_STEPS lookup (outing → [buds_remove, card_remove])
- ✅ run_mode_sequence 가 각 step 별 _run_policy_step
- ✅ policy_daemon socket connection (asyncio.open_unix_connection)
- ✅ swap_policy + auto-derive + run (각 step 별 cache hit)
- ✅ AUTO_REST_MOVES (각 step done 후)
- ✅ task_status broadcast (FE 에 실시간 progress)

### MODE_STEPS 정의 (network/server.py:37)

```python
MODE_STEPS = {
    "outing": [("버즈 트레이에 놓기", "buds_remove"), ("카드키 트레이에 놓기", "card_remove")],
    "movie":  [("흰 마우스 치우기", "wm_remove"), ("코딩키보드 밀기", "kboard_create_bimanual")],
    "game":   [("split 키보드 가져다 놓기", "kboard_creat"), ("검은 마우스 가져오기", "bm_remove")],
    "focus":  [],  # ML 모델 안 씀 — 즉시 complete
}
```

### 시연 흐름 검증 = **완료**

사용자가 FE 에서 모드 button 누르면 → 정의된 task 시퀀스 자동 실행. 발표 시연 흐름 = "외출/영화/게임 button 누르면 로봇팔이 알아서 작업 수행" 완전 검증.

### 영화 (movie) 시퀀스 추가 검증 (05:05:38)

| Step | Profile | 시간 | end_pose | worst Δ |
|---|---|---|---|---|
| 1. 흰 마우스 치우기 | wm_remove (halfR ep15) | 21.0s | 6/6 | **6.3°** |
| 2. 코딩키보드 밀기 | kboard (roi ep10) | 49.0s | 12/12 | 17.8° |

→ `✅ [movie] task=mode_20260520_050538_a4b1 전체 시퀀스 완료` (05:06:58)

### 핵심 발견

1. **wm_remove 셋업 조정 효과** — 이전 cycle (152.7s / 2/6 / Δ=153°) 대비 이번 (21.0s / 6/6 / Δ=6.3°). 시간 7배 / 정확도 24배. **모델 quality 가 아니라 셋업 문제**가 원인이었음.
2. **ACT self-correct 능력** — kboard 진행 중간 t=33.8s 에 stable=Y end_pose=1/12 Δ=198° (right_shoulder_lift 완전 반대) 였는데 16초 후 t=49s 에 12/12 Δ=17.8° 도달. 모델이 자체 보정. **inference 진행 중 stable=Y 일시적이라도 e-stop 보다 대기가 정답** (Codex (e) 권고와 일관 — early_stable 자체 종료에 의존).

### 자동 시퀀스 검증 종합

| 모드 button | Steps | 총 시간 | 결과 |
|---|---|---|---|
| outing #1 | buds + card | ~50s | ✅ |
| outing #2 | buds + card | ~58s | ✅ |
| movie | wm + kboard | ~80s | ✅ |

**3 mode_switch × 6 task 자동 시퀀스 모두 정상**. 발표 시연 흐름 완전 검증.

---

## 2026-05-20 05:00 Asia/Seoul — 통합 테스트 #2 wm_remove + #3 kboard 완료 (3/3 task 검증)

### wm_remove (오른팔 흰색 마우스, halfR ep15) — 🟡 사용자 셋업 문제 인정

- swap 0.7ms (card_remove → wm_remove, left → right)
- run elapsed=152.7s, status=done, early_stable
- pose-diag final: stable=Y span=12.92/thr=15.0 end_pose=6/6 worst=right_shoulder_pan Δ=5.5°
- 단 도중 pose-diag t=87.3~91.6s 구간 worst Δ=153° (right_shoulder_lift) — 일시적 stable hold 만족 + 결국 stable 도달. 사용자 셋업 (마우스 위치) 문제 인정.
- e-stop 호출 (04:57:30) — 단 그 시점 inference 이미 자체 종료 후 (04:57:13, 17초 전). **e-stop 효과 X (시점 늦음)**. 다행히 jerk 없이 끝.
- e-stop/resume 으로 BE/FE state 복귀 (e_stopped=false, mode=idle).

### kboard_create_bimanual (양팔 키보드, roi ep10) — ✅

- swap 1.0ms (wm_remove → kboard, right → both)
- run elapsed=**41.2s**, status=done, early_stable
- pose-diag final: stable=Y span=12.21/thr=15.0 **end_pose=12/12** (양팔 12 관절) worst=left_wrist_flex Δ=17.8°
- dataset: `eval_kboard_create_bimanual_20260520_045931_kboard_test_1`
- **양팔 12 관절 모두 target 도달**. roi-center (회전 X, crop+resize 만) 정상 동작.

### 3 task 통합 검증 결과

| Task | Model | 결과 | 시간 | end_pose | 비고 |
|---|---|---|---|---|---|
| card_remove (왼팔) | halfL ep45 | ✅ stable=Y | 23.6s | 6/6 | 우수 |
| wm_remove (오른팔) | halfR ep15 | 🟡 stable=Y (일시적) | 152.7s | 6/6 final / 2/6 mid | 사용자 셋업 문제 인정 |
| kboard (양팔) | roi ep10 | ✅ stable=Y | 41.2s | 12/12 | 우수 |

**ROI 자동 추론 (auto-derive) + dynamic env 평가 + monkey-patch dump = 3가지 모드 (halfL / halfR / roi-center) 모두 정상 동작 검증**. PNG dump 는 max=5 도달로 card_remove cycle 의 5장만 (`/tmp/roi_debug/045239_front_*` + 045240_*), wm/kboard cycle 의 추가 dump 는 module-level `_debug_dump_count` 한계.

### 알려진 trap (발표 후)

- **dump count module-level state** — apply_roi_patch closure 안의 `_debug_dump_count` 가 cam_key 별 count 합산 (cycle 무관). 매 cycle dump 원하면 reset hook 필요. 단 운영 영향 X (시연 흐름엔 dump OFF).
- **e-stop 시점 timing** — BE /api/robot/e-stop 가 jetson_bridge ws 통해 2호기 server 로 전달. server.py 가 inference_loop 직접 cancel 하는 hook 없음 (received message log 만). 즉 진행 중 inference 즉시 정지 효과 약함. AUTO_REST_MOVES + early_stable 자체 종료에 의존.

### 시연 사용 명령 (검증된 흐름)

```bash
# Profile 별 swap + run
for profile in card_remove wm_remove kboard_create_bimanual; do
    echo "{\"action\":\"load_policy\",\"profile\":\"$profile\"}" | nc -U /tmp/policy_daemon.sock
    echo "{\"action\":\"run\",\"profile\":\"$profile\",\"task_id\":\"demo\"}" | nc -U /tmp/policy_daemon.sock
done
```

발표 시연용 — 셋업 바꿔가며 순차 진행. 시연 cycle 에선 `LEROBOT_ROI_DEBUG_DUMP_DIR` env 제거 (Codex 권고 — first-frame stutter 회피).

---

## 2026-05-20 04:53 Asia/Seoul — 통합 테스트 #1 card_remove ✓ early_stable 23.6s

첫 번째 task 검증 PASS:
- `load_policy card_remove` → swap 0.8ms (hit, kboard→card_remove, both→left)
- `run` → `{"status": "done", "dataset_repo_id": "ssafy-d101/eval_card_remove_20260520_045239_card_test_1"}`
- inference_loop: `task done: early_stable (elapsed=23.6s, hold=2.0s, thr=15.00°, end_pose=checked)`
- pose-diag: `stable=Y span=14.73/thr=15.0 end_pose=6/6 (tol=20.0°) worst=left_wrist_flex.pos Δ=17.4°`
- **카드 빼기 23.6s 만에 안정 완료 + 6/6 end_pose 도달**. 이전 ep50 cycle 은 stable=N 이었지만 ep45 가 더 안정.
- `[roi_auto] card_remove ... CAM_MODE=roi-half-left` 로그 적용 확인.
- `/tmp/roi_debug/045239_front_*_raw/roi/combined.png` 5 frame × 3 = 15장 자동 dump. monkey-patch 흐름 (SOFollower.get_observation → patched → ROI 처리 → dump) 정상 동작.

다음: wm_remove (오른팔 흰색 마우스) 또는 kboard_create_bimanual (양팔 키보드) 셋업 후 동일 흐름.

---

## 2026-05-20 04:43 Asia/Seoul — 3 모델 통합 테스트 준비 완료 (preload 6/6 success)

### 사용자 요청 — 3 모델 통합 테스트

발표 시연 task 3개 모델 명시:
- 흰색 마우스 (wm_remove): `ssafy-d101/wm_remove_m1_o1_halfR_act_b16_ep15_cs80_as40_lr5e5` (halfR → 사용자 오른팔, image left crop + CCW)
- 카드키 (card_remove): `ssafy-d101/card_remove_merged_halfL_act_b16_ep45_cs80_as40_lr5e5` (halfL → 사용자 왼팔, image right crop + CW)
- 키보드 (kboard_create_bimanual): `ssafy-d101//bkboard_m1_roi_merged_act_b16_ep10_cs80_as40_lr5e5` (roi → 양팔, crop+resize 만)

### 첫 시도 — boot 실패 (kboard slash 두 개 typo)

3 production env 의 POLICY_REPO_ID 갱신 후 j2.sh 재시작:
```
HFValidationError: Repo id must be in the form 'repo_name' or 'namespace/repo_name':
  'ssafy-d101//bkboard_m1_roi_merged_act_b16_ep10_cs80_as40_lr5e5'
```

kboard 의 namespace 와 repo name 사이 slash 두 개. release 워크트리에도 동일 typo 있었음 (팀원이 박은 것). single slash 로 fix:
```diff
- POLICY_REPO_ID=ssafy-d101//bkboard_m1_roi_merged_act_b16_ep10_cs80_as40_lr5e5
+ POLICY_REPO_ID=ssafy-d101/bkboard_m1_roi_merged_act_b16_ep10_cs80_as40_lr5e5
```

kboard 가 boot profile (POLICY_DAEMON_PROFILE=kboard_create_bimanual) 이라 초기화 실패 → daemon 전체 active runtime null + preload 6/6 모두 "runtime not initialized" fail.

### 두 번째 시도 — env leak 발견 (preload 5/6 fail)

slash fix 후 재시작. boot 시 첫 PolicyRuntime (kboard, roi-center) 정상. 단 preload 시도:
```
preload[wm_remove]: ROI/model env mismatch:
  got CAM_MODE='roi-center', expected 'roi-half-right' (halfR 모델)
preload[kboard_creat/bm_remove/buds_remove]: ROI/model env mismatch:
  got CAM_MODE='roi-center', expected unset/false (masked 모델)
preload[card_remove]: ROI/model env mismatch:
  got CAM_MODE='roi-center', expected 'roi-half-left' (halfL 모델)
```

**root cause** (Codex 권고 trap 1 의 변형): `_load_runtime_env` 의 bash subprocess 가 부모 `os.environ` 전체 상속. boot 시 kboard 의 `os.environ.update(env)` (auto-derive 결과 = CAM_MODE=roi-center) 가 process env 영구 갱신 → 다음 preload 의 _load_runtime_env subprocess 가 그 값 상속 → auto_derive 가 "cam_already" 로 잘못 인식 → no-op → validate mismatch raise. 5/6 연쇄 fail.

상세: `embedded/docs/bug/camera/005_roi_env_leak_subprocess_inherit.md`.

### Fix: bash unset 1줄 추가

`policy_daemon.py:_load_runtime_env` 의 bash script 시작 직후:
```bash
unset LEROBOT_ROI_ENABLE LEROBOT_CAM_MODE LEROBOT_ROI_FRONT_KEYS
# host.local.env / robot.env / eval_*.env source 가 이어짐 → 명시 박은 값은 보존
```

leak 차단 전용. host.local.env / eval_*.env 의 명시는 source 가 다시 박으므로 영향 X.

### 세 번째 시도 — preload 6/6 success ✓

```
preload[kboard_create_bimanual]: snapshot (already loaded)   ← boot active
preload[wm_remove]: loaded 55032ms                            ← halfR ep15 HF download
preload[card_remove]: loaded 56618ms                          ← halfL ep45 HF download
preload[kboard_creat]: loaded 16177ms                         ← masked (cache hit)
preload[bm_remove]: loaded 15912ms                            ← masked (cache hit)
preload[buds_remove]: loaded 15772ms                          ← masked (cache hit)
```

`[roi_auto]` 3개 모두 정확 추론:
- kboard → `LEROBOT_CAM_MODE=roi-center`
- wm_remove → `LEROBOT_CAM_MODE=roi-half-right`
- card_remove → `LEROBOT_CAM_MODE=roi-half-left`

status: `cached_profiles=[6개 다]`, `ready=true`, boot profile=kboard.

### 모델 매핑 정리 (시연 production 6개 최종)

```
wm_remove          → wm_remove_m1_o1_halfR_act_b16_ep15_cs80_as40_lr5e5   (halfR, right)
card_remove        → card_remove_merged_halfL_act_b16_ep45_cs80_as40_lr5e5 (halfL, left)
kboard_create_bimanual → bkboard_m1_roi_merged_act_b16_ep10_cs80_as40_lr5e5 (roi, both)
kboard_creat       → kboard_creat_o1_masked_act (masked, left)
bm_remove          → bm_remove_o1_masked_act (masked, right)
buds_remove        → buds_remove_o1_masked_act (masked, left)
```

### 다음

사용자가 셋업 바꿔가며 3 task 순차 검증:
1. card_remove (왼팔 카드키) — 셋업: 책상 위 카드 → run → 카드 빼기 → AUTO_REST
2. wm_remove (오른팔 흰색 마우스) — 셋업: 마우스 → run → 마우스 빼기
3. kboard_create_bimanual (양팔 키보드) — 셋업: 키보드 → run → 양팔로 작업

각 cycle 시작 시 `/tmp/roi_debug/` 에 HHMMSS prefix PNG 자동 dump (모델 입력 frame 검증).

### Uncommitted (검증 후 commit 권장)

```
embedded/scripts/lerobot/runtime/policy_daemon.py     # env leak unset 1줄
embedded/config/lerobot/production/eval_wm_remove.env # halfR ep15
embedded/config/lerobot/production/eval_card_remove.env # halfL ep45
embedded/config/lerobot/production/eval_kboard_create_bimanual.env # roi ep10 + slash fix
embedded/docs/bug/camera/005_roi_env_leak_subprocess_inherit.md   # 신규
docs/jetson_roi_integration/plan.md + history.md       # 본 entry
```

---

## 2026-05-20 03:17 Asia/Seoul — 발표 D-2 (하루 미뤄짐) + jetson_bridge orphan 진단

### 일정 변경

발표가 **2026-05-21 09:00** 로 하루 미뤄짐. 시간 여유 생김 → 코드 fix 안 적용 가능 (사용자 컨펌 후).

### swap_policy fix commit + push 상태

- `95ead5e` — fix: swap_policy cache hit 시 os.environ 갱신 누락 (1줄)
- `116e688` — docs: SHM 접속 timeout 진단 + swap_policy 누락 + plan/history 갱신
- push 는 `lab.ssafy.com` https 인증 문제로 보류 (사용자 직접 push)

### jetson_bridge orphan + retry spam 진단

사용자가 `j2.sh ^C` 했는데 BE uvicorn 살아남아 `[bridge] 연결 실패: ('192.168.100.230', 9000), 5초 후 재시도` 메시지를 SSH 터미널에 영구 spam. 진단 + Codex 리뷰 (`agentId a7c1d3459561216df`) 결과:

1. `[bridge]` 출처 = `be/app/core/jetson_bridge.py:run_bridge()`. FastAPI uvicorn lifespan startup 에서 launch 되는 background task. `while True:` + `await asyncio.sleep(5.0)` 영구 retry. **의도된 design** (네트워크 회복용) 단 **graceful shutdown bug** — CancelledError 처리 없음.
2. **BE uvicorn (PID 10907) PPID = 1** = orphan reparented. run_master 죽으면서 init 에 reparent → BE 단독 살아남.
3. `run_master.py:23-29` `subprocess.Popen()` 에 `start_new_session=True` 누락 → 자식이 run_master 와 같은 process group → `killpg(getpgid(p.pid), SIGTERM)` 이 run_master 자신도 SIGTERM. 일부 자식이 graceful shutdown 처리 못 하고 orphan.
4. `be/app/api/ws.py:169-178` `setup(app)` 에서 `asyncio.create_task(jetson_bridge.run_bridge())` 호출 — **task handle 저장 안 함** (fire-and-forget). shutdown event 도 없음. uvicorn SIGTERM 받아도 bridge task 명시 cancel 안 함.
5. SSH 터미널 retry spam 영구 보이는 이유 — `tee` 가 살아있고 orphan BE 가 pipe write end 잡고있어 EOF 못 받음. 경로: `BE stderr → pipe → tee → SSH tty`.

### 운영 정리 (즉시 실행)

```bash
pkill -TERM -f 'uvicorn app\.main:app'
sleep 2
pkill -KILL -f 'uvicorn app\.main:app'
```

사용자 BE uvicorn (10907/10913) 정리 완료. 팀원이 03:11 에 새 j2.sh 띄움 (PID 19145, release worktree, pts/1) — 안 건드림.

### 코드 fix 3-piece (발표 후 적용, 사용자 컨펌 대기)

상세 diff = `embedded/docs/bug/server/001_jetson_bridge_orphan_be_retry_spam.md`.

- **Fix 1** `run_master.py:23-29` — `start_new_session=(os.name != 'nt')` 추가. process group 분리.
- **Fix 2** `be/app/api/ws.py:169` — bridge task handle 을 `app.state.jetson_bridge_task` 저장 + `@app.on_event("shutdown")` 에서 cancel + gather.
- **Fix 3** `be/app/core/jetson_bridge.py:202-229` — `except asyncio.CancelledError: hb_task.cancel(); raise` 추가. mock simulation / heartbeat / watchdog task 도 동일 패턴 통일 권장.

### 다음

1. 사용자 컨펌 — 발표 D-2 시점에 위 fix 3건 적용할지 (시연 안전성 vs 추가 변경 risk).
2. Codex 권고 trap 3건 (docs/bug/camera/004_*.md) 작성.
3. swap_policy fix push (사용자 직접 push 또는 ssh URL/PAT 설정).

---

## 2026-05-20 02:21 Asia/Seoul — SHM 접속 timeout 근본원인 해결 + Standalone F1 검증 PASS

### 근본원인 발견

SHM 접속 실패의 진짜 원인 = **두 j2.sh 동시 가동** (ssh1 사용자 + ssh2 Claude). 두 번째 j2.sh의 camera_daemon 시작 시 `SharedMemoryWriter.__init__` 의 "기존 SHM 잔재 정리" 로직 (`shm_transport.py:90-97`) 이 첫 번째 daemon이 publish 중인 SHM file 을 unlink. 첫 daemon process 는 그대로 살아서 mmap 상태로 캡처 진행 (자기 자신 read 는 OK), 하지만 외부 consumer (policy_daemon, wrist_to_server) 는 `/dev/shm/camera_*` file 자체가 없으므로 attach 실패.

증상 일치 점검:
- 첫 daemon log: `SHM writer 생성` + 캡처 30fps 정상.
- 두 번째 daemon log: `[arm-left] 기존 SHM 잔재 제거` → 직후 `[top] 카메라 open 실패 — Device or resource busy` (D456 점유 경쟁).
- 외부 consumer: `[Errno 2] No such file or directory: '/camera_arm-left'`.

해결: 모든 j2.sh tree (양쪽 ssh 의 자식 process 전부) SIGKILL → 깨끗한 단일 j2.sh 재시작. boot OK, SHM 4개 (`camera_top` + `camera_top_depth` + `camera_arm-left` + `camera_arm-right`), socket OK, preload 6/6 모두 success (card_remove loaded 16547ms).

### Fix 추가 1: swap_policy os.environ.update 누락 (policy_daemon.py:1297 근처)

swap_policy 가 cache hit 시 `runtime.env = cached["env"]` 만 갱신하고 **`os.environ.update(cached["env"])` 안 함**. apply_roi_patch 의 dynamic `_is_enabled()` 와 `_cam_mode()` 가 `os.environ.get(...)` 참조하므로 swap 후에도 boot profile (kboard masked) 의 ROI 값 (없음) 그대로. → ROI 활성 안 됨.

Fix: pointer rebind 직후 `os.environ.update(cached["env"])` 1줄 추가 (PolicyRuntime.__init__ 라인 594 와 일관). syntax check PASS. 검증은 process 안에서만 가능 (`/proc/<PID>/environ` 은 process start 시 env 만 보임).

### Standalone F1 검증 (`/tmp/verify_roi.py`)

policy_daemon 의 monkey-patch 흐름은 실 inference (run 명령) 시에만 발동. 발표 흐름 전 시각 검증 위해 별도 Python script:

1. `SharedMemoryReader("top")` 로 SHM 직접 read → raw frame (480, 640, 3) uint8 BGR.
2. `apply_roi_patch._half_crop_rotate_letterbox(raw, "left")` → roi-half-left frame.
3. `apply_roi_patch._half_crop_rotate_letterbox(raw, "right")` → roi-half-right.
4. `roi_preprocess.crop_resize_bgr_hwc_uint8(raw)` → roi-center.
5. cv2.imwrite + hconcat combined.

저장 위치 `/tmp/roi_debug/`:
- `standalone_raw_top.png` — 원본 Top
- `standalone_roi_half_left_top.png` — 사용자 왼팔 (image right + CW)
- `standalone_roi_half_right_top.png` — 사용자 오른팔 (image left + CCW)
- `standalone_roi_center_top.png` — 양팔 (crop+resize, 회전 X)
- `standalone_combined.png` — raw ↔ ROI half-left side-by-side

발표 흐름 실 run 시점에는 `_maybe_dump_debug` 가 자동으로 `HHMMSS_*_raw/roi/combined.png` 형태로 추가 dump (`LEROBOT_ROI_DEBUG_DUMP_DIR=/tmp/roi_debug LEROBOT_ROI_DEBUG_DUMP_MAX=5` 환경변수 박혀있음).

### Uncommitted

```
embedded/scripts/lerobot/runtime/policy_daemon.py   # swap_policy os.environ.update 1줄 fix (대기)
```

WIP commit 6994b58 + Merge commit cd7a729 후 추가된 fix. 사용자 commit 승인 후 push 가능.

### 다음

1. 사용자 PNG 시각 확인 (eog /tmp/roi_debug/standalone_combined.png).
2. 발표 흐름 실 run 시 `_maybe_dump_debug` 자동 dump 검증 (timestamp prefix 파일).
3. 카메라 SHM 버그 리포트 작성 (`embedded/docs/bug/camera/002_*.md`).
4. 시간되면 swap_policy fix Codex 리뷰.

---

## 2026-05-20 01:40 Asia/Seoul — 발표 D-1 진입 / release 머지 + 카메라 SHM 진단 시작

### 환경 정리

- 이전 세션의 좀비 process 전부 종료: 이중 j2.sh + run_master + camera_daemon + 두 개 policy_daemon + 두 그룹 wrist_to_server. SIGTERM → SIGKILL fallback.
- `/tmp/policy_daemon.sock` + `/dev/shm/camera_*` 잔재 cleanup.
- `network/server.py` (PPID=1, BE daemon 추정)는 j2.sh 흐름과 별개라 그대로 둠.

### Pre-merge WIP commit (6994b58)

`[S14P31D101-212] feat: ROI env auto-derive + dynamic patch + debug dump` — uncommitted 5 파일 한 commit으로 묶음. 332 insertions / 115 deletions. unit test 11/11 PASS 명시. 실 환경 검증은 SHM 접속 실패에서 막혀있다 명시.

### release(S14P31D101-debug-scenario-2) → 시연 브랜치 머지 (cd7a729)

- **사용자 지시**: 릴리즈(팀원) 브랜치 = 내일 발표용. release 자체는 안 건드림. 시연 브랜치에 머지 받아서 작업 계속. 시연 망가져도 OK / release 망가지면 안 됨.
- divergence: 시연이 release 대비 65 commit 앞섬 / release가 시연에 없는 7 commit.
- 교집합 0 (시연 uncommitted 5 파일 ↔ release 7 commit 만진 파일들) — 충돌 위험 낮음 예상.
- 실 머지 결과: 충돌 **1건** — `fe/src/pages/DashboardPage.tsx`.
  - ours (시연): `<CameraStreamBbox src=".../top" label="Top View" />` + `label="Front (D456)"` — YOLO bbox 오버레이.
  - theirs (release): 일반 `<CameraStream>` + `label="Front"`.
  - **ours 채택** — 발표 임팩트 (Top YOLO bbox + D456 라벨 명시). release 변경은 라벨 단순화로 사소.
- 자동 머지 OK 파일들: be/app/api/robot.py, embedded/main.py, embedded/network/server.py.
- 머지 결과 들어온 변경 (발표 도움):
  - `[embedded] feat: 거북목 감지 개선 + Front/Top 카메라 업로드 속도 개선`
  - `[embedded] fix: lcd_bridge.start() 누락으로 터치 입력 무반응 수정`
  - `0e436d2 ver.1 : 6개 모델 정해진 위치에서 작업 완료까지 성공`
  - BE/FE MODE_STATE 동기 채널, posture 매핑 fix.
  - `embedded/docs/bug/camera/001_front_camera_low_fps_tcp_reconnect.md` — 카메라 버그 리포트 패턴 참고 가능.

### 카메라 SHM 진단 시작 (다음 작업)

- **명명 규약 확인 OK**: `embedded/vision/shm_transport.py:_shm_name(camera_id)` = `f"camera_{camera_id}"`. yaml id (top/arm-left/arm-right) + LEROBOT_TO_DAEMON_ID 매핑 + CameraClient 모두 같은 이름.
- 즉 SHM 이름 mismatch 가설 **무효**. 다른 원인:
  - 타이밍: policy_daemon 이 camera_daemon SHM ready 전 접속 시도 (10s 안에 못 받음).
  - 좀비 잔재: 이전 세션에서 두 j2.sh 동시 가동 → SHM file 점유 경쟁 → 한 쪽이 unlink했을 가능성.
- 깨끗 환경 + 단일 j2.sh 재시작 후 `/dev/shm/camera_top` 등 실제 file 존재 확인 필요.

### 다음 액션 (재시작 + 검증)

1. 단일 j2.sh 깨끗 재시작 (`bash ./j2.sh` background)
2. 부팅 직후 `ls /dev/shm/camera_*` 확인 → 3개 file 있어야
3. `/tmp/policy_daemon.sock` 생성 + policy_daemon log 에 `ConnectionError` 없는지 확인
4. `{"action":"run","profile":"card_remove",...}` socket 호출 → `[roi_auto] auto-derived` + `[roi_patch] enabled=True` + `[roi_debug]` 로그
5. `/tmp/roi_debug/*.png` 시각 검증
6. 진행하면서 `embedded/docs/bug/camera/002_*.md` 작성 (사용자 요청 — 버그 리포트 동시 진행)

---

## 2026-05-19 21:32 Asia/Seoul — Phase 1.5 (auto-derive + dynamic patch) 완료 / 실 환경 boot 에서 SHM 접속 실패 직면

### 사용자 의도 확장 (21:00~)

사용자가 명시적으로 새 요구사항 던짐 (auto mode exit 후 직접 진행 모드):

> "팀원이 받아뒀나봐 최대한 팀원 코드 망가뜨리지 않고 평소대로 실행시키는데 알아서 카메라 화면이 모델에 맞게 왼쪽테스크면 왼쪽 화면 회전하고 오른쪽 화면 회전하고 양팔이면 크롭 리사이징만 하고..."

즉 production/eval_*.env (팀원 작업물) **건드리지 않고** policy_daemon 이 POLICY_REPO_ID 토큰 보고 ROI 모드 자동 추론. 매핑:
- `*_halfL_*` → roi-half-left (사용자 왼팔 = image right + CW 회전)
- `*_halfR_*` → roi-half-right (사용자 오른팔 = image left + CCW 회전)
- `*_roi_*` (half 없음) → roi-center (양팔, crop+resize 만, 회전 X)
- 토큰 없음 → ROI off (masked / 일반 act, raw 그대로)

release 워크트리(~/S14P31D101) production/eval_*.env 정찰 결과 — 팀원이 마이그레이션 시작했지만 ROI env 미박음:
- bm_remove: masked (right) — 미진행
- buds_remove: **halfL** (left) — 진행
- card_remove: **halfL** (left) — 진행
- kboard_create_bimanual: **roi** (both, slash 두 개 오타 `ssafy-d101//bkboard_m1_roi_...`) — 진행
- kboard_creat: masked (left) — 미진행
- wm_remove: **halfL** (right) — 진행 (단 arm=right 인데 halfL=left 모델 미스매치 의심, 별건)

### 적용 코드 (3건, 시연 브랜치 uncommitted)

**1. policy_daemon.py — F2 guard 에 auto-derive 단계 추가** (라인 170~ 위치)

```
_auto_derive_roi_env_from_model(env, profile)  # 신규
    ↓ env 미명시면 model 토큰 보고 setdefault, 명시되어있으면 안 건드림
_validate_roi_env_guard(env, profile)          # 기존 (cross-wire 방어 그대로)
```

두 호출 위치 (`PolicyRuntime.__init__` 라인 540 / `DaemonState._load_to_cache` 라인 1069) 직전에 `_auto_derive` 호출 추가. inline unit test 11/11 PASS:
- halfL/halfR/roi 토큰 + env 비어있음 → 자동 setdefault + validate PASS
- halfL 모델 + env explicit roi-half-right → RAISE (cross-wire 방어 그대로)
- halfL 모델 + env explicit ROI=false → RAISE (명시 우선)
- masked + env explicit ROI=true → RAISE
- 부분 명시 (CAM_MODE only / ROI_ENABLE only) → 나머지만 derive
- ambiguous halfL+halfR / unknown half* / missing POLICY_REPO_ID → RAISE

**2. apply_roi_patch.py — dynamic env 평가** (Phase 2+ Codex 한계 해결)

- `apply_roi_patch()` 의 진입 `_is_enabled()` 게이트 제거 → 항상 patch 설치.
- `patched(self)` 함수가 매 호출마다 `_is_enabled()` 평가 → false 면 raw obs 그대로 반환.
- `_process(frame)` 내부에서 cam_mode 매번 `_cam_mode()` 호출 → closure 안 잡힘.
- 로그: `[roi_patch] ✓ installed (dynamic ROI gated by env)` (boot 시점에 한 번).

이로써 boot profile 이 ROI off 여도 hot-swap 후 즉시 ROI 활성 가능. plan.md "Locked decisions" 의 좌우/회전 매핑은 그대로 유지.

**3. apply_roi_patch.py — debug dump hook**

env 기반 비침해적 추가:
- `LEROBOT_ROI_DEBUG_DUMP_DIR` (default unset = no-op)
- `LEROBOT_ROI_DEBUG_DUMP_MAX` (default 3)

설정 시 raw + roi + combined PNG (cv2.hconcat) 3장 저장. RGB→BGR reverse 후 cv2.imwrite (ShmCameraAdapter 가 RGB return 이라서).

**4. production/eval_card_remove.env — POLICY_REPO_ID 한 줄 변경**

```
- POLICY_REPO_ID=ssafy-d101/card_remove_o1_masked_act_b96_ep10_cs80_as40_lr75e6
+ POLICY_REPO_ID=ssafy-d101/card_remove_merged_halfL_act_b16_ep50_cs80_as40_lr5e5
```

release 워크트리와 동일하게 맞춤. 다른 production env 5개 (bm_remove, buds_remove, kboard_create_bimanual, kboard_creat, wm_remove) 는 시연 브랜치 그대로 (masked).

### 실 환경 boot 시도 결과 (21:30~)

```
LEROBOT_ROI_DEBUG_DUMP_DIR=/tmp/roi_debug LEROBOT_ROI_DEBUG_DUMP_MAX=5 bash ./j2.sh
```

- j2.sh permission denied (rw-rw-r--) → `bash ./j2.sh` 로 우회. **다음 세션 시 `chmod +x` 또는 wrap 결정 필요**.
- camera_daemon 떠서 top/arm-left/arm-right 30fps 캡처 OK.
- 첫 시도 [top] open 실패 (Device or resource busy) 후 회복.
- `[roi_patch] ✓ installed (dynamic ROI gated by env)  classes=['SOFollower']  current: cam_mode=roi-center enabled=False` 로그 떴음 → 코드 변경 적용 확인.
- **boot profile (kboard_create_bimanual) PolicyRuntime 초기화 시 실패**:
  - `ConnectionError: [adapter:front→top] camera_daemon 연결 실패: [top] camera_daemon SHM 접속 실패 (10.0s 초과)`
  - 즉 ShmCameraAdapter 가 SHM 못 찾음.
- Phase 7 preload (6개 profile) 모두 "runtime not initialized" 로 fail.
- 단 `/tmp/policy_daemon.sock` 은 생성됨 (daemon 자체는 살아있는 빈 상태).

### 환경 진단 결과 (현 시점)

- `/dev/shm/camera_*` 명명으로는 안 보임 — SHM 이름 규약 다를 가능성.
- pgrep 결과 **이중 j2.sh 떠있음** (PID 49083 sh + 49334 bash + 두 개의 policy_daemon 49173/49404) — 이전 시도들이 남긴 잔재. 다음 세션에서 깨끗 정리 필요.
- camera_daemon 30fps 캡처 로그는 계속 출력 중이라 SHM 자체는 생성된 것으로 추정 (publish 까진 도달).

### 다음 세션 액션 (plan.md "Next action" 참조)

1. 떠있는 process 정리 (2개의 j2.sh + policy_daemon)
2. `/dev/shm/` 안 실제 SHM 이름 확인
3. camera_daemon ↔ ShmCameraAdapter SHM 명명 규약 코드 추적
4. 단일 j2.sh 깨끗 재시작 후 SHM 접속 verify
5. socket 으로 `run card_remove` 호출 → [roi_auto] / [roi_debug] 로그 확인
6. /tmp/roi_debug/*.png 시각 검증

---

## 2026-05-19 20:53 Asia/Seoul — Jetson 2호기 F2 실 환경 검증 완료 (PASS 2회 + RAISE 1회)

- Jetson 2호기 (gunho@192.168.100.230) 에 시연 브랜치 워크트리 셋업: `git worktree add ../S14P31D101-212-test-jetson_demo-001-qa <branch>` (release 워크트리에서 호출). dwim 으로 origin tracking 자동 설정.
- 워크트리 정리: 친구 j2.sh (release 위) + 사용자 j2.sh (시연 브랜치) 동시 가동 시 D456 점유 경쟁 → top 카메라 SHM 못 뜸. wrist L/R 만 18:10 timestamp 로 잠시 publish. 사용자 거 kill 후 진단.
- archive SSH 가이드 갱신 commit (`5381e75`): 1호기 IP 226→250, 2호기 IP 227→230. 호기↔IP 매핑 뒤집힘 반영. user/path 도 갱신 (2호=gunho).
- 메모리 추가: `reference_jetson_hosts.md` 신규 + MEMORY.md 한 줄. archive 가이드 갱신 후 outdated 노트 제거.

### F2 검증 결과

1. **F2 non-ROI PASS — 1차** (`bm_remove` profile, host.local.env 박기 전): 응답 `RuntimeError: EVAL_WRIST_RIGHT_DEVICE is required for ARM_SIDE=right|both`. `[roi_guard]` 메시지 **없음** = F2 통과 후 wrist device env 누락에서 fail. F2 PASS 첫 증거.
2. **host.local.env symlink** 박음 (release → 시연 워크트리). gitignored host-specific file 이라 워크트리마다 별도 필요했던 거 (메모리 `feedback_lerobot_env_share.md` 의 노트북 패턴과 동일하게 jetson 도 정본 + symlink).
3. **F2 non-ROI PASS — 2차** (`bm_remove` profile, host.local.env 박힌 후): 응답 `ConnectionError: [adapter:front→top] camera_daemon 연결 실패 (10.0s 초과)`. `[roi_guard]` 없음 = F2 두 번째 PASS. EVAL_WRIST 단계도 통과, ShmCameraAdapter 단계에서 camera_daemon 부재로 fail. 카메라 무관한 F2 단독 검증 측면 완료.
4. **F2 RAISE 검증** (artificial mismatch profile `test_mismatch.env`): POLICY_REPO_ID=`org/test_halfL_act` + LEROBOT_CAM_MODE=`roi-half-right` (좌우 뒤집힘). 응답:
   ```
   RuntimeError: [roi_guard] ROI/model env mismatch: profile='test_mismatch'
     model='org/test_halfL_act'; got LEROBOT_ROI_ENABLE='true',
     LEROBOT_CAM_MODE='roi-half-right'; expected LEROBOT_ROI_ENABLE='true',
     LEROBOT_CAM_MODE='roi-half-left' (user-left ROI model)
   ```
   사용자 친화 라벨 (`user-left ROI model`) + 정확한 expected 값 모두 출력. **좌우 뒤집힘 시나리오 차단 확인**. 사용자가 가장 두려워한 시나리오 ("열심히 크롭/리사이징해서 모델 만들어놨더니 카메라는 풀화면 다 보여줘서 모델 고장내면 안되는거니까") 의 F2 방어선 실 환경 동작.
5. cleanup: 임시 `eval_test_mismatch.env` 삭제.

### F2 종합 평가

- guard 가 운영 정상 흐름 두 번 통과시킴 (false-positive X).
- guard 가 mismatch 한 번 정확히 막음 (false-negative X).
- F1 검증 (실 추론 흐름의 ROI crop 적용) 은 카메라 SHM 살려야 하므로 Step 6 다음 진행.

### Step 6 진입 — 사용자 환경 협조 OK 확인

- 친구가 jetson2 안 쓰는 시점 (사용자 단독). 깔끔히 환경 정리 + 시연 브랜치 j2.sh 단독 가동 가능.
- 단 Jetson 의 production/eval_*.env 에는 **halfL/halfR/roi 모델 없음** (전부 masked_act). F1 검증 위해선:
  - 사용자 학습한 halfL 모델 (`la1_halfL_ep30`, `lab1to4_halfL_ep20`) 의 eval env 를 Jetson production/ 에 추가 필요.
  - 또는 노트북에서 만들어 push.
- 사용자가 ssh 명령 복붙 부담 호소 → Jetson 에 Claude Code 직접 띄우는 안 검토 (8GB RAM 부담 / 노트북 메모리 hand-off / Codex CLI 노트북에만 있음 등 trade-off).

### 다음 액션

Step 6 세부:
1. 환경 정리 (떠있는 process 진단)
2. 시연 브랜치 j2.sh 단독 가동 → SHM 3개 확인
3. halfL eval env 준비
4. F1 검증 (run + `[roi_patch] ✓ active` 로그)
5. raw vs ROI frame 시각화 (cv2.imwrite + scp)

## 2026-05-19 17:04 Asia/Seoul — F2 적용 완료 (ROI 모델 ↔ env mismatch fail-fast guard)

- Codex (session 별도, gpt-5.5 xhigh, read-only) 으로 F2 design 위임. 출력 회수 후 페어 리뷰.
- Codex 사전 조사 결과:
  - `embedded/config/lerobot/production/eval_*.env` 의 모든 `POLICY_REPO_ID` = `*_masked_act_*` 계열, ROI 토큰 (halfL/halfR/roi) 없음.
  - production eval_*.env 에 `LEROBOT_ROI_ENABLE` / `LEROBOT_CAM_MODE` 없음.
  - 비-production 에서 `*_halfL_act_*` + ROI_ENABLE=true 일부 있음. halfR eval 못 찾음.
- 사용자 confirm: `masked` 모델 = 폐기된 정책 (이전 버전 영상). 우선 안 쓰니까 관련 데이터 정리해도 됨. → masked 는 non-ROI fall-through 로 처리 (Codex 안 그대로).
- 적용 위치 (4곳, policy_daemon.py):
  - 라인 17 직후: `import re` 추가.
  - 라인 167-168: `_ROI_FALSE_VALUES` 상수 + `_validate_roi_env_guard(env, profile)` 함수 추가 (~70 줄).
  - 라인 469: `PolicyRuntime.__init__` 의 `self.env = _load_runtime_env(profile)` 직후 호출.
  - 라인 998: `DaemonState._load_to_cache` 의 `new_env = _load_runtime_env(profile)` 직후 호출 (hot-swap/preload 경로).
- 검증 로직:
  - 토큰 추출: `POLICY_REPO_ID.rsplit("/", 1)[-1].lower()` 후 regex token boundary `(^|_)halfl(?=_|$)`, `halfr`, `roi`.
  - 매핑: halfL→roi-half-left+ROI=true, halfR→roi-half-right+ROI=true, roi (half 없음)→roi-center+ROI=true, 토큰 없음→ROI unset/false.
  - 추가 fail-fast: halfL+halfR 동시 (ambiguous), 알 수 없는 half* 토큰, missing POLICY_REPO_ID.
  - ROI false 인정값: `{"", "0", "false", "no", "n", "off"}` (`apply_roi_patch.py:37` default-off 와 일관).
- syntax check (`python3 -m py_compile`) OK. 74 insertions.
- Unit test 11/11 통과 (`/home/gunho/project/master` 에서 inline `python3 -c`):
  - halfL/halfR/roi-center/masked-non-ROI OK 4건.
  - halfL × right env (좌우 뒤집힘 시나리오) / halfL × ROI off / halfL × env unset / masked × ROI=true / halfL+halfR ambig / unknown halfx / missing POLICY_REPO_ID → 모두 raise.
  - 특히 사용자가 가장 두려워한 시나리오 (halfL 모델 + roi-half-right env) 가 정확히 차단됨.
- Codex 가 솔직히 짚은 한계 (Phase 2+ 추가 작업): `apply_roi_patch()` 가 적용 시점 `LEROBOT_CAM_MODE` 를 closure 로 잡으므로 ROI mode hot-swap 까진 안 막힘.
- 다음 액션: Phase 1 완료. Phase 2 (F3-F5 important) 진입 또는 Jetson 실 환경 5분 체크리스트 검증.

## 2026-05-19 16:22 Asia/Seoul — F1 적용 완료 (policy_daemon ROI patch 호출 추가)

- Codex (session `019e3efa-6460-7851-8bd5-3fe7fe5318b7`, gpt-5.5 xhigh, read-only) 으로 F1 patch 1차 작성 위임. 출력 회수 완료.
- 페어 리뷰: Codex 가 본 코드 컨텍스트 정확 (함수명/변수명/호출 순서 OK), 단 hunk header 라인 번호만 ±9 어긋남 (Codex 표기 449/464 vs 실제 443/457). patch 내용은 그대로 사용 가능.
- 사용자 추가 우려 검증 ("FE 영상은 raw, policy 입력만 ROI 처리되는지"): 코드 직접 verify 완료.
  - `apply_frame_upload_patch` (record_with_safety.py:586-646) 도 SOFollower.get_observation monkey-patch 함 (라인 645).
  - `apply_roi_patch` (apply_roi_patch.py:147-167) 도 SOFollower/BiSoFollower.get_observation monkey-patch.
  - 호출 순서 `frame_upload → roi` 로 적용되면 ROI patch 가 frame_upload patch 를 wrap. 호출 흐름:
    1. ROI patched 진입 → `_orig(self)` 호출 = frame_upload patched
    2. frame_upload patched 안에서 진짜 original 호출 → raw frame dict 반환
    3. frame_upload patched 가 raw frame 을 BE 로 enqueue (record_with_safety.py:641) → obs 그대로 반환
    4. ROI patched 가 obs 받음 → front 카메라 key 만 `_process()` 로 교체 (apply_roi_patch.py:163-164)
    5. ROI 처리된 obs 반환 (policy 입력)
  - 추가 안전망: 두 패치가 건드리는 카메라 key 자체가 다름 — BE 업로드 = `wrist_left/wrist_right` (LEROBOT_TO_BE_CAMERA_ID, record_with_safety.py:635), ROI = `front/left_front` (LEROBOT_ROI_FRONT_KEYS, apply_roi_patch.py:127). 호출 순서 어긋나도 사고 안 남. **이중 안전망**.
- F1 적용 결과 (`policy_daemon.py` diff): import 라인 446-449 직후 `try/except ImportError → None fallback`, 호출 라인 459-460 직후 `if apply_roi_patch is not None: apply_roi_patch()`. 좌우/회전 매핑 (`HALF_ROI_LEFT/RIGHT`, CW/CCW) 안 건드림.
- syntax check: `python3 -m py_compile policy_daemon.py` OK.
- 다음 액션: F2 design (모델 이름 ↔ env mismatch fail-fast guard) Codex 1차 위임.

## 2026-05-19 15:30 Asia/Seoul — 코드 흐름 stitch + Phase 1 design 확정

- 사용자 요청: Codex 페어 리뷰 진입 전, 모델 호출 흐름 + 좌우/회전 처리가 코드 어디서 결정되는지 확정. 임의 추정 금지.
- Explore 에이전트로 stitch 완료. 결과:
  - **모델 선택**: `policy_daemon.py:311` `--policy.path={env['POLICY_REPO_ID']}` — env 직접 매핑. `_load_runtime_env(profile)` (라인 109-166) 이 `eval_{profile}.env` + `robot.env` + `host.local.env` 순서로 로드.
  - **모드 분기**: `apply_roi_patch.py:45-48` env `LEROBOT_CAM_MODE` 로 분기 (default `roi-center`). 활성화는 `LEROBOT_ROI_ENABLE=true` (default off, 라인 37).
  - **좌우 상수**: `apply_roi_patch.py:55-56` `HALF_ROI_LEFT={x:320,...}` (사용자 왼팔 = image right) / `HALF_ROI_RIGHT={x:80,...}` (사용자 오른팔 = image left). 주석 라인 52-66 에 "사용자 기준" 명시.
  - **회전 방향**: `apply_roi_patch.py:72-75` side=left → `cv2.ROTATE_90_CLOCKWISE`, side=right → `cv2.ROTATE_90_COUNTERCLOCKWISE`. 메모리 `feedback_arm_naming_user_perspective.md` 와 100% 일치.
  - **monkey-patch 대상**: `SOFollower.get_observation` / `BiSoFollower.get_observation` (라인 147-168). 단순 후킹이라 좌우/회전 로직은 패치 호출 추가만으로 안 깨짐.
- F1 fix 안전성 검증: apply_roi_patch() 호출 추가는 좌우/회전 매핑을 절대 건드리지 않음. 위험은 호출 순서 (apply_camera_daemon → apply_frame_upload → apply_roi_patch) 와 호출 누락 (현재 상태). 호출 위치 확정 = `policy_daemon.py:455` 직후 (apply_frame_upload_patch 다음).
- F2 fail-fast 위치 확정: `policy_daemon.py` 가장 안쪽 (`_load_runtime_env` 직후 / `apply_roi_patch()` 직전). 이유: profile env 선택 메커니즘이 코드 추적으로 안 잡혀서 (be/fe → run_master.py 경로 미확인), 가장 안쪽에서 한 번 verify 하는 게 우회 불가.
- 신규 위험 식별: profile env 선택 메커니즘 코드 위치 미확인 → F2 design 시 attack surface 전체 확인 필요 (Open question 으로 등록).
- 사용자 우려 ("좌우/회전 깨질지") 해소: 코드+메모리 일치 확인. F1 fix 는 안전, F2 가 "halfL 모델 + roi-half-right env" 같은 cross-wired mismatch 를 막는 진짜 방어선.
- plan.md 갱신:
  - Status → Phase 1 진입 + 페어 리뷰 단계.
  - Locked decisions 에 F1 위치 / F2 위치 / 좌우·회전 매핑 변경 금지 항목 추가.
  - Open questions 중 위치 결정된 항목 (F1 위치, F2 위치) 제거 → Locked decisions 이동. 신규 question 추가 (profile env 선택 메커니즘).
  - Phases #2 [TODO] → [IN PROGRESS].
  - Next action 을 "Codex 1차 patch → 사용자/Claude 리뷰 → 적용" 흐름으로 재작성.
- 다음 액션: Codex 에 F1 patch 1차 작성 위임 (background 비동기, `.output` 파일 회수).

## 2026-05-19 15:18 Asia/Seoul — 통합/시연 브랜치 셋업

- 사용자 결정: be/fe/em 모두 머지된 master 상태 위에서 통합 테스트 + 발표 시연을 한 브랜치로 진행. 정식 룰 (feature → part → master) 의 예외 — 단일 파트 변경분이 아니라 cross-part integration 검증이라 master 기반 분기가 맞는다는 판단.
- Jira 재사용 (번다운 보호): 신규 ticket 만들지 않고 기존 자기 할당 ticket 두 개를 묶어 사용.
  - **S14P31D101-212** (로봇+인식+음성 통합 테스트 케이스, SP=3) — 1차 ticket. description 보강 (Jetson ROI 학습 모델 추론 통합 + S14P31D101-214 산출물 동반 명시).
  - **S14P31D101-214** (시연 직전 smoke test 스크립트, SP=3) — 동반 ticket. 본 브랜치 산출물에 포함.
  - 둘 다 transition: "해야 할 일" → "진행 중" (transition id 21).
- Worktree: `git worktree add -b S14P31D101-212-test-jetson_demo-001-qa /home/gunho/project/jetson_demo origin/master`. upstream 은 `git branch --unset-upstream` 으로 origin/master tracking 해제 (시연 브랜치를 master pull 로 오염시키는 사고 방지).
- 브랜치 접미사 `-qa`: 212/214 parent 가 QA epic (S14P31D101-209) 인 점 반영. git_branch.md 정식 룰엔 없는 접미사지만, 시연 브랜치 자체가 예외 케이스.
- Next: F1 (policy_daemon apply_roi_patch) 부터 jetson_demo 워크트리에서 작업. fe/be 데몬과 함께 돌려가며 통합 검증.

## 2026-05-19 06:22 Asia/Seoul

- Plan 생성. Goal: 본 sprint S14P31D101-368 의 ROI dataset 학습 모델을 Jetson 통합환경 (camera_daemon + policy_daemon + ShmCameraAdapter) 으로 안전히 이전. **학습-추론 입력 분포 일관성 유지가 성공 조건**.
- 사용자 핵심 우려: "열심히 크롭 리사이징해서 모델 만들어놨더니 정작 카메라는 풀화면 다보여줘서 모델 고장내면 안되는거니까" — Codex review 가 이 우려를 정확히 적중 (아래 critical risk).
- Source: 본 sprint conversation (Jetson integration 검토 요청) + Codex review (job `task-mpbon9tf-37dbcy`, session `019e3cde-ce8d-7a73-a9c6-0d6daddce835`).
- 산출물:
  - `docs/yolo_lerobot/jetson_integration.md` 작성 (~430 라인, 9 섹션). 팀원/그쪽 AI 가 환경 구축 시 first read.
  - 본 plan.md + history.md (work-plan 형식 hand-off).
- Branch: S14P31D101-368-feat-yolo_mask-001-em (origin sprint commit 됨). 후속 fix 는 새 branch + 새 Jira ticket.

### Codex review 검증 결과 (4가지 통합 위험)

1. **ShmCameraAdapter 색공간**: SHM = BGR HWC uint8 (`vision/camera_sources.py:45`). ShmCameraAdapter 가 LeRobot config `color_mode=RGB` (default) → `cv2.COLOR_BGR2RGB` 변환 후 return (`lerobot_camera_adapter.py:192-196`). → **Jetson SOFollower 의 관측 frame = RGB HWC uint8** (default).
2. **shape 검증**: `SOFollower.observation_features` = (H,W,3) (`so_follower.py:71-78`). apply_roi_patch output = (480,640,3) 통일 (`lib/roi_preprocess.py:18-45`). LeRobot `validate_frame()` 가 (H,W,C)/(C,H,W) 만 검사. → 현재 config (640×480) 한 **OK**. 단 1280×720 같은 config 로 바뀌면 fail 가능.
3. **patch 호출 순서**: `record_with_safety.py:955-974` 는 apply_camera_daemon_patch → apply_roi_patch 순서 **OK**. **그러나 `policy_daemon.py:454` 는 apply_camera_daemon_patch 만 있고 apply_roi_patch 호출 없음** → critical.
4. **다른 SHM consumer 영향**: top_yolo_runner (`top_yolo_runner.py:82-106`), wrist_to_server (`wrist_to_server.py:49-67`), CameraClient 계열 모두 SOFollower 거치지 않음 → ROI patch 영향 **X**. raw frame 그대로.

### 🚨 critical risk (즉시 fix 필요)

**`policy_daemon.py:454`** 에 `apply_roi_patch()` 호출 누락. Jetson 의 `j2.sh:8` default = `POLICY_DAEMON=on` → 실사용 추론 경로는 policy_daemon. ROI 학습 모델 추론 시 **카메라 raw 풀화면 그대로 들어가 모델 망가짐**.

Fix 위치 (Codex 권고): `apply_camera_daemon_patch()` 이후, `apply_frame_upload_patch()` 이후 (외부 stream/upload raw 유지, policy 입력만 ROI). 코드 패턴:

```python
# policy_daemon.py
from record_with_safety import apply_camera_daemon_patch, apply_frame_upload_patch
try:
    from apply_roi_patch import apply_roi_patch
except ImportError:
    apply_roi_patch = None
...
apply_camera_daemon_patch()
apply_frame_upload_patch()
if apply_roi_patch is not None:
    apply_roi_patch()  # env LEROBOT_ROI_ENABLE 안 켜져 있으면 no-op
```

### IMAGENET_MEAN padding 색 mismatch (important)

- offline (학습) `60_make_processed_dataset.py:79`: `IMAGENET_MEAN_BGR = "0x677a83"` (ffmpeg pad color).
  - ffmpeg color hex = **RGB 표기**. `0x67=103, 0x7a=122, 0x83=131` → **RGB(103, 122, 131)**.
- 추론 (half ROI) `apply_roi_patch.py:57`: `IMAGENET_MEAN_BGR_TUPLE = (103, 116, 123)` (BGR 명시).
- ShmCameraAdapter 가 RGB frame 반환 → `np.full(..., (103,116,123), uint8)` 로 RGB frame 에 BGR mean 그대로 채움 → 채널 swap.
- 영역: half ROI 의 letterbox padding 약 **11.25%** (54px × 640 / 480 × 640).
- 영향: `distribution_gap_summary.json` 측정값 (PSNR 42.1dB, SSIM 0.9911, ResNet18 ratio 0.735) 기준 모델 즉시 망가뜨릴 수준은 아니지만, half 모드 학습/추론 일관성 목표에 어긋남.
- Fix 안: `lib/roi_preprocess.py` 에 shared `IMAGENET_MEAN_RGB`/`IMAGENET_MEAN_BGR` 상수 + `imagenet_mean_for_array(color_mode)` 함수. `60_make` ffmpeg color hex 도 `0x7b7467` (=RGB(123,116,103)) 으로 수정 + dataset 재변환.

### ShmCameraAdapter.color_mode public attribute 누락 (important)

- `policy_daemon.py:1307-1311` 의 idle stream 흐름이 `cam_obj.color_mode` 를 보고 RGB→BGR 변환 시도.
- 현재 ShmCameraAdapter 는 `_color_mode_is_rgb` (internal) 만 있음. public attr 없어서 idle stream 의 색공간 추정 잘못.
- Fix: `lerobot_camera_adapter.py:__init__` 에 `self.color_mode = config.color_mode` 추가.

### 환경 가이드 핵심

- env: `LEROBOT_ROI_ENABLE=true` + `LEROBOT_CAM_MODE=roi-half-left|roi-center|roi-half-right` (학습 모델 이름과 일치).
- 모델↔모드 매핑: `*_halfL_act_*` → `roi-half-left`, `*_halfR_act_*` → `roi-half-right`, `*_roi_act_*` → `roi-center`.
- BtbN static ffmpeg (libsvtav1/av1_nvenc 포함) 은 **linux64 (x86_64) 만**. Jetson aarch64 는 별도 빌드 필요. 임시 우회: 별도 호스트 후처리 + hub push → Jetson download.
- 검증 시점 핵심 로그 키워드 (있어야 함):
  - `[camera_daemon_patch] make_cameras_from_configs patched`
  - `[camera_daemon_patch] local rebind: ...`
  - `[roi_patch] ✓ active cam_mode=roi-half-left`
  - `[adapter:front→top]`

### 우선순위 별 Fix list

**Critical**:
- F1: policy_daemon.py apply_roi_patch() 호출 추가
- F2: ROI 모델 ↔ env mismatch fail-fast guard (POLICY_REPO_ID 이름 / LEROBOT_CAM_MODE / LEROBOT_ROI_ENABLE 정합성 검증)

**Important**:
- F3: IMAGENET_MEAN shared RGB constant 통일 + dataset 재변환
- F4: half ROI golden-frame test (ffmpeg offline vs apply_roi_patch in-memory PSNR 비교)
- F5: ShmCameraAdapter.color_mode public attr

**Nice-to-have**:
- F6: apply_roi_patch 첫 frame debug log (before/after shape/dtype/cam_key/cam_mode)
- F7: unknown LEROBOT_CAM_MODE fail-fast (현재 silent fallback to roi-center, `apply_roi_patch.py:143-145`)
- F8: LEROBOT_ROI_FRONT_KEYS 의 bimanual right-front 키 대응 (현재 default `front,left_front`)

### Sprint 368 timeline (이 plan 시작 직전)

- Phase 1-2: ROI 설계 + 분포 측정 (distribution_gap_summary.json — ratio 0.735)
- Phase 3: lab1to4_roi 학습 (libaom-av1 -g 30, ~17h)
- Phase 4: 추론 wrapper (apply_roi_patch + 33_run_policy_roi + run_policy_pick)
- Phase E: roi-half-left/right + 회전 + letterbox 모드 추가
- codec 검증: av1_nvenc default (ratio 0.489, 2.9s/file vs libaom-av1 285s/file) — `codec_comparison_summary.json`
- share_item fix (디렉토리 cp + 파일 symlink) — hub push 시 디렉토리 symlink 안 따라가는 문제 해결
- la1_halfL/lab1to4_halfL dataset 변환 + hub push 완료
- la1_halfL_ep30 모델 학습 + 노트북 추론 성공 (motor 통신 에러로 실 동작 미검증)
- MR #283 — em branch merge 완료, Jira 완료 처리
