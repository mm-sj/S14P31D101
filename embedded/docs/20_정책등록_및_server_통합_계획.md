# 20. 정책 등록 및 server 통합 계획 (v2)

> **변경**: v1은 `network/server.py`가 비어있다는 전제로 작성됐으나, 실제 server.py(351줄)는 이미 `32_run_policy.sh`를 subprocess로 호출하는 구조로 통합되어 있음. v2는 그 사실을 반영해 작업 범위를 재정의함.

최근 갱신 시점 브랜치: `S14P31D101-329-feat-network_lerobot-002-em`

## 1. 목표

- 학습된 LeRobot ACT 정책을 **현재 server.py 호출 모델 위에서 안전하게 실행**할 수 있게 만든다.
- 본인 영역(eval profile, scripts wrapper, robot/, ActRuntime)을 정리하고, server.py 측 변경이 필요한 경계점은 팀원 PR로 협의한다.
- AI 팀이 요구한 정책 등록 시스템(`POST /api/actions/register`)은 별도 단계로 분리.

첫 검증 모델: `ssafy-d101/buds_left_o1_act_no_wrist_right_data_b16_20000_cs100_as25_lr5e5`

## 2. 담당 분리

**내 담당:**
- `scripts/lerobot/` 정책 실행/녹화 스크립트 (32_run_policy.sh 본체 포함 — shared 자산이라 변경 시 팀원에 영향 보고)
- `config/lerobot/eval_*.env`, `record.env`, `train.env`, `robot.env*`
- `config/lerobot/robot.env.example` 동기화 (AGENTS.md 룰)
- `robot/imitation.py`, `robot/arm_controller.py` (현재 0줄, Path B 채택 시 작성)
- `gpu/act_runtime.py` Protocol (lifecycle 메서드 보강 필요 시)

**내 담당 아님:**
- `network/server.py` — 팀원 작성 본체. 직접 수정 X.
- `network/ws_publisher.py`, `network/client.py`
- `gpu/arbiter.py`, `gpu/monitor.py`, `gpu/state.py`, `gpu/client.py`

**경계 (팀원 PR 필요 — 합의 후 진행):**
- `network/server.py:37-60` `MODE_STEPS` dict — mode_switch 시퀀스에 신규 모델을 넣을 때 수정 필요
- `gpu/policy_runner.py:19-27` `POLICY_MAP` — 일반 action에 신규 모델 매핑할 때 수정 필요
- `network/server.py:71` 32_run_policy.sh 직접 호출을 wrapper(33_*) 호출로 바꾸려면 server.py 변경
- `network/server.py:195-205` lifespan에 `gpu_arbiter.set_act_runtime(act)` 주입 (Path B 한정)

## 3. 현재 상태 진단 (사실 기반)

### 3.1 server.py 정책 호출 경로 두 갈래

| 경로 | 트리거 | 호출 흐름 | 코드 위치 |
|---|---|---|---|
| mode_switch | `command + action="mode_switch"` | `MODE_STEPS[target]` 순차 → `_run_policy_step` → `bash 32_run_policy.sh <profile>` subprocess | server.py:65-131, 348-352 |
| 일반 action | `command + action ∈ {tap, pick_and_place, ...}` | `_execute_policy` → `gpu.policy_runner.run_policy(action, target, arm)` → `bash 32_run_policy.sh` subprocess | server.py:214-235, 354-355, policy_runner.py:55-123 |

둘 다 결국 **32_run_policy.sh를 subprocess로 호출**하고 **returncode만 본다**. stdout은 policy_runner가 마지막 2000자만 로그용 캡처(stderr→stdout 합침). `STATUS:` 같은 stdout 라인 파싱 안 함.

### 3.2 서버가 모델을 찾는 방식

