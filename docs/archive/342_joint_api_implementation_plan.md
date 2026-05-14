# S14P31D101-342 — Joint API 구현 계획 (v4.2)

**티켓**: S14P31D101-342
**브랜치**: `S14P31D101-342-joint-api`
**작성**: 2026-05-14 (v4) / **2차 갱신**: 2026-05-14 (v4.2, Codex 2차 리뷰 반영)
**전제 문서**: `docs/342_joint_api_handoff.md` (의사결정 history / Codex 위험 분석 / 정찰 결과 / §13 2차 리뷰 요약)

본 문서는 위 핸드오프 문서에서 확정된 v4.2 결정을 **실제 코드 변경 단위로** 풀어둔 작업 지시서. Phase 1→7 순서 그대로 따라가면 됨. 각 Phase 마다 (파일 / 함수 / 스니펫 / 검증) 명시.

## v4 → v4.2 변경 사항 (Codex 1차 + 2차 리뷰 반영)

| # | 위치 | 변경 |
|---|------|------|
| 1 | §4 inference_loop | `policy/pre/post.reset()` 명시 + 수동 frame dict 폐기 → `build_dataset_frame(prefix=OBSERVATION/ACTION)` 사용 |
| 2 | §5 swap_policy | dataset_features **재계산** + `make_policy` 호출 순서 단계 번호 명시 (ds_meta 빌드 **후** make_policy) |
| 3 | §3 dataset_features 헬퍼 | `_build_dataset_features(robot, policy_cfg, arm_side)` — bridge-facing schema 생성 (단팔 정책 → unprefixed schema) |
| 4 | §2/§5 validate_arm_side | heuristic ❌ → `observation.state.names` + `action.names` **exact match** |
| 5 | §5 swap statefulness | `_action_queue.clear()` 만으론 부족 → `policy.reset()` 으로 `temporal_ensembler` 등 ACT stateful 상태 통합 cover |
| 6 | §6 telemetry | `get_observation()` ❌ (20Hz × 3cams 부담) → 로컬 telemetry adapter 로 `.bus.sync_read` 캡슐화 |
| 7 | 부록 A | Phase 4 5~7h → 6~9h, Phase 5 2~3h → 4~5h. 합계 1.5~2일 → **2~2.5일** |
| 8 | 부록 D | 머지 게이트에 "real single-arm + real dual-arm policy metadata 정합성 통합 테스트 통과" 추가 |

---

## 0. 코드 변경 들어가기 전 준비

### 0.1 작업 위치

원본 폴더 `/home/gunho/S14P31D101` 에서 342 브랜치로 그대로 작업.
worktree 분리는 박소연/김건호 동시 코딩 시에만 필요 — 시연 5주 전 단계에서는 시간 분리로 충분.

```bash
cd /home/gunho/S14P31D101
git checkout S14P31D101-342-joint-api  # 이미 여기 있으면 생략
```

### 0.1b 같은 머신 HW 자원 (GPU/모터/카메라) 시간 분리

- 본 342 작업/회귀 중에는 학습자 데몬 stop 양해 (Slack 1줄)
- 학습자가 학습/녹화 돌리는 중에는 본 342 daemon stop

### 0.2 변경 영향 범위 — 학습자 영향 0 보장 룰

- `embedded/scripts/lerobot/runtime/*` — 본 작업 대상
- `embedded/scripts/lerobot/lib/*` — 본 작업 대상 (ARM_SIDE=both 확장)
- `embedded/config/lerobot/eval_*.env` — **기존 42개 불변**, 신규 `eval_TEMPLATE_both.env` + `scaffold_eval_env.py` 만 추가
- `embedded/scripts/lerobot/2*.sh`, `3*.sh` (학습/녹화 스크립트) — 건드림 X
- `embedded/.venv/.../lerobot/*` — **절대 직접 수정 X** (어댑터/wrapper 로만 우회)

### 0.3 commit 컨벤션

각 Phase 끝마다 commit 1개. 메시지 형식:
```
[S14P31D101-342] <phase 번호>: <한 줄 요약>
```
머지 X (양팔 모델 도착 + 학습자 합의까지 보류).

---

## Phase 1 — `POLICY_DAEMON_SOCKET` env 도입

**목적**: 학습자 데몬과 격리. 본 342 의 운영 데몬이 학습자 socket 을 unlink 하지 않게.
**예상 시간**: 30분
**별도 티켓 가능**: 본 342 머지 전이라도 먼저 머지 가능한 가벼운 변경. 시연 안정성 즉시 향상.

### 1.1 변경 파일

| 파일 | 라인 | 변경 |
|------|----|------|
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | 26 | env override 가능 |
| `embedded/network/server.py` | 22 | env override 가능 |

### 1.2 스니펫

**`policy_daemon.py:26`**:
```python
# Before
SOCKET_PATH = Path("/tmp/policy_daemon.sock")

# After
SOCKET_PATH = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))
```

**`network/server.py:22`**:
```python
# Before
POLICY_DAEMON_SOCKET = Path("/tmp/policy_daemon.sock")

# After
POLICY_DAEMON_SOCKET = Path(os.environ.get("POLICY_DAEMON_SOCKET", "/tmp/policy_daemon.sock"))
```

### 1.3 운영 — `j2.sh` / `run_master.py` 환경변수 추가

worktree 환경에서만 다른 path 쓰도록. 원본 working tree 의 학습자 데몬과 분리.

```bash
# /home/gunho/jabis-342/j2.sh 에서만
export POLICY_DAEMON_SOCKET=/tmp/policy_daemon_342.sock
```

### 1.4 검증

```bash
# Terminal 1 (원본 working tree, 학습자 시뮬)
cd /home/gunho/S14P31D101
unset POLICY_DAEMON_SOCKET
uv run python embedded/scripts/lerobot/runtime/policy_daemon.py &
ls -la /tmp/policy_daemon.sock        # 학습자 socket

# Terminal 2 (worktree, 본 342 데몬)
cd /home/gunho/jabis-342
export POLICY_DAEMON_SOCKET=/tmp/policy_daemon_342.sock
uv run python embedded/scripts/lerobot/runtime/policy_daemon.py &
ls -la /tmp/policy_daemon_342.sock    # 본 342 socket
ls -la /tmp/policy_daemon.sock        # 학습자 socket 그대로 살아있음 ✓
```

**완료 조건**: 두 socket 동시 존재. 한쪽 데몬 시작/종료가 반대쪽에 영향 0.

---

## Phase 2 — `scaffold_eval_env.py` + `eval_TEMPLATE_both.env`

**목적**: 학습자가 HF 에 정책 push 한 후, 박소연이 HF repo URL 1개로 eval env 자동 생성.
**예상 시간**: 1~2시간

### 2.1 신규 파일

| 파일 | 역할 |
|------|------|
| `embedded/scripts/lerobot/scaffold_eval_env.py` | HF policy config → eval env 생성기 |
| `embedded/config/lerobot/eval_TEMPLATE_both.env` | 양팔 정책 템플릿 (참고용 + scaffold 가 base 로 사용) |

### 2.2 `scaffold_eval_env.py` 스켈레톤

