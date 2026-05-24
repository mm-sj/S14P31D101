# 004 — ROI 자동 추론 + swap_policy 의 3가지 trap (발표 후 hardening)

작성시간: 2026-05-20T03:17:00+09:00
상태: open (Codex `agentId a7c1d3459561216df` 권고, 발표 후 작업)

## 배경

`embedded/scripts/lerobot/runtime/policy_daemon.py` 의 ROI 자동 추론 (auto-derive) + `swap_policy` 흐름은 발표 D-2 시점 핵심 fix 와 함께 적용됨 (`docs/bug/camera/002, 003` 참조). Codex 리뷰가 시연 흐름 안전성을 확인하면서 별도로 짚어준 **3가지 운영 trap** — 발표 흐름엔 안 걸리지만 다른 사람이 코드 가져다 쓸 때 silent fail 가능.

## Trap 1 — ROI 토큰 형식 암묵적 + `_halfX_roi` typo 가 roi-center 로 잡힘

### 증상

모델 이름에 unknown half 토큰 (예: `halfX`, `halfM`) + `_roi_` 같이 있으면 raise 안 되고 `roi-center` 로 silent fallback.

### 원인

`policy_daemon.py:185-215` `_validate_roi_env_guard`:

```python
has_half_l = re.search(r"(^|_)halfl(?=_|$)", policy_name) is not None
has_half_r = re.search(r"(^|_)halfr(?=_|$)", policy_name) is not None
has_roi = re.search(r"(^|_)roi(?=_|$)", policy_name) is not None
has_unknown_half = re.search(r"(^|_)half[a-z0-9]*(?=_|$)", policy_name) is not None

if has_half_l and has_half_r:
    raise ...
expected_mode = None
if has_half_l:
    expected_mode = "roi-half-left"
elif has_half_r:
    expected_mode = "roi-half-right"
elif has_roi:
    expected_mode = "roi-center"   # ← `_roi_` 토큰 있으면 여기서 잡힘
elif has_unknown_half:              # ← 도달 X (`_roi_` 토큰에 막힘)
    raise ...
```

즉 모델 이름이 `foo_halfX_roi_act_b16` 같이 양쪽 토큰 다 들어가면 `has_roi=True` 우선 잡혀서 `roi-center` 로 자동 활성. unknown half 보호선 작동 안 함.

추가로 사용자 명시 형식도 암묵적:
- `halfL` / `halfR` / `roi` 만 인식 — `half-left`, `half_left`, `LEROBOT_ROI_ENABLE=1` 직접 박으면 mismatch raise.

### 수정 (제안)

`policy_name` 토큰 평가 순서를 strict 화:
1. 먼저 `has_unknown_half` (halfL/halfR 외의 half* 토큰) 검사 → raise
2. 그 후 `halfL`/`halfR`/`roi` 분기

또는 토큰 정규식을 `^(.*?_)?(halfl|halfr|roi)(_.*)?$` 처럼 한 번에 검증해서 unknown half 토큰을 명시적으로 reject.

env 입력값 normalization 도 추가:
- `LEROBOT_ROI_ENABLE` 인정값 확장: `{"1", "true", "yes", "y", "on"}` → enable, `{"0", "false", ...}` → disable.
- `LEROBOT_CAM_MODE` 대소문자/하이픈/언더스코어 normalize: `Half-Left` → `roi-half-left`.

### Risk

- 시연 production env (release `wm_remove/buds_remove/card_remove/kboard_create_bimanual`) 에는 unknown_half 토큰 없음 → 시연 영향 0.
- 향후 모델 이름에 `halfX_roi` 류 들어가면 silent miscrop.

## Trap 2 — `cached["env"]` integrity guard 없음

### 증상

`swap_policy` cache hit branch 가 cached env 의 정합성 재검증 없이 그대로 적용. 잘못된 cache entry 가 조용히 active 되어 ROI 모드 어긋남.

### 원인

`policy_daemon.py:1270-1300` `swap_policy` cache hit 분기:

```python
if profile in self.policy_cache:
    cache_status = "hit"
    cached = self.policy_cache[profile]
...
runtime.env = cached["env"]
...
os.environ.update(cached["env"])  # ← 003 fix 로 추가됨
```

