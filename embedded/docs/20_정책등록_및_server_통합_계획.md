# 20. 정책 등록 및 server 통합 계획

이 문서는 학습된 LeRobot ACT 정책을 2호기(Jetson) `network/server.py` 워크플로우와 연결하기 위한 작업 계획입니다. 동시에 AI 팀이 요구한 "정책 등록 시스템"(`POST /api/actions/register` + LLM 매칭 + 대시보드 자동 버튼)을 단계적으로 붙입니다.

작성 시점 브랜치: `S14P31D101-164-feat-pick_and_place_buds-002-em`

## 1. 목표

- 학습된 정책을 **CLI 한 줄로 안정 실행**할 수 있는 상태를 만든다.
- 그 위에 server.py가 **얇게 호출**할 수 있는 인터페이스를 명세한다.
- AI 팀이 요구한 정책 등록 시스템은 server.py와 별도로 단계적으로 도입한다.

첫 검증 모델: `ssafy-d101/buds_left_o1_act_no_wrist_right_data_b16_20000_cs100_as25_lr5e5`

## 2. 담당 분리 (중요)

작업 충돌을 막기 위해 영역을 명확히 둡니다.

**내 담당 (이 PR/브랜치 범위):**

- `scripts/lerobot/` 정책 실행/녹화/캘리브레이션 스크립트
- `config/lerobot/*.env` eval/train profile
- `robot/imitation.py`, `robot/arm_controller.py` 정책 추론 루프 (현재 빈 파일)
- `gpu/act_runtime.py` Protocol 구현체

**내 담당 아님 (건드리지 않음):**

- `network/server.py` — 팀원 작성 본체. 직접 수정하지 않습니다.
- `network/` 하위 WebSocket / HTTP / watchdog 로직 일체
- `gpu/arbiter.py`, `gpu/monitor.py` 등 GPU 중재 본체 (인터페이스만 사용)

**협의 영역 (별도 PR / sync 필요):**

- `network/server.py:205` `command` 핸들러에 정책 호출을 어떻게 끼워 넣을지
- AI 팀 정책 등록 시스템(`POST /api/actions/register`)을 이 레포에 둘지 백엔드 레포에 둘지

이 문서의 Phase 0~1은 내 영역만으로 닫히고, Phase 2~3은 협의 후에만 진행합니다.

## 3. 현재 상태 진단

이전 검증에서 확인한 사실:

- `network/server.py:205` `command` 메시지 핸들러는 TODO만 있고 실제 로봇 제어 호출이 비어 있다.
- `robot/imitation.py`, `robot/arm_controller.py`는 0줄 빈 파일이다.
- `gpu/act_proxy.py`는 mock이며, 실 ACT 브링업 시 드롭인 교체를 전제로 하고 있다.
- `gpu/arbiter.py`는 `set_act_runtime()`으로 외부에서 ActRuntime을 주입받을 수 있게 이미 열려 있다.
- 검증 모델은 이미 `config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env`에 매핑되어 있다.
- `33_run_policy_no_wrist_right.sh`는 wrist_right 비활성/aux arm 미사용을 강제하는 wrapper로 만들어져 있다.

→ server.py 없이 CLI 한 줄로 정책을 돌릴 준비는 거의 끝나 있다. 실 하드웨어/Jetson 환경 검증만 남았다.

## 4. 모델·프로파일 매핑

| 모델 | eval profile | wrapper |
|---|---|---|
| `ssafy-d101/buds_left_o1_act_no_wrist_right_data_b16_20000_cs100_as25_lr5e5` | `config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env` | `scripts/lerobot/33_run_policy_no_wrist_right.sh` |

이 매핑은 `CAMERA_MODE=front_wrist_left` + `AUX_CAMERA_ARM_ENABLE=false`를 강제합니다. 학습 시 카메라 구성과 정확히 일치해야 하므로 임의로 풀지 않습니다.

## 5. 단계 계획

### Phase 0 — 정책 단독 검증 (내 영역 100%)

server.py를 거치지 않고 CLI만으로 정책이 도는지 확인합니다.

1. `scripts/lerobot/00_check_hw.sh` 통과
2. `huggingface-cli login` (이미 완료된 경우 skip)
3. Jetson torch wheel: cu126 SBSA wheel은 Orin compute 8.7에서 `cudaErrorNoKernelImageForDevice`를 냅니다. JP v61 wheel로 교체해야 합니다 (`gpu/act_proxy.py:69` 주석 참고).
4. 수동으로 시작 자세 정렬 후:
   ```bash
   ./scripts/lerobot/33_run_policy_no_wrist_right.sh \
     config/lerobot/eval_buds_left_o1_act_no_wrist_right_b16_20000_cs100_as25_lr5e5.env
   ```
5. 산출물:
   - `outputs/policy_eval_logs/` 안의 timing/action 로그
   - 카메라 입력 변화에 정책 출력이 따라가는지 육안 확인

성공 기준은 모델이 한 에피소드 동안 끊김 없이 추론하고 모터에 명령을 내보내는 것입니다. 작업 성공률은 이 단계에서는 평가하지 않습니다.

### Phase 1 — 정책 실행 인터페이스 안정화 (내 영역)

server.py 쪽이 나중에 호출만 하면 되도록 CLI 표면을 다듬습니다. server.py 자체는 건드리지 않습니다.