```python
#!/usr/bin/env python3
"""HF policy config.json → eval_*.env 자동 생성.

사용 예:
    uv run python embedded/scripts/lerobot/scaffold_eval_env.py \
        --policy ssafy-d101/buds_both_a1_act_b96_ep20_cs80_as40_lr75e6 \
        --task buds_both
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT_DIR = Path(__file__).resolve().parents[2]      # embedded/
CONFIG_DIR = ROOT_DIR / "config" / "lerobot"


def detect_arm_side(input_features: dict, repo_id: str) -> str:
    """단팔/양팔 + left/right 자동 감지.

    감지 우선순위:
      1. observation.state.shape[0] >= 12 → both
      2. observation.images 키 중 'left_*' / 'right_*' prefix → both
      3. wrist_left 만 있음 → left
      4. wrist_right 만 있음 → right
      5. repo_id 에서 '_left_' / '_right_' fallback
    """
    state_dim = input_features["observation.state"]["shape"][0]
    image_keys = [
        k.split("observation.images.")[1]
        for k in input_features
        if k.startswith("observation.images.")
    ]
    has_prefix = any(k.startswith(("left_", "right_")) for k in image_keys)

    if state_dim >= 12 or has_prefix:
        return "both"

    has_left  = "wrist_left"  in image_keys
    has_right = "wrist_right" in image_keys
    if has_left and not has_right:
        return "left"
    if has_right and not has_left:
        return "right"

    name = repo_id.lower()
    if "_left"  in name: return "left"
    if "_right" in name: return "right"

    raise ValueError(
        f"ARM_SIDE 자동 감지 실패. state_dim={state_dim}, image_keys={image_keys}. "
        "--arm-side left|right|both 로 명시 필요."
    )


def detect_camera_mode(input_features: dict) -> tuple[str, bool]:
    """CAMERA_MODE 문자열 + AUX_CAMERA_ARM_ENABLE bool 반환.

    CAMERA_MODE 값은 기존 eval_*.env 의 컨벤션 따라 'front_wrist_<side>' 형태.
    """
    image_keys = sorted(
        k.split("observation.images.")[1]
        for k in input_features
        if k.startswith("observation.images.")
    )
    aux_enable = any(k in image_keys for k in ("wrist_right", "right_wrist"))

    if image_keys == ["front", "wrist_left"]:
        return "front_wrist_left", False
    if image_keys == ["front", "wrist_right"]:
        return "front_wrist_right", False
    if set(image_keys) >= {"left_front", "left_wrist", "right_wrist"}:
        return "front_wrist_both", True
    # 그 외: 키 그대로 join (검증 시 사람이 보고 정정 가능)
    return "_".join(image_keys), aux_enable


def emit_env(args, config: dict) -> str:
    input_features = config["input_features"]
    arm_side = args.arm_side or detect_arm_side(input_features, args.policy)
    camera_mode, aux_enable = detect_camera_mode(input_features)

    suffix = args.policy.split("/")[-1]

    return f"""# Auto-generated by scaffold_eval_env.py
# Source: {args.policy}
# 검증: scaffold 가 자동 감지한 ARM_SIDE / CAMERA_MODE 가 학습 시 의도와
#       일치하는지 확인하세요. daemon boot 시 validate_arm_side() 가 한 번 더 검증함.

# === Policy (auto) ===
POLICY_REPO_ID={args.policy}
POLICY_TYPE={config['type']}
ARM_SIDE={arm_side}
SINGLE_TASK={args.task}

# === Camera (auto from input_features) ===
CAMERA_MODE={camera_mode}
AUX_CAMERA_ARM_ENABLE={'true' if aux_enable else 'false'}
AUX_CAMERA_ARM_SIDE=opposite
AUX_CAMERA_ARM_HOLD=false
AUX_CAMERA_SETUP_WAIT_S=4

# === Eval Dataset ===
EVAL_DATASET_REPO_ID=
EVAL_DATASET_PREFIX=ssafy-d101/eval_{suffix}
PUSH_EVAL_TO_HUB=false

# === 실행 기본값 ===
FPS=30
NUM_EPISODES=1
EPISODE_TIME_S=300
RESET_TIME_S=8
EVAL_CAMERA_BACKEND=direct
MANAGE_ZMQ_RELAYS=false

# === 로깅 ===
EVAL_LOG_DIR=outputs/policy_eval_logs
EVAL_DEBUG_TIMING=true
EVAL_DEBUG_ACTIONS=true
EVAL_ACTION_LOG_EVERY=10
EVAL_ACTION_LOG_SNAPSHOT_EVERY=30
EPISODE_REMINDER_INTERVAL_S=5
EPISODE_WARN_AFTER_S=20

# === 안전 ===
AUTO_REST_MOVES=false
REST_MAX_START_DELTA_DEG=0
REST_MAX_FOLLOWING_ERROR_DEG=20
"""


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--policy", required=True)
    p.add_argument("--task",   required=True)
    p.add_argument("--arm-side", choices=["left", "right", "both"], default=None)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    config_path = hf_hub_download(args.policy, "config.json")
    config = json.load(open(config_path))
    content = emit_env(args, config)

    suffix = args.policy.split("/")[-1]
    out_path = CONFIG_DIR / f"eval_{suffix}.env"

    if args.dry_run:
        print(content)
        return 0

    if out_path.exists():
        print(f"⚠️  이미 존재: {out_path}. 덮어쓰지 않음. 수동 확인 후 진행.")
        return 2

    out_path.write_text(content)
    print(f"✅ 생성됨: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### 2.3 `eval_TEMPLATE_both.env` (참고용)

`scaffold_eval_env.py` 출력과 동일 형식. 학습자/박소연 모두 양팔 정책 env 가 어떻게 생겼는지 한 눈에 보는 용도. scaffold 가 실제로 사용하지는 않음 (내부 string).

### 2.4 검증

**케이스 A: 기존 단팔 right 정책 (`mouse_right`) — config 받아서 검증**
```bash
uv run python embedded/scripts/lerobot/scaffold_eval_env.py \
    --policy ssafy-d101/mouse_right_o1_act_b96_ep30_cs80_as40_lr75e6 \
    --task mouse_right --dry-run
```
**기대 출력**:
- `ARM_SIDE=right`
- `CAMERA_MODE=front_wrist_right`
- `AUX_CAMERA_ARM_ENABLE=false`

**케이스 B: 기존 단팔 left 정책 (`card_left`)**
```bash
uv run python embedded/scripts/lerobot/scaffold_eval_env.py \
    --policy ssafy-d101/card_left_o1_act_b64_ep20_cs80_as40_lr5e5 \
    --task card_left --dry-run
```
**기대 출력**:
- `ARM_SIDE=left`
- `CAMERA_MODE=front_wrist_left`
- 기존 `eval_card_left_o1_act_b64_ep20_cs80_as40_lr5e5.env` 와 핵심 필드 일치

**케이스 C: 양팔 정책 (학습 완료 후)**
- 학습자가 push 한 후 dry-run 으로 확인
- `ARM_SIDE=both`, `CAMERA_MODE=front_wrist_both`, `AUX_CAMERA_ARM_ENABLE=true` 기대

**완료 조건**: 케이스 A/B 가 기존 손 작성 env 와 일치 (운영 파라미터 default 제외).

---

## Phase 3 — `bi_so_follower` 운영 어댑터 + camera key normalization

**목적**: daemon 이 ARM_SIDE 와 무관하게 항상 `bi_so_follower` 로 양팔 robot 빌드. 카메라 SHM 어댑터가 prefixed 키 지원.
**예상 시간**: 2~3시간

### 3.1 변경 파일

| 파일 | 변경 |
|------|------|
| `embedded/vision/lerobot_camera_adapter.py` | `LEROBOT_TO_DAEMON_ID` 매핑 확장 |
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | `_build_robot_cameras` 양팔 분기 추가 |
| `embedded/scripts/lerobot/lib/common_env.sh` | `resolve_selected_side` 가 `both` accept |

### 3.2 `lerobot_camera_adapter.py` 매핑 확장

```python
# Before (28-33)
LEROBOT_TO_DAEMON_ID = {
    "front":       "top",
    "wrist_left":  "arm-left",
    "wrist_right": "arm-right",
}

# After
LEROBOT_TO_DAEMON_ID = {
    # 단팔 모드 (기존)
    "front":       "top",
    "wrist_left":  "arm-left",
    "wrist_right": "arm-right",
    # 양팔 모드 (bi_so_follower 가 자동 prefix 부여한 키)
    "left_front":  "top",         # bi_so_follower 가 left_arm 에 'front' 카메라 붙임
    "left_wrist":  "arm-left",
    "right_wrist": "arm-right",
    # right_front 는 시연 셋업에 없음 (28_record_bimanual 참고)
}
```

**왜**: bi_so_follower 가 자식 arm 의 camera config 키를 prefix 해서 노출 (`bi_so_follower.py:78-86`). 28_record_bimanual 패턴(`left arm: front+wrist`, `right arm: wrist`)을 그대로 따라가면 `left_front/left_wrist/right_wrist` 3개 키가 나옴.

### 3.3 `_build_robot_cameras` 양팔 분기

```python
def _build_robot_cameras(env: dict[str, str]) -> str:
    arm_side = env.get("ARM_SIDE", "left")
    if arm_side == "both":
        return _build_bi_so_cameras(env)
    return _build_single_arm_cameras(env)


def _build_bi_so_cameras(env: dict[str, str]) -> str:
    """양팔 robot 카메라 config 생성.

    28_record_bimanual 패턴 따름:
      - left arm:  front + wrist (RealSense + V4L2)
      - right arm: wrist 만 (V4L2)

    bi_so_follower 가 자동으로 left_/right_ prefix 붙임.
    """
    # 기존 _build_robot_cameras 로직 재사용해서 단팔 dict 만든 후
    # bi_so_follower 의 nested config 형태로 변환.
    # 실제 출력은 --robot.left_arm_config.cameras=... + --robot.right_arm_config.cameras=...
    # 형태로 2개의 인자가 됨 (28_record_bimanual_task_session.sh:345-346 참고).
    # 함수 시그니처/반환을 (left_cameras_json, right_cameras_json) 튜플로 변경 필요.
    ...