- **mode_switch**: `MODE_STEPS["outing"] = [("...", "buds_left"), ("...", "keys_left")]` → `eval_<profile>.env` 파일 자동 탐색
- **일반 action**: `POLICY_MAP[("pick_and_place", "cup")] = ("pick_and_place_cup", "left")` → policy_name → `eval_<policy_name>.env` 자동 탐색
- 두 경로 모두 `eval_<X>.env`만 만들면 자동 발견되지만, **dict에 키를 등록하는 건 팀원 코드 수정**.

### 3.3 ESTOP 경로 불일치 (확인됨)

- `network/server.py:172` `ESTOP_FILE = Path(__file__).parent.parent.parent / ".estop"` → **em 워크트리 root**(`<em-root>/.estop`).
- `scripts/lerobot/32_run_policy.sh:5` `ROOT_DIR=embedded` → embedded root. 32 측에 .estop watch 추가 시 `$ROOT_DIR/../.estop`을 봐야 함.

### 3.4 wrist_right 차단 안 됨 (확인됨)

`32_run_policy.sh:292,301-305,348-352`는 `EVAL_WRIST_RIGHT_DEVICE`를 항상 require하고 wrist_right 카메라를 JSON에 강제 포함. eval env가 `CAMERA_MODE=front_wrist_left`, `AUX_CAMERA_ARM_ENABLE=false`여도 이 부분은 우회 안 됨. wrapper(`33_run_policy_no_wrist_right.sh`)가 `ROBOT_CAMERAS_DIRECT=` 빈 값으로 export하지만 32 측의 require 체크는 그 이전.

### 3.5 환경 변수 파일 구분 (teleop.env vs robot.env)

- `config/lerobot/teleop.env`: leader/follower 포트·ID 매핑. `00_check_hw.sh`가 source. teleop·calibration·record 워크플로우에서 사용.
- `config/lerobot/robot.env`: follower(로봇) 포트·카메라 device·평가 카메라 사양. `32_run_policy.sh`가 source. **정책 실행 경로에서만 검증됨.**
- `00_check_hw.sh`는 robot.env를 검사하지 않음. 32_run_policy.sh가 robot.env 부재나 placeholder 잔존 시 사전 에러로 거부 (line 151-162, 291-299).

### 3.6 비어 있는 본인 영역

- `robot/imitation.py`, `robot/arm_controller.py` 0줄
- `gpu/act_runtime.py` Protocol만 23줄 — `pause/resume/is_running`만 정의, lifecycle (open/close, async startup/shutdown) 메서드 부재
- `gpu/act_proxy.py` mock 100줄
- 이 모듈들은 **현재 server.py가 import도 안 함**. Path B 가야 비로소 server.py 측 변경이 필요해짐.

## 4. 모델·프로파일 매핑

### 4.1 본인 영역에서 끝나는 것

- `config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env`
- `config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs50_as_10_5e-5.env`
- `scripts/lerobot/33_run_policy_no_wrist_right.sh`, `26_record_left_no_wrist_right.sh`

### 4.2 팀원 협의 필요

본인 모델을 server.py가 라우팅하게 하려면 둘 중 하나:

**옵션 1 — `MODE_STEPS`에 추가**
```python
"outing": [
    ("버즈 정리", "buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5"),
    ...
]
```
profile 이름이 길어 가독성 손실. 짧은 alias 만들고 alias eval env로 대체 추천.

**옵션 2 — `POLICY_MAP`에 추가**
```python
("pick_and_place", "buds"): ("buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5", "left"),
```
일반 action(`pick_and_place buds` 음성 명령) 흐름과 자연스럽게 맞음.

→ **추천: 옵션 2**. 상위(BE/LLM)가 `command` 메시지로 변환해 보낼 때 자연스럽고, 짧은 target 키로 dict 등록. (서버의 `stt_command` 핸들러는 현재 ack만 하므로 STT→command 변환은 상위 책임.)

### 4.3 wrapper 기본 profile 통일

`33_run_policy_no_wrist_right.sh:6`의 기본값 `cs50_as_10_5e-5.env` ↔ 첫 검증 모델 `cs100_as25_lr5e5.env`. 한쪽으로 통일.