해야 할 것:

- `33_run_policy_no_wrist_right.sh` 인자 표면 고정 (env profile 1개로 모든 동작 결정)
- 종료 코드 정의: 0 = 정상, 1 = 사용자 중단, 2 = E-STOP, 3 = 정책/하드웨어 오류
- 표준 출력에 머신 파싱 가능한 상태 라인 추가 (예: `STATUS: episode_start`, `STATUS: episode_done`)
- `.estop` 파일 watch 훅: 정책 실행 루프 안에서 주기적으로 레포 루트 `.estop` 존재를 확인하고 즉시 정지
- 로그 위치 표준화: `outputs/policy_eval_logs/<timestamp>_<repo_id_slug>/`

이 단계의 결과물은 "외부 프로세스가 이 스크립트 한 줄을 호출하기만 하면 정책이 안전하게 돌고, 종료 코드와 stdout으로 결과를 알 수 있다"는 보장입니다.

### Phase 2 — server.py 통합 (협의 필요)

여기서부터는 **팀원 PR과 합쳐야** 합니다. 두 경로 중 하나로 갑니다.

**경로 A: 외부 프로세스 호출 (빠름)**

- server.py `command` 핸들러에서 `asyncio.create_subprocess_exec`로 Phase 1 CLI를 호출
- stdout/종료 코드를 `task_status` 메시지로 broadcast
- E-STOP은 기존 `.estop` 파일 메커니즘 그대로 재사용
- 장점: 내 영역과 server.py 영역이 프로세스 경계로 분리됨
- 단점: GPU 점유 협상은 프로세스 단위라 ollama 끼어들 때 정책 프로세스를 통째로 멈춰야 함

**경로 B: in-process ActRuntime 주입 (정석)**

- `robot/imitation.py`에 LeRobot ACT 추론 루프를 `ActRuntime` Protocol(`pause/resume/is_running`) 구현으로 작성
- server.py 측은 lifespan에서 `gpu_arbiter.set_act_runtime(act)` 한 줄만 추가
- 장점: ollama 끼어들 때 GPU만 비우고 모델/카메라/모터 상태는 유지 (`coexist_mode=True`)
- 단점: ActRuntime 본체는 내가 만들어도, server.py에 한 줄 주입하는 것은 팀원 영역이라 별도 sync 필요

**기본 권장:** Phase 1까지 닫은 뒤 팀원과 합의해서 경로 A로 우선 붙이고, 안정화되면 경로 B로 마이그레이션. 어느 쪽이든 server.py 변경 자체는 팀원 PR로 가는 것이 원칙입니다.

### Phase 3 — 정책 등록 시스템 (별도 협의)

AI 팀 요구사항: `POST /api/actions/register`로 학습된 정책을 백엔드 수정 없이 등록 → LLM 음성 명령 매칭 → 대시보드 자동 버튼.

요구 페이로드 예시:

```json
{
  "policy_name": "towel_fold_v1",
  "display_name": "수건 3단 접기",
  "target_object": "수건",
  "description": "수건을 집어 3단으로 접어 정리합니다.",
  "arm_type": "both"
}
```

이걸 어디에 둘지 먼저 결정해야 합니다.

- 옵션 X: 이 레포(em/embedded) FastAPI에 추가 → server.py와 같은 프로세스
- 옵션 Y: 별도 백엔드(BE 레포)에 추가 → 2호기는 정책 실행만 담당
- 옵션 Z: 두 곳 모두 (등록 메타는 BE, 실행 트리거만 EM)

옵션 결정 전에는 코드 작성 안 합니다. 결정 후 별 문서로 분리합니다.

## 6. Phase 1 산출물 (TODO)

- [ ] `33_run_policy_no_wrist_right.sh` 종료 코드 정의 추가
- [ ] 정책 실행 루프에 `.estop` watch 훅 추가
- [ ] stdout `STATUS:` 라인 추가
- [ ] 로그 디렉터리 네이밍 표준화
- [ ] `docs/20_정책등록_및_server_통합_계획.md`에 인터페이스 명세 부록(부록 A) 추가 — server.py 담당자가 보고 호출할 수 있을 정도로

## 7. 리스크

- Jetson torch wheel 호환성: cu126 wheel은 Orin에서 동작하지 않음. JP v61 wheel 미적용 시 Phase 0 자체가 막힘.
- server.py와 lifespan 충돌: 경로 B로 가면 lifespan에서 LeRobot 객체를 어떻게 만들지(카메라 핸들 점유 시점) 합의 필요.
- `network/server.py`는 watchdog가 10초 무응답 시 `.estop` 파일을 만들고 ws를 닫는다. 정책 추론 루프가 이벤트 루프를 막으면 watchdog가 오작동할 수 있음. 경로 A는 이 문제에서 자유롭다.
- 시작 자세 수동 정렬은 안전사고 위험이 있으므로 자동 rest 이동을 별도 단계에서 검토.

## 8. 추적

- 학습 측 wrist_right 제외 ablation: `docs/19_LeRobot_wrist_right_ablation_plan.md`
- 데스크 정리 MVP 상위 계획: `docs/14_LeRobot_데스크정리_MVP_계획.md`
- LeRobot 도메인 룰: `scripts/lerobot/AGENTS.md`
- 브랜치/커밋/MR 컨벤션: `~/project/docs/git_branch.md`