def _build_single_arm_cameras(env: dict[str, str]) -> str:
    """기존 단팔 robot 카메라 config 생성 (현재 _build_robot_cameras 로직 그대로)."""
    ...
```

**주의**: 반환 타입이 바뀌면 `_config_args` 도 양팔 분기 필요. `--robot.cameras=...` 단일 → `--robot.left_arm_config.cameras=... --robot.right_arm_config.cameras=...`.

### 3.4 `_config_args` 양팔 분기

```python
def _config_args(env: dict[str, str], dataset_repo_id: str) -> list[str]:
    arm_side = env.get("ARM_SIDE", "left")
    if arm_side == "both":
        return _config_args_bimanual(env, dataset_repo_id)
    return _config_args_single(env, dataset_repo_id)


def _config_args_bimanual(env: dict[str, str], dataset_repo_id: str) -> list[str]:
    left_cams, right_cams = _build_bi_so_cameras(env)
    return [
        "--robot.type=bi_so_follower",
        f"--robot.id={env['ROBOT_ID']}",
        f"--robot.left_arm_config.port={env['ARM_LEFT_ROBOT_PORT']}",
        f"--robot.right_arm_config.port={env['ARM_RIGHT_ROBOT_PORT']}",
        f"--robot.left_arm_config.use_degrees=true",
        f"--robot.right_arm_config.use_degrees=true",
        f"--robot.left_arm_config.cameras={left_cams}",
        f"--robot.right_arm_config.cameras={right_cams}",
        # 정책 / dataset / 공통은 단팔과 동일
        f"--policy.path={env['POLICY_REPO_ID']}",
        f"--dataset.repo_id={dataset_repo_id}",
        # ... (단팔 _config_args 와 동일)
    ]
```

**참조**: `28_record_bimanual_task_session.sh:335-347` 의 CLI 인자 패턴 그대로.

### 3.5 `resolve_selected_side` 가 `both` accept

```bash
# embedded/scripts/lerobot/lib/common_env.sh
resolve_selected_side() {
  local requested="${1:-${ARM_SIDE:-}}"
  case "$requested" in
    left|right|both) echo "$requested"; return 0 ;;
    *) return 1 ;;
  esac
}
```

`policy_daemon.py:103` 의 에러 메시지도 갱신:
```python
echo "policy daemon requires one side: ARM_SIDE=left|right|both" >&2
```

### 3.6 `_build_dataset_features` 헬퍼 (v4.2 신규)

**Codex 2차 리뷰 보강 #2**: 단팔 정책이 양팔 robot 위에서 돌 때, dataset features 는 정책이 기대하는 **bridge-facing schema** 여야 함. 양팔 robot 의 raw features (`left_xxx` prefix) 그대로 쓰면 frame validation reject (`lerobot_dataset.py:1182`).

기존 `PolicyRuntime.__init__:295-306` 에 inline 으로 있던 features 빌드 로직을 **별도 헬퍼로 추출** — Phase 5 의 swap_policy 에서도 재호출.

```python
# policy_daemon.py 신규 모듈 함수
def _build_dataset_features(robot, policy_cfg, arm_side: str, video: bool) -> dict:
    """정책의 bridge-facing schema 에 맞는 dataset_features 생성.

    - arm_side='both'  : robot.observation_features / action_features 그대로 (passthrough)
    - arm_side='left'  : raw left_* 키에서 prefix 떼고 단팔 schema 로 변환
    - arm_side='right' : 좌우 대칭
    """
    from lerobot.scripts import lerobot_record

    if arm_side == "both":
        obs_features    = robot.observation_features
        action_features = robot.action_features
    elif arm_side in ("left", "right"):
        prefix = f"{arm_side}_"
        obs_features = {
            k.removeprefix(prefix): v
            for k, v in robot.observation_features.items()
            if k.startswith(prefix)
        }
        # 카메라 키 rename (Phase 4 bridge 와 동일 규칙)
        # left_front → front, left_wrist → wrist_left, right_wrist → wrist_right
        # (camera key normalization 은 Phase 4 bridge 의 CAM_BIMANUAL_TO_SINGLE 와 같은 테이블 사용)
        action_features = {
            k.removeprefix(prefix): v
            for k, v in robot.action_features.items()
            if k.startswith(prefix)
        }
    else:
        raise ValueError(f"unknown arm_side: {arm_side}")

    # lerobot_record.combine_feature_dicts / aggregate_pipeline_dataset_features
    # 호출은 PolicyRuntime.__init__ 의 295-306 패턴 그대로
    return lerobot_record.combine_feature_dicts(
        lerobot_record.aggregate_pipeline_dataset_features(
            pipeline=self.teleop_action_processor,
            initial_features=lerobot_record.create_initial_features(action=action_features),
            use_videos=video,
        ),
        lerobot_record.aggregate_pipeline_dataset_features(
            pipeline=self.robot_observation_processor,
            initial_features=lerobot_record.create_initial_features(observation=obs_features),
            use_videos=video,
        ),
    )
```

`PolicyRuntime.__init__` 도 이 헬퍼 사용하도록 수정:
```python
self.dataset_features = _build_dataset_features(
    self.robot, self.cfg.policy, self.env["ARM_SIDE"], self.cfg.dataset.video
)
```

### 3.7 검증

```bash
# Daemon boot with ARM_SIDE=both (양팔 정책 도착 전이라도 카메라 빌더 검증 가능)
export ARM_SIDE=both
export POLICY_DAEMON_PROFILE=<bimanual_profile_when_ready>
uv run python embedded/scripts/lerobot/runtime/policy_daemon.py
```

**완료 조건**:
- daemon 이 ARM_SIDE=left/right/both 셋 다 시작 성공
- bi_so_follower 일 때 `robot.cameras` 가 `{left_front, left_wrist, right_wrist}` 노출
- camera adapter SHM 매핑 OK (실제 프레임 받음)
- `_build_dataset_features` 단위 테스트: arm_side 별 schema 정확히 생성 (단팔은 unprefixed, 양팔은 raw)

---

## Phase 4 — Bridge 레이어 + `record_loop` 우회

**가장 큰 작업.** §6-4 우회 비용. preprocessor/postprocessor/policy.reset/dataset frame append 모두 직접 구현.
**예상 시간**: 5~7시간

### 4.1 신규 파일

| 파일 | 역할 |
|------|------|
| `embedded/scripts/lerobot/runtime/bridge.py` | 정책 ↔ bi_so_follower 양방향 키 변환 |
| `embedded/scripts/lerobot/runtime/inference_loop.py` | record_loop 우회한 직접 inference 루프 |

### 4.2 `bridge.py` 스켈레톤

```python
"""정책 ↔ bi_so_follower 양방향 키 변환.

- 양팔 robot 이 내놓는 observation: {"left_xxx", "right_xxx", "left_front", ...}
- 정책이 기대하는 observation:
    - 단팔 left  정책: {"xxx (모터)", "front", "wrist_left"}
    - 단팔 right 정책: {"xxx (모터)", "front" or none, "wrist_right"}
    - 양팔     정책: {"left_xxx", "right_xxx", "left_front", "left_wrist", "right_wrist"}

핵심 룰 (Q3-b 결정):
    단팔 정책 inference 중 반대편 팔은 "현재 위치 hold".
    bridge.process_action 이 last_robot_state 받아서 반대편 키를 그대로 채움.
"""
from __future__ import annotations
from typing import Protocol


# 양팔 robot 의 카메라 키 → 단팔 정책의 카메라 키 매핑.
# Phase 3 의 LEROBOT_TO_DAEMON_ID 와 다른 방향 (정책 입력 정규화 용도).
CAM_BIMANUAL_TO_SINGLE = {
    "left":  {"left_front": "front",  "left_wrist":  "wrist_left"},
    "right": {                        "right_wrist": "wrist_right"},
}


class Bridge(Protocol):
    arm_side: str

    def process_observation(self, obs: dict) -> dict: ...
    def process_action(self, action: dict, last_robot_state: dict) -> dict: ...