→ 결정: **wrapper 기본을 `cs100_as25_lr5e5.env`로 변경**. 첫 검증 모델이 새 baseline.

## 5. 단계 계획

### Phase 0 — 정책 단독 검증 (내 영역 100%)

server.py 없이 CLI만으로 검증. 점검 항목을 **자동(스크립트가 거부)**과 **수동(사용자 책임)**으로 분리한다.

#### 자동 검증

`00_check_hw.sh`가 책임지는 항목:
- udev 룰 + `/dev/so101_*` 안정 심링크
- `teleop.env` 매핑 (leader/follower 포트·ID)
- USB 포트 / RealSense / 모터 / teleop 진입 가능성
- ⚠️ **신규 환경에서는 `bootstrap.sh` 또는 `install_ros2_humble.sh` 안내가 `teleop.env.example` 복사 후 00을 실행하도록 정렬돼야 함.** 00 자체는 `teleop.env` 부재 시 명시적 에러를 내지 않고 `[[ -f ... ]]` 가드로 source만 건너뛰어 그대로 진행됨 → CONFIGURED_SIDES 가 빈 상태가 되어 매핑 확인이 무의미해짐.

`32_run_policy.sh`가 책임지는 항목 (실행 시 사전 에러):
- `uv` 설치 (32_run_policy.sh:151-162)
- `config/lerobot/robot.env` 존재 + placeholder 치환 완료 (line 159, 294-297)
- 카메라 디바이스: `EVAL_WRIST_LEFT_DEVICE`, `EVAL_WRIST_RIGHT_DEVICE` (no-wrist-right 모델이어도 32가 require — Phase 1 분기 적용 전까지 실 device 또는 dummy 필요)

`scripts/lerobot/checks/05_check_zmq_streams.sh` (별도 자동 스크립트, 00 시퀀스 외):
- ZMQ 스트림이 필요한 워크플로우(예: ZMQ teleop/record)에서 정책 실행 전에 별도 실행. 현재 00 시퀀스에 포함되지 않음.

#### 수동 체크 (자동화되지 않음)

- `huggingface-cli login` (POLICY_REPO_ID 다운로드용)
- Jetson torch JP v61 wheel 적용 (cu126 SBSA wheel은 Orin compute 8.7에서 `cudaErrorNoKernelImageForDevice`)
- 수동 시작 자세 정렬 (eval env가 `AUTO_REST_MOVES=false`, `REST_MAX_START_DELTA_DEG=0`이라 자동 보정 없음)
- 학습 데이터 첫 프레임 사진을 큰 화면에 띄워두고 실 자세와 비교

실행:
```bash
./scripts/lerobot/33_run_policy_no_wrist_right.sh \
  config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env
```

성공 기준: 정책이 한 에피소드 동안 끊김 없이 추론하고 모터 명령을 내보냄. 작업 성공률은 평가하지 않음.

### Phase 1 — 32_run_policy.sh 안전화 (내 영역, server.py 변경 없음)

server.py가 returncode만 보는 모델은 그대로 둠. 본인 영역에서 자기 안전성·관측성만 강화.

