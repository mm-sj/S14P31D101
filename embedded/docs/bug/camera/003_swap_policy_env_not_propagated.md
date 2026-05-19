# 003 — swap_policy cache hit 시 os.environ 갱신 누락 → ROI 모드 swap 안 됨

작성시간: 2026-05-20T02:21:00+09:00
상태: resolved (uncommitted, 1줄 fix)

## 증상

- `load_policy` action 으로 hot-swap 했는데 ROI 모드가 갈아치워지지 않음.
- 구체:
  - boot profile = `kboard_create_bimanual` (masked_act, ROI off) 로 시작.
  - `{"action": "load_policy", "profile": "card_remove"}` 보냄 → 응답 `{"status": "loaded", "cache": "hit", "swap_ms": 0.8}`.
  - `status` 로 확인 시 `profile: "card_remove", arm_side: "left"` 정상 표시.
  - 하지만 `apply_roi_patch` 의 dynamic `_is_enabled()` 가 여전히 `False` → ROI 처리 안 됨 → halfL 학습 모델에 raw 풀화면 그대로 들어가 모델 동작 불가.

## 원인

`embedded/scripts/lerobot/runtime/policy_daemon.py:1293-1300` `DaemonState.swap_policy` 의 cache hit branch:

```python
runtime.policy = cached["policy"]
runtime.preprocessor = cached["preprocessor"]
runtime.postprocessor = cached["postprocessor"]
runtime.bridge = cached["bridge"]
runtime.env = cached["env"]                # ← runtime 내부만 갱신
runtime.cfg = cached["cfg"]
runtime.dataset_features = cached["dataset_features"]
runtime.profile = cached["profile"]
```

`runtime.env` 만 갱신하고 **`os.environ.update(cached["env"])` 호출 없음**.

문제: `apply_roi_patch` 의 dynamic 평가는 `os.environ.get("LEROBOT_ROI_ENABLE")` / `os.environ.get("LEROBOT_CAM_MODE")` 를 본다 (hot-swap 대응을 위해 매 호출마다 env 평가). swap 후에도 process env 에는 boot profile (kboard masked) 의 ROI 값 (없음) 그대로 남아있음 → `_is_enabled()` 가 False 반환 → ROI 우회.

비교: `PolicyRuntime.__init__` (라인 594) 은 정상적으로 `os.environ.update(self.env)` 호출. cold start (cache miss) 일 때만 그쪽 거치고 cache hit 시엔 그쪽 안 거치는 게 문제.

## 수정

`policy_daemon.py:1297` 의 pointer rebind 직후 1줄 추가:

```python
# atomic pointer rebind (robot 그대로!)
runtime.policy = cached["policy"]
...
runtime.profile = cached["profile"]

# process env 동기화 (boot 시 PolicyRuntime.__init__ 라인 594 와 같은 갱신).
# apply_roi_patch 의 dynamic _is_enabled()/_cam_mode() 가 os.environ 참조하므로
# swap 시 LEROBOT_ROI_ENABLE/LEROBOT_CAM_MODE 가 새 profile 값으로 반영되어야 함.
# 이게 없으면 cache hit swap 시 ROI 모드가 갈아치워지지 않는다.
os.environ.update(cached["env"])

# rebind 직후 reset 4종 ...
```

syntax check (`python3 -m py_compile`) PASS.

## 결과

검증은 process 안에서만 가능 (`/proc/<PID>/environ` 은 process start 시 env 만 보임 — `os.environ.update` 는 반영 X). 다음 두 가지로 확인:

1. **Standalone Python script** (`/tmp/verify_roi.py`): SHM 직접 read + `apply_roi_patch._half_crop_rotate_letterbox` 직접 호출 → `/tmp/roi_debug/standalone_*.png` 5장 생성. ROI 변환 logic 자체는 정상 동작 확인.
2. **실 inference run 시 자동 dump** (발표 흐름): `LEROBOT_ROI_DEBUG_DUMP_DIR=/tmp/roi_debug` 박힌 상태로 `run card_remove` 호출 시 `_maybe_dump_debug` 가 `HHMMSS_*_raw.png` / `_roi.png` / `_combined.png` 자동 저장. 떴으면 ROI patch 실제 동작 확인.

## 관련

- ROI 자동 추론 흐름 전체: [`docs/jetson_roi_integration/plan.md`](../../../../docs/jetson_roi_integration/plan.md)
- 함께 들어간 변경 (uncommitted 5 파일):
  - `policy_daemon.py` — `_auto_derive_roi_env_from_model` 신규 + swap_policy os.environ.update fix
  - `apply_roi_patch.py` — dynamic env 평가 + debug dump hook
  - `production/eval_card_remove.env` — POLICY_REPO_ID masked → halfL (release 와 동일)
- WIP commit 6994b58 + swap_policy fix 추가 commit 대기.