class PassthroughBridge:
    """ARM_SIDE=both — observation/action 변환 없음."""
    arm_side = "both"
    def process_observation(self, obs): return obs
    def process_action(self, action, last_robot_state): return action


class SingleArmBridge:
    """ARM_SIDE=left or right — prefix 떼기/붙이기 + 반대편 hold."""

    def __init__(self, arm_side: str):
        assert arm_side in ("left", "right")
        self.arm_side = arm_side
        self._prefix = f"{arm_side}_"
        self._other_prefix = f"{'right' if arm_side == 'left' else 'left'}_"
        self._cam_rename = CAM_BIMANUAL_TO_SINGLE[arm_side]

    def process_observation(self, obs: dict) -> dict:
        result = {}
        for key, value in obs.items():
            # 카메라 키 변환 (left_front → front 등)
            if key in self._cam_rename:
                result[self._cam_rename[key]] = value
                continue
            # 모터 키 변환 (left_shoulder_pan.pos → shoulder_pan.pos)
            if key.startswith(self._prefix):
                result[key[len(self._prefix):]] = value
            # 반대편 키는 정책에 안 보냄 (drop)
        return result

    def process_action(self, action: dict, last_robot_state: dict) -> dict:
        """정책 출력 (unprefixed) → 양팔 robot 명령 (prefixed) + 반대편 hold."""
        result = {}
        # 활성 팔: 정책 출력에 prefix 부여
        for key, value in action.items():
            result[self._prefix + key] = value
        # 반대편 팔: 직전 측정값 그대로 (= 현재 위치 hold)
        for key, value in last_robot_state.items():
            if key.startswith(self._other_prefix):
                result[key] = value
        return result


def make_bridge(arm_side: str) -> Bridge:
    if arm_side == "both":
        return PassthroughBridge()
    if arm_side in ("left", "right"):
        return SingleArmBridge(arm_side)
    raise ValueError(f"unknown ARM_SIDE: {arm_side}")
```

### 4.3 `inference_loop.py` 스켈레톤 (v4.2 — Codex BLOCKER Q1 fix 반영)

**v4 → v4.2 변경**:
1. 에피소드 시작 시 `policy.reset()` + `preprocessor.reset()` + `postprocessor.reset()` 명시 호출 (lerobot_record.py:331-335 패턴)
2. 수동 `frame = {...}` dict 빌더 폐기 → `lerobot.scripts.lerobot_record.build_dataset_frame(..., prefix=OBSERVATION/ACTION)` 사용
3. `dataset.add_frame(frame, task=...)` → `task` 를 frame 안에 포함 (lerobot_dataset.py:1171-1192 정식 signature)
4. ACT fastpath patch (`record_with_safety.py:118-162`) 가 select_action 호출 시 자동 동작 — 별도 호출 X, 다만 통합 테스트로 회귀 확인

```python
"""record_loop 우회. policy.select_action 직접 호출 + bridge 적용 + dataset frame 저장.

lerobot.scripts.lerobot_record.record_loop (control_utils.py:100-113, lerobot_record.py:331-367)
가 했던 것 중 우리가 직접 해야 하는 일:
  -. 에피소드 시작 시 policy/pre/post.reset() (← v4.2 BLOCKER fix)
  1. observation 수집 (robot.get_observation)
  2. observation processor 적용 (이미지 정규화 등)
  3. bridge.process_observation (← 본 작업 신규)
  4. build_dataset_frame(OBSERVATION) — 정식 frame 빌더 (← v4.2 BLOCKER fix)
  5. preprocessor 적용 (정책 입력 정규화 + tensor/device 변환)
  6. policy.select_action (ACT fastpath patch 자동 적용)
  7. postprocessor 적용 (정책 출력 denormalization)
  8. bridge.process_action (← 본 작업 신규)
  9. robot.send_action
 10. build_dataset_frame(ACTION) + dataset.add_frame (← v4.2 BLOCKER fix)
 11. 30 Hz timing 유지
 12. E-STOP / events 체크
"""
from __future__ import annotations
import time
import torch
from contextlib import nullcontext

from .bridge import Bridge


def run_inference(
    *,
    robot,
    policy,
    bridge: Bridge,
    preprocessor,
    postprocessor,
    robot_observation_processor,
    dataset,
    fps: int,
    control_time_s: float,
    single_task: str,
    estop_check,  # callable() -> bool
    device,
    use_amp: bool,
) -> dict:
    """30 Hz inference 루프. record_loop 의 핵심 책무만 재구현."""
    from lerobot.scripts.lerobot_record import build_dataset_frame
    from lerobot.constants import OBS_STR, ACTION  # 또는 lerobot 의 실제 prefix 상수

    # === 에피소드 시작 reset (v4.2 BLOCKER Q1 fix) ===
    policy.reset()
    preprocessor.reset()
    postprocessor.reset()

    interval = 1.0 / fps
    steps_total = int(control_time_s * fps)
    last_robot_state: dict[str, float] = {}

    for step in range(steps_total):
        t_start = time.perf_counter()

        if estop_check():
            return {"status": "estop"}

        # 1. observation 수집 (bi_so_follower 가 raw bimanual keys 반환)
        obs_raw = robot.get_observation()
        # last_robot_state 갱신: motor keys 만 (다음 tick 의 반대편 hold 용)
        last_robot_state = {
            k: v for k, v in obs_raw.items()
            if not (k.startswith("observation.images") or "image" in k.lower())
        }

        # 2. observation processor (이미지 색공간 변환 등)
        obs_processed = robot_observation_processor(obs_raw)

        # 3. bridge: 양팔 raw → 정책 기대 키 (단팔이면 prefix 떼기 + 반대편 drop)
        obs_for_policy = bridge.process_observation(obs_processed)

        # 4. build_dataset_frame (OBSERVATION) — lerobot 정식 frame 빌더
        obs_frame = build_dataset_frame(obs_for_policy, prefix=OBS_STR)

        # 5. preprocessor (정규화 + tensor/device 이동)
        obs_normalized = preprocessor(obs_frame)

        # 6. select_action — ACT fastpath patch (record_with_safety.py:118-162) 가
        #    여기서 자동 동작. queue 비었을 때만 이미지 preprocess.
        with torch.inference_mode(), (
            torch.autocast(device_type=device.type) if device.type == "cuda" and use_amp else nullcontext()
        ):
            action_raw = policy.select_action(obs_normalized)

        # 7. postprocessor (denormalize + dict 변환)
        action_denorm = postprocessor(action_raw)

        # 8. bridge: 정책 출력 → robot 명령 (prefix 부여 + 반대편 hold)
        action_for_robot = bridge.process_action(action_denorm, last_robot_state)

        # 9. robot 전송
        sent = robot.send_action(action_for_robot)

        # 10. build_dataset_frame (ACTION) + add_frame (task 는 frame 안에 포함)
        action_frame = build_dataset_frame({**sent}, prefix=ACTION)
        full_frame = {**obs_frame, **action_frame, "task": single_task}
        dataset.add_frame(full_frame)

        # 11. timing
        elapsed = time.perf_counter() - t_start
        if elapsed < interval:
            time.sleep(interval - elapsed)

    return {"status": "done"}
```

**주의 사항** (구현 시):
- `OBS_STR`, `ACTION` 상수 위치는 lerobot 버전마다 다를 수 있음. 실제 import path 는 `record_loop` 안에서 사용된 곳 참고 (lerobot_record.py:353-367).
- `build_dataset_frame` 의 signature 도 lerobot 버전에 맞춰 확인. 위 스니펫은 일반적인 패턴.
- ACT fastpath patch 가 `predict_action` 을 patch 하는데, 본 inference_loop 는 `policy.select_action` 을 **직접** 호출하므로 patch 우회 가능성 있음. **반드시 ACT fastpath 와의 정합성 확인** (Phase 4 검증 항목).

### 4.4 `PolicyRuntime.run` 의 record_loop 호출 교체

```python
# policy_daemon.py:455-503 의 run() 메서드 안에서
# record_loop(...) 호출을 inference_loop.run_inference(...) 로 교체

from .bridge import make_bridge
from .inference_loop import run_inference