해야 할 것:
- **`.estop` watch 훅** 추가. 경로는 server.py와 일치하는 em 워크트리 root: `$ROOT_DIR/../.estop`. 추론 루프 안에서 100~200ms 단위 폴링 → 발견 시 즉시 정지 + cleanup 후 returncode 2로 종료.
- **stale `.estop` 처리**: 32_run_policy.sh 진입 시점에 `<em-root>/.estop` 존재 시 명시적 에러로 거부 + 사용자에게 `rm <em-root>/.estop` 안내. CLI 단독 실행 시 직전 E-STOP 흔적이 남아있으면 즉시 자살하지 않도록.
- **wrist_right 안전장치**: wrapper 환경(`AUX_CAMERA_ARM_ENABLE=false` + `CAMERA_MODE=front_wrist_left`)에서는 32_run_policy.sh가 wrist_right device require를 건너뛰고 카메라 JSON에서도 wrist_right를 빼도록 분기 추가. 또는 wrapper에서 `EVAL_WRIST_RIGHT_DEVICE`에 dummy를 넣되 카메라 JSON 생성 분기에서 제외.
- **returncode 정의 명문화**: 0=정상, 1=사용자 중단, 2=E-STOP, 3=하드웨어/정책 오류. server.py는 현재 0/비0만 보지만 운영 디버깅용으로 분리 가치 있음.
- **timeout 정합성**: `gpu/policy_runner.py:60`의 일반 action 경로 기본 timeout 180s가 eval profile `EPISODE_TIME_S=300`보다 작아 episode 도중 강제 kill 위험. policy_runner의 timeout을 eval env의 `EPISODE_TIME_S` + 여유분(예: +60s)으로 동적 산출하거나, eval env에 별도 `RUN_TIMEOUT_S`를 두고 32 측이 export. 이건 policy_runner.py 수정이라 팀원 협의 필요.
- 로그 디렉터리 표준화: `outputs/policy_eval_logs/<timestamp>_<repo_id_slug>/`.

> **STATUS: stdout 라인은 도입 X.** server.py가 stdout pipe를 안 쓰므로 의미 없음. 운영 시 task_status broadcast는 server.py 측이 담당(executing→complete/failed).

### Phase 2 — 모델 등록 (팀원 PR 협의)

본인은 PR/issue로 다음을 요청:
- `gpu/policy_runner.py:POLICY_MAP`에 신규 모델 매핑 1줄 추가 (옵션 2)
- `network/server.py:71` 호출 경로를 `32_run_policy.sh` → `33_run_policy_no_wrist_right.sh` wrapper로 교체 (no-wrist-right 모델일 때만)
  - 또는 wrapper 호출 결정 로직을 policy_runner 안에 캡슐화: eval env에 `RUN_WRAPPER` 같은 키 추가해서 policy_runner가 분기

→ 본인이 만든 wrapper와 eval env가 서버에 자연스럽게 흡수되는 시점.

### Phase 3 — ActRuntime in-process 통합 (선택, 팀원 PR 협의)

subprocess 모델은 GPU 점유 협상 시 정책 프로세스 통째로 멈춰야 함. ollama가 끼어들 때 모델·카메라·모터 상태 유지하려면 in-process가 필요. 단계:

- `gpu/act_runtime.py` Protocol에 lifecycle 메서드 보강: `async def startup() / async def shutdown()` + 카메라/모터 핸들 점유 시점 명세
- `robot/imitation.py`에 LeRobot ACT 추론 루프를 ActRuntime 구현으로 작성
- `gpu/act_proxy.py` mock 제거 또는 실 구현으로 교체
- 팀원 협의: server.py lifespan(line 195-209)에 `gpu_arbiter.set_act_runtime(act)` 한 줄 + lifespan 종료 시 `await act.shutdown()`

이 단계는 Phase 0~2 안정화 후, 운영 데이터에서 GPU 시분할 동시성 이슈가 실제로 관측될 때 착수.

### Phase 4 — 정책 등록 시스템 (별도 협의)

AI 팀 요구의 `POST /api/actions/register` 엔드포인트, LLM 음성 매칭, 대시보드 자동 버튼. 어디에 둘지 결정:

- 옵션 X: 이 레포 FastAPI에 추가 → server.py 같은 프로세스
- 옵션 Y: 별도 백엔드 레포 → 2호기는 정책 실행만
- 옵션 Z: 두 곳 모두 (등록 메타는 BE, 실행 트리거만 EM)

옵션 결정 전 코드 작성 X. 결정 후 별 문서로 분리.

## 6. Phase 1 산출물 (TODO)

