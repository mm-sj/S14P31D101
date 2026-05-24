# 005 — _load_runtime_env subprocess 의 LEROBOT_ROI_* env 누수 (preload 연쇄 fail)

작성시간: 2026-05-20T04:43:00+09:00
상태: resolved (1줄 unset fix)

## 증상

3 모델 (wm_remove halfR + card_remove halfL + kboard roi) 통합 테스트 위해 production/eval_*.env 의 POLICY_REPO_ID 갱신 후 j2.sh 재시작. boot 시 첫 PolicyRuntime (kboard, roi-center) 정상 → preload 5개 모두 ROI mismatch raise:

```
preload[wm_remove]: error: RuntimeError: [roi_guard] ROI/model env mismatch:
  profile='wm_remove' model='ssafy-d101/wm_remove_m1_o1_halfR_act_b16_ep15...';
  got LEROBOT_ROI_ENABLE='true', LEROBOT_CAM_MODE='roi-center';
  expected LEROBOT_ROI_ENABLE='true', LEROBOT_CAM_MODE='roi-half-right' (user-right ROI model)

preload[kboard_creat]: error: RuntimeError: [roi_guard] ROI/model env mismatch:
  ... got LEROBOT_ROI_ENABLE='true', LEROBOT_CAM_MODE='roi-center';
  expected LEROBOT_ROI_ENABLE unset/false for non-ROI model
```

이상한 점: wm_remove 의 production env 에 `LEROBOT_CAM_MODE` 명시 안 했는데 `got CAM_MODE='roi-center'` — boot 시 kboard 가 박은 값이 어디서 새어들어옴.

## 원인

`policy_daemon.py:_load_runtime_env(profile)` 는 `subprocess.run(["bash", "-lc", script], env={**os.environ, ...})` 호출. **bash subprocess 가 부모 process 의 `os.environ` 전체 상속**.

흐름:
1. boot: `PolicyRuntime("kboard_create_bimanual")` → `_load_runtime_env` → kboard env dict → `_auto_derive_roi_env_from_model` → `LEROBOT_ROI_ENABLE=true`, `LEROBOT_CAM_MODE=roi-center` 박음 → `_validate_roi_env_guard` PASS → `os.environ.update(self.env)` 로 **process env 영구 갱신**.
2. preload[wm_remove]: `_load_to_cache` → `_load_runtime_env(wm_remove)` → bash subprocess 가 부모 `os.environ` 상속 → **이미 `LEROBOT_CAM_MODE=roi-center` 박혀있음** → wm_remove eval_*.env source 후에도 그 값 그대로 (eval_*.env 안 명시) → 반환된 env dict 에 `roi-center` 포함.
3. `_auto_derive_roi_env_from_model` 체크: `cam_already = env["LEROBOT_CAM_MODE"].strip() != ""` → True → **no-op (사용자 명시 우선)**.
4. `_validate_roi_env_guard`: wm_remove 모델 토큰 = halfR → expected `roi-half-right`, got `roi-center` → **mismatch raise**.

즉 **이전 profile 의 자동 추론 결과가 다음 profile 의 _load_runtime_env subprocess 에 누수** → auto_derive 가 "사용자 명시" 로 잘못 인식. 6개 profile preload 연쇄 fail.

비-ROI 모델 (kboard_creat / bm_remove / buds_remove masked_act) 도 같은 이유로 mismatch raise — 누수된 `roi-center` 가 masked 모델 (ROI off 기대) 와 mismatch.

## 수정

`policy_daemon.py:_load_runtime_env` 의 bash script 시작 부분에 LEROBOT_ROI_* 명시 unset 추가:

```diff
 script = r"""
 set -euo pipefail
 cd "$ROOT_DIR"
 export HF_LEROBOT_CALIBRATION="${HF_LEROBOT_CALIBRATION:-$ROOT_DIR/calibration/lerobot/shared}"
+# Reset ROI env so prior profile's auto-derived values don't leak (bug/camera/005).
+# host.local.env / eval_*.env 의 명시는 아래 source 가 다시 박으므로 leak 차단 전용.
+unset LEROBOT_ROI_ENABLE LEROBOT_CAM_MODE LEROBOT_ROI_FRONT_KEYS
 if [[ -f "$HOST_ENV" ]]; then
   set -a
   source "$HOST_ENV"
   set +a
 fi
```

unset 위치 = bash 시작 직후, host.local.env / robot.env / eval_*.env source **이전**. 명시 박은 값 (사용자가 host.local.env 또는 eval_*.env 에 직접 박은 LEROBOT_ROI_*) 은 source 가 다시 환경에 박으므로 보존. **process env 의 누수만 차단**.

syntax check (`python3 -m py_compile`) PASS.

## 결과

j2.sh 재시작 시 preload 6/6 success 예상:
- kboard (roi) → auto_derive roi-center ✓
- wm_remove (halfR) → auto_derive roi-half-right ✓ (이전엔 roi-center leak 으로 raise)
- card_remove (halfL) → auto_derive roi-half-left ✓
- bm_remove / buds_remove / kboard_creat (masked) → auto_derive no-op + validate PASS (ROI unset) ✓

## 관련

- Codex 권고 trap 1 (`docs/bug/camera/004_roi_swap_traps.md` Trap 1) 의 변형. 004 trap 1 = "토큰 형식 정규식 약함", 005 = "env inheritance 누수". 별개 root cause.
- swap_policy 의 `os.environ.update(cached["env"])` (003 fix) 가 cache hit 흐름에선 OK 단 boot/preload 흐름의 누수는 005 에서 차단.
- 함께 박은 변경:
  - production/eval_wm_remove.env: POLICY_REPO_ID → wm_remove_m1_o1_halfR_act ep15
  - production/eval_card_remove.env: POLICY_REPO_ID → card_remove_merged_halfL_act ep45
  - production/eval_kboard_create_bimanual.env: POLICY_REPO_ID → bkboard_m1_roi_merged_act ep10 (slash 두 개 typo → 단일 slash 로 fix)

## 잔여 trap (발표 후)

bug/camera/004 의 다른 trap (정규식 강화 / cached integrity guard / 단일팔 boot → 양팔 swap) 은 그대로 open.