class PolicyRuntime:
    def __init__(self, profile: str) -> None:
        # ... 기존 초기화 ...
        self.bridge = make_bridge(self.env["ARM_SIDE"])
        # validate_arm_side 는 Phase 5 에서 추가
    
    def run(self, task_id: str = "daemon") -> dict[str, str]:
        # ... 기존 dataset 생성 / event 셋업 ...
        try:
            with VideoEncodingManager(dataset):
                result = run_inference(
                    robot=self.robot,
                    policy=self.policy,
                    bridge=self.bridge,
                    preprocessor=self.preprocessor,
                    postprocessor=self.postprocessor,
                    robot_observation_processor=self.robot_observation_processor,
                    robot_action_processor=self.robot_action_processor,
                    dataset=dataset,
                    fps=self.cfg.dataset.fps,
                    control_time_s=self.cfg.dataset.episode_time_s,
                    single_task=self.cfg.dataset.single_task,
                    estop_check=_estop_seen,
                    device=self.cfg.policy.device,
                    use_amp=self.cfg.policy.use_amp,
                )
                if result["status"] == "estop":
                    return result
                dataset.save_episode()
            # ... rest pose 이동 (기존 그대로) ...
        # ... 예외 처리 (기존 그대로) ...
```

### 4.5 검증 (이 phase 가 가장 위험)

**검증 순서 (1단계라도 실패하면 중단)**:

1. **bridge 단위 테스트** (`tests/test_bridge.py` 신규)
   - PassthroughBridge: 입력 obs/action 그대로 반환
   - SingleArmBridge("left"): `left_*` 키 → unprefixed, `right_*` 키는 drop. action 출력에 `left_` prefix + `right_*` 는 last_state 그대로
   - SingleArmBridge("right"): 좌우 대칭

2. **단팔 정책 회귀** — 기존 운영 정책으로 inference_loop 결과 record_loop 결과와 일치 확인
   - `desk_clear_left_a1_*` 를 단팔 robot (= `so_follower`, ARM_SIDE=left) 로 inference_loop 돌림
   - action 시퀀스가 기존 record_loop 결과와 동일 (또는 동일 분포)

3. **단팔 정책 + 양팔 robot 통합** — bi_so_follower 위에서 단팔 정책
   - `desk_clear_left_a1_*` + ARM_SIDE=left + bi_so_follower
   - 왼팔만 움직이고 오른팔은 시작 자세 그대로 (현재 위치 hold) ✓

4. **양팔 정책 통합** (양팔 모델 도착 후)
   - `buds_both_*` + ARM_SIDE=both + bi_so_follower
   - 양팔 동시 동작

**완료 조건**: 위 4단계 전부 pass. 1~3 은 양팔 모델 도착 전에라도 가능.

---

## Phase 5 — `load_policy` socket 명령 + `validate_arm_side`

**목적**: 핫스왑 명령 추가. robot disconnect 없이 policy 객체만 교체. ARM_SIDE 정합성 검증.
**예상 시간**: 2~3시간

### 5.1 변경 파일

| 파일 | 변경 |
|------|------|
| `embedded/scripts/lerobot/runtime/policy_daemon.py` | `_handle_client` 에 `"load_policy"` action 추가, `validate_arm_side` 함수 추가, `DaemonState.swap_policy` 메서드 추가 |
| `embedded/network/server.py` | BE 에서 데몬에 `load_policy` 명령 보내는 API 추가 (있다면) |
| `be/app/...` | (BE 영역, 박소연 본업) BE 라우트 추가 |

### 5.2 `validate_arm_side` 함수 (v4.2 — Codex RISK Q3 fix, exact match)

**v4 → v4.2 변경**: heuristic (state_dim >= 12) ❌ → `observation.state.names` + `action.names` exact match. Codex 가 우려한 false positive 케이스 (custom 12D 단팔, prefix 누락 양팔, single `left_*` 카메라 키만 있는 경우 등) 모두 차단.

```python
# policy_daemon.py 안

class ArmSideMismatch(ValueError):
    pass


# SO-ARM101 의 표준 모터 6개 (Phase 3 의 _build_dataset_features 와 동일 소스)
SO_ARM_MOTORS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")

# 허용 schema 3종 — daemon 이 받아주는 dataset key 집합
ALLOWED_STATE_NAMES = {
    "left":  {f"{m}.pos" for m in SO_ARM_MOTORS},
    "right": {f"{m}.pos" for m in SO_ARM_MOTORS},
    "both":  {f"left_{m}.pos"  for m in SO_ARM_MOTORS} | {f"right_{m}.pos" for m in SO_ARM_MOTORS},
}
ALLOWED_ACTION_NAMES = ALLOWED_STATE_NAMES  # 같은 룰


def validate_arm_side(arm_side: str, policy, ds_meta) -> None:
    """ARM_SIDE env 선언 vs policy/dataset 실측 schema exact match.

    state_dim heuristic 폐기 (Codex 2차 리뷰 Q3 fix). 단팔/양팔 모두 motor 이름 집합으로
    정확히 비교. 불일치 시 ArmSideMismatch fail-fast.

    Args:
        arm_side: env 선언값 ("left" | "right" | "both")
        policy:   make_policy() 결과
        ds_meta:  warm_dataset.meta (motor names 의 진실 소스)
    """
    if arm_side not in ALLOWED_STATE_NAMES:
        raise ArmSideMismatch(f"ARM_SIDE={arm_side!r} 지원 안 함 (left|right|both 만)")

    # observation.state.names + action.names 가 진실 소스
    state_names  = set(ds_meta.features["observation.state"]["names"])
    action_names = set(ds_meta.features["action"]["names"])

    expected_state  = ALLOWED_STATE_NAMES[arm_side]
    expected_action = ALLOWED_ACTION_NAMES[arm_side]

    if state_names != expected_state:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 와 dataset observation.state.names 불일치.\n"
            f"  expected: {sorted(expected_state)}\n"
            f"  got:      {sorted(state_names)}"
        )
    if action_names != expected_action:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 와 dataset action.names 불일치.\n"
            f"  expected: {sorted(expected_action)}\n"
            f"  got:      {sorted(action_names)}"
        )

    # 추가: 카메라 키도 sanity 체크 (선택)
    image_keys = {k for k in policy.config.input_features if k.startswith("observation.images.")}
    has_prefix = any(
        k.split("observation.images.")[1].startswith(("left_", "right_"))
        for k in image_keys
    )
    if arm_side == "both" and not has_prefix:
        raise ArmSideMismatch(
            f"ARM_SIDE=both 인데 카메라 키에 left_/right_ prefix 없음: {image_keys}"
        )
    if arm_side in ("left", "right") and has_prefix:
        raise ArmSideMismatch(
            f"ARM_SIDE={arm_side} 인데 카메라 키에 prefix 있음: {image_keys}"
        )