cached 의 무결성 체크 없음:
- `cached["profile"] == profile` (요청한 profile 과 일치) — assertion 없음.
- `cached["env"]` 의 ROI 토큰이 여전히 `cached["env"]["POLICY_REPO_ID"]` 와 일치하는지 — 재검증 없음.

cache entry 가 어떤 식으로든 corrupted 되면 (예: preload 시 한 번 derive 후 그 사이 env 파일 수정), 그 잘못된 값이 그대로 active.

### 수정 (제안)

cache hit branch 라도 매번 `_validate_roi_env_guard(cached["env"], profile)` 재실행. 운영 비용 = 정규식 + dict lookup 몇 번 = ~µs. 안전 우선 권장.

```diff
                 if profile in self.policy_cache:
                     cache_status = "hit"
                     cached = self.policy_cache[profile]
+                    assert cached["profile"] == profile, f"cache entry mismatch: {cached['profile']} != {profile}"
+                    _validate_roi_env_guard(cached["env"], profile)
                 else:
```

### Risk

- 시연 D-2 흐름엔 cache corruption 가능성 낮음 (preload 후 정적). 운영 영향 0.
- 향후 hot-reload / SIGHUP 같은 env 갱신 흐름 추가 시 trap.

## Trap 3 — 단일팔 boot → 반대팔 swap 시 robot/camera 객체 재구축 안 됨

### 증상

boot profile 이 단일팔 (예: `card_remove` ARM_SIDE=left) 일 때, 반대팔 profile (예: `wm_remove` ARM_SIDE=right) 로 `load_policy` swap 하면:
- `runtime.env["ARM_SIDE"]` 는 right 로 갱신
- `os.environ["ARM_SIDE"]` 도 right (003 fix)
- 하지만 **robot object 자체는 boot 시 left arm 만 활성화된 상태 유지** (swap_policy 가 robot.disconnect()/reconnect() 안 함)

→ right arm 명령이 robot 에 전달 안 됨 / ARM_SIDE 단일 mismatch.

### 원인

`policy_daemon.py:1292-1300` swap 의 의도된 design:
```
# atomic pointer rebind (robot 그대로!)
```

"robot 그대로" = 의도된 design. policy/preprocessor/bridge 만 갈아치움. robot 객체는 보존. 단 boot 시 robot 이 "양팔 superset" 으로 떴어야 모든 single-arm profile swap 이 동작.

`host.local.env` 의 `POLICY_DAEMON_PROFILE=kboard_create_bimanual` (양팔 bimanual) 가 이 의도된 boot 조건. 단 다른 사람이 boot profile 을 단일팔로 박으면 trap.

### 수정 (제안)

방향 1 (방어): swap_policy 진입 시 `cached["env"]["ARM_SIDE"]` 와 `self.runtime.robot` 의 활성 arm side 비교. mismatch 면 raise + 명확한 안내 ("boot profile must be bimanual superset; got single-arm at boot").

방향 2 (자동 보정): swap 시 ARM_SIDE 변경 감지 → robot.disconnect() + 재빌드 (보통 1~3초). cache miss 흐름과 동일 비용.

방향 3 (운영 가이드): boot profile = bimanual 강제. `policy_daemon.py async_main()` 진입에서 `POLICY_DAEMON_PROFILE` 의 ARM_SIDE 가 "both" 아니면 warning 또는 raise.

### Risk

- 발표 D-2 흐름에서 `host.local.env` 이미 bimanual boot 박혀있음 → 시연 영향 0.
- 향후 boot profile 변경 시 silent miscommand.

## 우선순위 (발표 후)

1. **Trap 3** (방향 3 = 운영 가이드 + warning) — 가장 단순. boot profile 검증 1줄.
2. **Trap 2** (cache hit 시 _validate 재실행) — 운영 비용 ~µs, 안전 큰 효과.
3. **Trap 1** (정규식 강화 + 토큰 normalize) — 복잡도 약간 있음, silent miscrop 방어.

## 관련

- Codex 리뷰: `agentId a7c1d3459561216df` (SendMessage 로 후속 review)
- 함께 적용된 fix: `embedded/docs/bug/camera/002_*.md`, `embedded/docs/bug/camera/003_*.md`, `embedded/docs/bug/server/001_*.md`
- ROI 자동 추론 흐름 plan: `docs/jetson_roi_integration/plan.md`