- [ ] `32_run_policy.sh`에 `.estop` watch 훅 추가 (`$ROOT_DIR/../.estop` 경로)
- [ ] `32_run_policy.sh` 진입 시점 stale `.estop` 거부 (사용자 unlink 안내)
- [ ] `32_run_policy.sh` wrist_right 분기: `AUX_CAMERA_ARM_ENABLE=false` + `CAMERA_MODE=front_wrist_left`일 때 wrist_right device require 및 카메라 JSON 포함 건너뛰기
  - 영향 범위: 호출자는 `network/server.py:71`, `gpu/policy_runner.py:82`, `scripts/lerobot/33_run_policy_no_wrist_right.sh` 3곳뿐. record/replay 스크립트(`20_record_pen.sh`, `23_record_task_session.sh`, `31_replay_pen.sh` 등)는 `32_run_policy.sh`를 호출하지 않으므로 영향 없음.
- [ ] 33_run_policy_no_wrist_right.sh 기본 profile을 `cs100_as25_lr5e5.env`로 변경
- [ ] returncode 정의 주석 추가 (0/1/2/3)
- [ ] timeout 정합성: `policy_runner.py` 180s 기본값 ↔ eval env `EPISODE_TIME_S=300` 불일치. 동적 산출 또는 eval env에 `RUN_TIMEOUT_S` 도입 (팀원 협의 필요)
- [ ] 로그 디렉터리 네이밍 표준화
- [ ] AGENTS.md 룰: `robot.env.example` 동기화 확인, `bug/lerobot/`에 32_run_policy.sh 분기 추가 사유 기록

## 7. 위험 평가

| 위험 | 심각도 | 완화 |
|---|---|---|
| Jetson torch wheel 비호환 (cu126 SBSA → Orin 8.7) | High (Phase 0 blocker) | JP v61 wheel 적용 후 `python -c "import torch; print(torch.cuda.is_available())"` |
| wrist_right 차단 미작동 → 학습 시 카메라 구성과 불일치 / device 부재 시 32 측 사전 에러 | High | Phase 1에서 32_run_policy.sh 분기 추가. 임시로 wrapper에서 dummy device 지정 비추천 |
| `.estop` 경로 불일치 → E-STOP 발동해도 정책 프로세스 멈추지 않음 | High | Phase 1 `.estop` watch 훅 = em 워크트리 root 기준 |
| 수동 시작 자세 정렬 사고 위험 | Medium | 정렬 절차 docs로 박제, 학습 데이터 첫 프레임 사진을 큰 화면에 띄워두고 비교 |
| ActRuntime Protocol에 lifecycle 메서드 부재 | Medium (Phase 3 시) | Phase 3 착수 직전 Protocol 보강 |
| server.py가 wrapper(33_*) 아니라 32 직접 호출 → no-wrist-right 강제 export 미적용 | Medium | Phase 2 협의로 호출 경로 교체. 또는 32 본체에 분기 흡수 |
| watchdog 10초 타임아웃과 정책 추론 루프 충돌 | Low | subprocess 모델에서는 별도 프로세스라 충돌 없음. Path B 갈 때만 재평가 |
| `policy_runner.py` 기본 timeout 180s ↔ eval `EPISODE_TIME_S=300` → episode 도중 강제 kill | High | Phase 1 timeout 정합성 항목 처리 전까지 일반 action 경로(`pick_and_place buds` 등)로 호출 X. 검증은 wrapper 직접 실행으로만 |
| `<em-root>/.estop` stale 잔존 → CLI 진입 즉시 종료 또는 server.py 부재 시 unlink 주체 없음 | Medium | Phase 1 stale 거부 항목 처리. 운영 가이드에 unlink 절차 박제 |

## 8. 추적

- 학습 측 wrist_right 제외 ablation: `docs/19_LeRobot_wrist_right_ablation_plan.md`
- 데스크 정리 MVP 상위 계획: `docs/14_LeRobot_데스크정리_MVP_계획.md`
- LeRobot 도메인 룰: `scripts/lerobot/AGENTS.md`
- 브랜치/커밋/MR 컨벤션: `~/project/docs/git_branch.md`
- LeRobot 재발 버그 기록: `docs/bug/lerobot/`