```

호출 위치 2곳:
1. `PolicyRuntime.__init__` 안, `make_policy` 직후 (boot 시 검증)
   ```python
   validate_arm_side(self.env["ARM_SIDE"], self.policy, warm_dataset.meta)
   ```
2. `DaemonState.swap_policy` 안, Step 6 (swap 시 검증) — 위 5.3 스니펫 참조

### 5.3 `DaemonState.swap_policy` 메서드 (v4.2 — Codex BLOCKER Q2 + RISK Q4 fix)

**v4 → v4.2 변경**:
1. **호출 순서 명시** (Codex 2차 보강 #1): `make_policy` 는 ds_meta 빌드 **후**. 잘못된 순서면 ds_meta 없는 상태로 make_policy 호출 → policy 입출력 features 유도 실패 (`factory.py:456-472`)
2. **dataset_features 재계산** (Codex 1차 BLOCKER Q2): Phase 3 의 `_build_dataset_features` 헬퍼 재호출 — 단팔/양팔 정책마다 features schema 다름
3. **reset() 명시 호출** (Codex 1차 RISK Q4): `new_policy.reset()` + `new_pre.reset()` + `new_post.reset()` — `_action_queue.clear()` 만으론 `temporal_ensembler` (modeling_act.py:213-253) 안 비워짐. `policy.reset()` 이 둘 다 통합 cover

```python
class DaemonState:
    # ... 기존 init ...

    async def swap_policy(self, profile: str) -> dict[str, Any]:
        """robot disconnect 없이 policy + bridge + preprocessor/postprocessor 만 교체.

        호출 순서 (v4.2 Codex 2차 보강 #1 — 절대 순서 바꾸지 말 것):
          Step 1. 새 profile env 로드
          Step 2. 새 cfg 파싱
          Step 3. _build_dataset_features(...) 로 bridge-facing features 재계산
          Step 4. warm_dataset 생성 (Step 3 의 features 사용)
          Step 5. make_policy(cfg, ds_meta=warm_dataset.meta)
          Step 6. validate_arm_side (policy schema 실측 ↔ ARM_SIDE)
          Step 7. make_pre_post_processors
          Step 8. new_policy.reset() / new_pre.reset() / new_post.reset()  ← Q4 fix
          Step 9. 기존 policy 정리 (cuda empty_cache) + atomic swap
        """
        async with self.lock:
            if self.runtime is None:
                return {"status": "error", "msg": "runtime not initialized"}

            self.ready.clear()  # swap 중 inference/telemetry 차단
            try:
                # === Step 1. 새 profile env 로드 ===
                new_env = _load_runtime_env(profile)
                new_env["ROBOT_CAMERAS"] = (
                    new_env.get("ROBOT_CAMERAS_DIRECT") or _build_robot_cameras(new_env)
                )

                # === Step 2. 신규 cfg 파싱 (robot 재빌드 X — CLI 인자만 만듦) ===
                warm_repo_id = _make_dataset_repo_id(new_env, "daemon_warm_swap")
                new_cfg = _parse_record_config(_config_args(new_env, warm_repo_id))

                # === Step 3. dataset_features 재계산 (Q2 BLOCKER fix) ===
                # 단팔↔양팔 swap 시 schema 가 달라지므로 매번 새로 빌드.
                new_features = _build_dataset_features(
                    self.runtime.robot,
                    new_cfg.policy,
                    new_env["ARM_SIDE"],
                    new_cfg.dataset.video,
                )

                # === Step 4. warm_dataset 생성 (새 features 적용) ===
                warm_dataset = LeRobotDataset.create(
                    new_cfg.dataset.repo_id, new_cfg.dataset.fps,
                    root=new_cfg.dataset.root,
                    robot_type=self.runtime.robot.name,
                    features=new_features,  # ← Step 3 결과 사용 (Q2 fix)
                    use_videos=new_cfg.dataset.video,
                    image_writer_processes=new_cfg.dataset.num_image_writer_processes,
                    image_writer_threads=new_cfg.dataset.num_image_writer_threads_per_camera * len(self.runtime.robot.cameras),
                    batch_encoding_size=new_cfg.dataset.video_encoding_batch_size,
                    vcodec=new_cfg.dataset.vcodec,
                    streaming_encoding=new_cfg.dataset.streaming_encoding,
                    encoder_queue_maxsize=new_cfg.dataset.encoder_queue_maxsize,
                    encoder_threads=new_cfg.dataset.encoder_threads,
                )
                try:
                    # === Step 5. make_policy (Step 4 의 ds_meta 사용) ===
                    new_policy = await asyncio.to_thread(
                        lerobot_record.make_policy, new_cfg.policy, ds_meta=warm_dataset.meta
                    )

                    # === Step 6. validate_arm_side (fail-fast) ===
                    validate_arm_side(new_env["ARM_SIDE"], new_policy, warm_dataset.meta)

                    # === Step 7. make_pre_post_processors ===
                    new_pre, new_post = lerobot_record.make_pre_post_processors(
                        policy_cfg=new_cfg.policy,
                        pretrained_path=new_cfg.policy.pretrained_path,
                        dataset_stats=lerobot_record.rename_stats(
                            warm_dataset.meta.stats, new_cfg.dataset.rename_map
                        ),
                        preprocessor_overrides={
                            "device_processor": {"device": new_cfg.policy.device},
                            "rename_observations_processor": {"rename_map": new_cfg.dataset.rename_map},
                        },
                    )

                    # === Step 8. reset() 명시 호출 (Q4 RISK fix) ===
                    # policy.reset() 이 ACT 의 _action_queue / temporal_ensembler 둘 다 비움
                    # (modeling_act.py:92-98). _action_queue.clear() 만으론 부족.
                    new_policy.reset()
                    new_pre.reset()
                    new_post.reset()

                finally:
                    warm_dataset.finalize()

                # === Step 9. 기존 policy 정리 + atomic swap (robot 은 그대로!) ===
                old_policy = self.runtime.policy
                del old_policy
                torch.cuda.empty_cache()

                self.runtime.policy        = new_policy
                self.runtime.preprocessor  = new_pre
                self.runtime.postprocessor = new_post
                self.runtime.bridge        = make_bridge(new_env["ARM_SIDE"])
                self.runtime.cfg           = new_cfg
                self.runtime.env           = new_env
                self.runtime.profile       = profile
                self.runtime.dataset_features = new_features  # ← Step 3 결과 보관

                return {
                    "status":   "loaded",
                    "profile":  profile,
                    "arm_side": new_env["ARM_SIDE"],
                }
            except ArmSideMismatch as exc:
                return {"status": "error", "reason": "arm_side_mismatch", "msg": str(exc)}
            except Exception as exc:
                logger.exception("swap_policy failed")
                return {"status": "error", "reason": type(exc).__name__, "msg": str(exc)}
            finally:
                self.ready.set()  # swap 종료 (성공/실패 무관)
```

**중요한 부작용 명시**:
- swap 실패 시 (Step 5/6/7 어디서든 예외) 기존 runtime 그대로 유지 → robot 계속 운영
- Step 8 의 reset() 들은 **swap 직후 1회**, 추가로 **각 에피소드 시작 시 inference_loop 내부에서도** 호출 (Phase 4.3 의 inference_loop 시작 reset 과 정합)

### 5.4 `_handle_client` 에 `"load_policy"` 추가

```python
async def _handle_client(reader, writer, state):
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
        request = json.loads(raw.decode())
        action = request.get("action")

        if action == "run":
            profile = str(request.get("policy_name") or ... )
            runtime = await state.get_runtime(profile)
            async with state._run_lock:
                response = await asyncio.to_thread(runtime.run, str(request.get("task_id") or "daemon"))

        elif action == "load_policy":                    # ← 신규
            profile = str(request.get("profile") or request.get("policy_name") or "")
            if not profile:
                response = {"status": "error", "msg": "profile required"}
            else:
                response = await state.swap_policy(profile)

        elif action == "status":                          # ← 보너스: 현재 상태 조회
            response = {
                "status": "ok",
                "profile": state.runtime.profile if state.runtime else None,
                "arm_side": state.runtime.env.get("ARM_SIDE") if state.runtime else None,
                "ready": state.ready.is_set(),
            }

        else:
            response = {"status": "error", "msg": f"unsupported action: {action!r}"}
    except Exception as exc:
        logger.exception("Socket request failed")
        response = {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}

    writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
    await writer.drain()
    writer.close()
    await writer.wait_closed()
```

### 5.5 검증

```bash
# Terminal 1: 데몬 시작
export ARM_SIDE=both
export POLICY_DAEMON_PROFILE=desk_clear_left_a1_act_b96_ep20_*
uv run python embedded/scripts/lerobot/runtime/policy_daemon.py

# Terminal 2: socket 명령으로 hot-swap
echo '{"action":"status"}' | nc -U /tmp/policy_daemon.sock
# → {"status":"ok", "profile":"desk_clear_left_a1_...", "arm_side":"left", "ready":true}

echo '{"action":"load_policy","profile":"mouse_right_o1_act_b96_ep30_*"}' | nc -U /tmp/policy_daemon.sock
# → {"status":"loaded", "profile":"mouse_right_o1_...", "arm_side":"right"}
# robot 은 그대로 connected (양팔 ready 유지)

# Fail-fast 검증: ARM_SIDE 불일치 시도
# eval_FAIL_TEST.env 에 일부러 ARM_SIDE=both, POLICY_REPO_ID=<단팔 정책> 설정
echo '{"action":"load_policy","profile":"FAIL_TEST"}' | nc -U /tmp/policy_daemon.sock
# → {"status":"error", "reason":"arm_side_mismatch", "msg":"..."}
# 기존 정책 그대로 유지 (status 명령으로 재확인)
```

**완료 조건**: swap 1~3초, robot disconnect 0회, fail-fast 동작 확인.

---

## Phase 6 — 통합 회귀 + 텔레메트리 양팔 동시

**목적**: §6-1~7 의 위험 전부 해결됐는지 운영 시나리오로 회귀. `_joint_stream_loop` 도 양팔 동시 sync_read 로 갱신.
**예상 시간**: 3~4시간

### 6.1 텔레메트리 어댑터 + `_joint_stream_loop` 양팔 동시 (v4.2 — Codex RISK Q5 fix)

**v4 → v4.2 변경**:
- 1차 리뷰: `.bus.sync_read` 직접 = lerobot 내부 API
- 2차 리뷰: `robot.get_observation()` 도 카메라 읽음 (`so_follower.py:178-194`) → 20Hz × 3cams 부담
- **타협**: `.bus.sync_read` 를 **로컬 telemetry adapter** 로 캡슐화. lerobot 버전업 시 1곳만 수정.

신규 파일: `embedded/scripts/lerobot/runtime/telemetry_adapter.py`

```python
"""텔레메트리 전용 모터 위치 read. 카메라 부담 없이 20Hz 송출용.

lerobot 내부 API (`robot.bus.sync_read`) 의존을 본 파일 하나에 격리.
lerobot 버전업 시 이 함수만 수정.
"""
from __future__ import annotations


def read_joint_positions(robot) -> dict[str, float]:
    """현재 모터 위치만 dict 로 반환. 카메라는 안 건드림.

    bi_so_follower → {"left_xxx.pos", "right_xxx.pos", ...}
    so_follower    → {"xxx.pos", ...}
    """
    # BiSOFollower: 양팔 분리 read
    if hasattr(robot, "left_arm") and hasattr(robot, "right_arm"):
        left_present  = robot.left_arm.bus.sync_read("Present_Position")
        right_present = robot.right_arm.bus.sync_read("Present_Position")
        return {
            **{f"left_{k}":  float(v) for k, v in left_present.items()},
            **{f"right_{k}": float(v) for k, v in right_present.items()},
        }
    # SOFollower fallback (단팔 robot)
    present = robot.bus.sync_read("Present_Position")
    return {k: float(v) for k, v in present.items()}
```

**`_joint_stream_loop` 갱신** (`policy_daemon.py:593-669`):

```python
async def _joint_stream_loop(state: DaemonState, interval: float = 0.05):
    """20Hz 양팔 텔레메트리 송출. ARM_SIDE 와 무관 (bi_so_follower 항상 ready)."""
    import websockets
    from datetime import datetime, timezone
    from .telemetry_adapter import read_joint_positions

    ws_uri = "ws://127.0.0.1:9000/ws"

    while True:
        try:
            await state.ready.wait()
            runtime = state.runtime
            if runtime is None or not getattr(runtime.robot, "is_connected", False):
                await asyncio.sleep(0.5)
                continue

            async with websockets.connect(ws_uri) as ws:
                logger.info(f"Joint stream connected to {ws_uri}")
                last_hb_time = 0.0

                while True:
                    await state.ready.wait()
                    runtime = state.runtime
                    if runtime is None or not getattr(runtime.robot, "is_connected", False):
                        break

                    try:
                        # === v4.2 Q5 fix: telemetry_adapter 사용 (카메라 부담 X) ===
                        positions = await asyncio.to_thread(read_joint_positions, runtime.robot)

                        # bi_so_follower 결과 → FE 가 기대하는 {"left": ..., "right": ...} 분리
                        joint_data = {
                            "left":  _build_joint_entry(positions, prefix="left_"),
                            "right": _build_joint_entry(positions, prefix="right_"),
                        }

                        payload = {
                            "type": "joint_state",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "data": joint_data,
                        }
                        await ws.send(json.dumps(payload, ensure_ascii=False))
                    except Exception:
                        pass

                    # heartbeat (5초마다)
                    now = asyncio.get_event_loop().time()
                    if now - last_hb_time >= 5.0:
                        try:
                            await ws.send(json.dumps({"type": "heartbeat"}, ensure_ascii=False))
                        except Exception:
                            pass
                        last_hb_time = now

                    await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug(f"Joint stream ws connection error: {e}")
            await asyncio.sleep(2.0)


def _build_joint_entry(positions: dict[str, float], prefix: str) -> dict:
    """양팔 통합 positions dict → FE 의 한쪽 팔 entry 형식 변환."""
    return {
        "angles": [
            positions.get(f"{prefix}shoulder_pan", 0.0),
            positions.get(f"{prefix}shoulder_lift", 0.0),
            positions.get(f"{prefix}elbow_flex", 0.0),
            positions.get(f"{prefix}wrist_flex", 0.0),
            positions.get(f"{prefix}wrist_roll", 0.0),
            0.0,
        ],
        "gripper": positions.get(f"{prefix}gripper", 0.0),
    }
```

**효과**:
- Phase 3 에서 daemon 이 항상 bi_so_follower 빌드 → `_joint_stream_loop` 의 ARM_SIDE 분기 불필요. 양팔 robot positions 를 항상 양팔 dict 로 송출 (반대편 0.0 패딩 제거)
- `.bus.sync_read` 직접 접근의 lerobot 버전업 영향은 `telemetry_adapter.py` 1곳만으로 격리
- `get_observation()` 의 카메라 read 부담 회피 (20Hz × 3cams 의 SHM read 매번 안 함)

### 6.2 회귀 시나리오

| # | 시나리오 | 기대 결과 |
|---|---------|----------|
| 1 | daemon boot, ARM_SIDE=left, 단팔 정책 (`desk_clear_left_*`) | 시작 OK, validate_arm_side pass, 왼팔 inference 동작 |
| 2 | 시나리오 1 + `load_policy mouse_right_*` swap | swap 1~3초, ARM_SIDE 정합성 검증 통과, 오른팔 inference 동작 (왼팔 hold) |
| 3 | swap 후 텔레메트리 | 양팔 동시 실측값 송출 (왼팔 0.0 패딩 아님) |
| 4 | ARM_SIDE 불일치 swap 시도 | fail-fast, 기존 정책 유지 |
| 5 | E-STOP 중 swap 시도 | swap 거부 또는 ready=false 로 차단 |
| 6 | 양팔 정책 도착 후 swap (`buds_both_*`) | swap OK, 양팔 동시 동작 |

### 6.3 학습자(김건호) 시연 안전성 확인

- 본 342 worktree daemon ↔ 학습자 daemon 동시 실행 시 socket 충돌 없음 (Phase 1)
- 본 342 worktree 가 학습자 dataset/config 영역 안 건드림 (`embedded/config/lerobot/eval_*.env` 신규만 추가)

---

## Phase 7 — FE gripper clamp (별도 소형 티켓, 본 342 와 분리)

**목적**: 핸드오프 §4 의 gripper 105% 디스플레이 버그 fix. ACT action 경로 영향 X — display only.

### 7.1 변경

`fe/src/components/<gripper표시 컴포넌트>.tsx` 안:
```tsx
const displayGripper = Math.max(0, Math.min(100, gripper));
```

### 7.2 검증

FE 빌드 후 브라우저에서 풀 오픈 시 100 표시 (105% 안 나옴), 풀 클로즈 시 0 표시.

---

## 부록 A — 작업 순서 권고 (v4.2 갱신 일정)

박소연 본인 페이스 기준 권고. v4 → v4.2 에서 Phase 4/5 시간 증가 (Codex BLOCKER fix 비용).

| 일차 | Phase | 시간 | 비고 |
|------|------|----|------|
| 1 (오전) | 1, 2, 7 | ~3h | 소형 phase 모음. 별도 소형 티켓으로 머지 가능 |
| 1 (오후) | 3 | 2~3h | bi_so_follower 빌더 통일 + `_build_dataset_features` 헬퍼 (v4.2 신규) |
| 2 (전일) | 4 | **6~9h** | bridge + record_loop 우회. v4.2: reset() + build_dataset_frame + ACT fastpath 검증 |
| 2 (저녁) | 5 (Step 1~7) | 2~3h | swap_policy 골격 + validate_arm_side exact match |
| 3 (오전) | 5 (Step 8~9) | 1~2h | reset() 호출 + atomic swap + cuda empty_cache |
| 3 (오후) | 6 | 3~4h | telemetry adapter + 양팔 동시 송출. 양팔 모델 도착 시 통합 회귀 |

**합계**: 17~24h ≈ **2~2.5일 풀타임** (v4 견적 1.5~2일 → v4.2 BLOCKER fix 로 증가).

**HW 검증 시간 별도** (Codex 2차 리뷰 schedule risk 지적):
- 단팔 회귀 (Phase 4 4단계) ≈ 2~3h
- 양팔 통합 회귀 (Phase 6 시나리오 6) ≈ 2~3h (양팔 모델 도착 의존)
- 총 HW 검증 4~6h 추가 필요. **머지 직전 일정에 반영**.

## 부록 B — 위험 완화 체크리스트 (v4.2 갱신)

### Codex 1차 리뷰 위험 (handoff §6, 핸드오프 문서 기준)

| 위험 (handoff §6) | 완화 | 검증 phase |
|-----|------|------|
| §6-1 핫스왑 부재 | Phase 5 swap_policy + policy.reset() + cuda empty | Phase 5 시나리오 2 |
| §6-2 슬라이서 자동화 | Phase 2 scaffold + Phase 5 validate_arm_side (exact match v4.2) | Phase 5 시나리오 4 |
| §6-3 prefix mismatch | Phase 4 SingleArmBridge | Phase 6 시나리오 1 |
| §6-4 record_loop 우회 비용 | Phase 4 inference_loop + reset 3종 + build_dataset_frame (v4.2) | Phase 4 회귀 2단계 |
| §6-5 socket 충돌 | Phase 1 env override | Phase 1 검증 |
| §6-6 swap 중 free-fall | Phase 5 robot disconnect 안 함 | Phase 6 시나리오 2 (robot.is_connected 유지) |
| §6-7 camera key mismatch | Phase 3 LEROBOT_TO_DAEMON_ID 확장 + `_build_dataset_features` arm_side 분기 | Phase 3 검증 |

### Codex 2차 리뷰 위험 (handoff §13, v4 → v4.2 추가 보강)

| 위험 (handoff §13) | 완화 | 검증 phase |
|------|------|------|
| Q1 inference_loop 책무 누락 | Phase 4: policy/pre/post.reset() + build_dataset_frame + ACT fastpath 정합성 | Phase 4 회귀 1~4단계 |
| Q2 dataset_features frozen | Phase 3: `_build_dataset_features` 헬퍼 추출 + Phase 5: Step 3 에서 swap 마다 재호출 | 부록 D 머지 게이트 4 |
| Q2 swap_policy 순서 | Phase 5: Step 1~9 단계 번호 명시 (make_policy 는 ds_meta 빌드 후) | Phase 5 시나리오 2 |
| Q3 ARM_SIDE heuristic | Phase 5: validate_arm_side exact match (`observation.state.names` + `action.names`) | Phase 5 시나리오 4 |
| Q4 swap statefulness | Phase 5 Step 8: `new_policy.reset()` 이 ACT `_action_queue` + `temporal_ensembler` 통합 cover | Phase 5 시나리오 2 |
| Q5 telemetry lerobot 내부 API | Phase 6: `telemetry_adapter.py` 로 `.bus.sync_read` 격리 (`get_observation` 의 카메라 부담 회피) | Phase 6 검증 |
| 스케줄 risk | 부록 A: HW 검증 4~6h 별도 명시. 부록 D: 머지 게이트 4 = real metadata 통합 테스트 | 머지 직전 |

## 부록 C — 본 342 가 만지는 / 안 만지는 파일 (v4.2)

박소연이 코드 진입 전에 체크용. 학습자 영향 여부를 파일별로 명시.

### 🟢 신규 추가 (6개) — 새로 만들 파일. 기존 파일 영향 0.

| # | 파일 | Phase | 학습자 영향 |
|---|------|------|----------|
| 1 | `embedded/scripts/lerobot/scaffold_eval_env.py` | 2 | 없음 (CLI 도구) |
| 2 | `embedded/scripts/lerobot/runtime/bridge.py` | 4 | 없음 (daemon 전용) |
| 3 | `embedded/scripts/lerobot/runtime/inference_loop.py` | 4 | 없음 (daemon 전용) |
| 4 | `embedded/scripts/lerobot/runtime/telemetry_adapter.py` | 6 | 없음 (daemon 전용) |
| 5 | `embedded/config/lerobot/eval_TEMPLATE_both.env` | 2 | 없음 (참고용) |
| 6 | `embedded/tests/test_bridge.py` | 4 (선택) | 없음 (테스트) |

### 🟡 기존 파일 수정 (4개) — 박소연이 건드려도 되는지 체크 대상

| # | 파일 | Phase | 학습자가 import? | 변경 규모 | 안전 근거 |
|---|------|------|------------|---------|----------|
| 1 | `embedded/scripts/lerobot/runtime/policy_daemon.py` | 1,3,4,5,6 | ❌ | **대형** | grep 으로 학습자 스크립트 import 없음 확인. daemon 전용 파일 |
| 2 | `embedded/network/server.py` | 1 | (BE) | 1줄 | `POLICY_DAEMON_SOCKET` env 추가, default 동일 → 기존 동작 100% |
| 3 | `embedded/scripts/lerobot/lib/common_env.sh` | 3 | (env 헬퍼) | 3줄 | `resolve_selected_side` 가 `both` accept 추가. 기존 left/right 동작 동일 |
| 4 | `embedded/vision/lerobot_camera_adapter.py` | 3 | (vision) | 4줄 | `LEROBOT_TO_DAEMON_ID` 에 prefixed 키 추가만. 기존 키 그대로 |

### 🔴 학습자가 import 하지만 본 342 는 **절대 안 건드림** (5개)

박소연이 코드 진입 후 실수로 만지지 않게 주의. 만약 만져야 할 일 생기면 별도 의논.

| 파일 | 학습자 사용처 |
|------|------------|
| `embedded/scripts/lerobot/runtime/record_with_safety.py` | `20_record_pen.sh`, `28_record_bimanual_task_session.sh`, `32_run_policy.sh` |
| `embedded/scripts/lerobot/runtime/record_with_safety_local.py` | 위 스크립트의 x86 폴백 |
| `embedded/scripts/lerobot/runtime/teleoperate_with_safety.py` | `10_run_teleop.sh` |
| `embedded/scripts/lerobot/runtime/replay_with_safety.py` | `31_replay_pen.sh` |
| `embedded/scripts/lerobot/runtime/gripper_safety.py` | 위 safety 래퍼들이 import |

### 🔵 별도 티켓 (본 342 외, FE 영역)

- `fe/src/.../gripper표시.tsx` — Phase 7, display clamp 1줄. **본 342 와 분리 commit**.

### ⚫ 절대 건드림 X — lerobot 라이브러리 내부

- `embedded/.venv/lib/python3.10/site-packages/lerobot/**` — 패키지 직접 수정 금지. 어댑터/wrapper 로만 우회.

---

## 부록 D — 머지 정책 (v4.2 — Codex 2차 리뷰 게이트 추가)

본 342 브랜치는 다음 **4개 조건 모두** 만족 전에는 em / master 머지 X:
1. 양팔 ACT 모델 도착 + 박소연 회귀 (Phase 6 시나리오 6) 통과
2. 학습자(김건호) 시연 안전성 합의 (학습자 데몬 격리 회귀)
3. 시연 리허설 1회 이상 통과
4. **(v4.2 신규)** real single-arm + real dual-arm policy 각 1개 이상으로 **dataset_features 정합성 통합 테스트 통과** — Codex 2차 리뷰 Q2 게이트
   - 단팔 정책 1개 (예: `desk_clear_left_a1_*`) → swap_policy 호출 → Step 3 의 features 가 unprefixed schema 로 생성됨 확인 → inference 1 에피소드 무사 완료
   - 양팔 정책 1개 (학습자가 push 한 첫 양팔) → swap_policy 호출 → Step 3 features 가 prefixed schema 로 생성됨 확인 → inference 1 에피소드 무사 완료
   - 두 정책 사이 핫스왑 → robot disconnect 0, dataset frame validation reject 0

별도 소형 티켓 (Phase 1, 7) 은 본 342 와 분리해서 먼저 머지 가능. 시연 안정성 즉시 향상 효과.

### Codex 2차 리뷰 최종 판정 (handoff §13 요약)

| 항목 | 판정 | 비고 |
|------|------|------|
| 구현 시작 | ✅ GO | worktree 격리 안에서 |
| em / master 머지 | ⛔ NO-GO | 위 4조건 모두 만족 후 |
| 일정 (2~2.5일) | ⚠️ 코드는 plausible, HW 검증 포함 시 tight | 부록 A 의 HW 검증 시간 별도 |
| 김건호 협의 0 | ❌ 너무 강함 | "schema 3종 명시 + fail-fast" 가 정확. handoff §11 갱신 |

---

**문서 history**
- 2026-05-13: v3 계획서 (handoff §5 에 보존)
- 2026-05-14: Codex 1차 검증 → v4 계획 (handoff §6/§11/§12)
- 2026-05-14: 본 구현 계획 문서 분리 — Phase 1~7 상세 spec (v4)
- 2026-05-14: **v4.2 갱신** — Codex 2차 리뷰 GO 받음. BLOCKER 2 + RISK 3 fix + 2차 보강 4 반영. handoff §13 + 본 문서 §2/§3/§5/§6 + 부록 A/B/C/D 갱신
