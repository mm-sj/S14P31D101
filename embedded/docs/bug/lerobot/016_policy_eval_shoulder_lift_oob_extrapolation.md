# 016 — policy eval 시 shoulder_lift 가 학습 데이터 분포 밖 음수 target 예측 (motor limit stuck)

작성시간: 2026-05-14T12:30:00+09:00
상태: investigating

## 증상

ACT policy (mouse_right_o1, 다른 ep 모델 동일) eval 시 **shoulder_lift 만 다른 joint 대비 비정상적으로 큰 음수 target 예측**. 다른 joint 들 delta 는 정상 범위 (-0.28° ~ -2.09°).

실측 로그 (32_run_policy 실행 중, s=240 시점):

```
target -114.20, present -103.74, sent -113.74, delta -10.46, clamp 0.46
[rt] s=240 dmax=10.46 clamp=0.46 tspan=1.26 sspan=0.79 sent_span=1.25
[snap @ s=240]
       target  present     sent    delta   clamp
  sp   -8.72    -8.44    -8.72    -0.28   +0.00
  sl -114.20  -103.74  -113.74   -10.46   +0.46
  ef  +30.69   +31.38   +30.69    -0.70   +0.00
  wf  +98.69   +99.52   +98.69    -0.83   +0.00
  wr  +10.76   +11.47   +10.76    -0.72   +0.00
  gr   -1.87    +0.22    -1.87    -2.09   +0.00
```

핵심 수치:
- shoulder_lift cal degree range: `[-104.26°, +104.26°]` (right.json, mid=2085)
- mechanical limit: `-113.73°`
- 학습 데이터 (mouse_right_o1 stats) action sl: min=-105.41, max=104.97, mean=0.23, std=49.22, **per-step max delta=3.69°**
- 모델 target sl: **-114.20°** ← cal 하한 (-104.26°) 보다 9.94° 더 음수, mechanical limit 보다도 0.47° 음수
- robot 출력 sent: -113.74° (mechanical limit 에 fix, sent_span 1.25° = 모터 거의 안 움직임)

결과: robot 이 shoulder_lift 하한에서 stuck. task 수행 불가. 사용자 인상: "모델이 안 움직임".

추가: 다른 ep checkpoint (ep5/ep10/ep20) 다 동일 증상. 5/13 session_summary 에 옛 잘 됐던 모델들도 같은 환경에서 비슷한 증상 — 환경 drift 광범위.

## 재현 조건

1. `mouse_right_o1` (또는 5/9 이전 학습된 옛 모델) ACT policy 를 `32_run_policy.sh` 로 inference.
2. eval.env: `ARM_SIDE=right`, `CAMERA_MODE=front_wrist_right`, robot.env `MAX_RELATIVE_TARGET=10`.
3. robot 시작 자세는 학습 데이터 ep0 첫 frame 과 비슷 (shoulder_lift -103° 근방).
4. 200+ step 진행 후 shoulder_lift 만 분포 밖 target 예측 시작 (다른 joint 정상).
5. mechanical limit 에서 stuck → robot 동작 없음.

## 근본 원인

**여러 가설 중첩 가능성**, 확정 진단 미완료.

### 1순위 — LeRobot degrees mode 의 absolute clamp 부재
- LeRobot motors_bus.py 의 degrees write 경로에 `range_min/range_max` clamp **없음**. RANGE 모드만 clamp ([motors_bus.py:880](../../../.venv/lib/python3.10/site-packages/lerobot/motors/motors_bus.py)).
- `MAX_RELATIVE_TARGET=10` 은 delta 만 clamp. 절대 하한 이탈 못 막음.
- 모델이 cal 하한 (-104.26°) 보다 더 음수 target 내면 그대로 motor 에 보내짐 → mechanical limit 까지 부딪힘.

### 2순위 — 환경 drift (data 수집 vs eval 시점)
- 5/13 session_summary 의 결론: 옛 잘 됐던 단일 task 모델도 같은 환경에서 task 수행 못함 → 환경 자체 drift 의심.
- 의심 출처:
  - 5/9 shoulder_lift 모터 교체 (bug 010) — left 만 교체했다는 commit 메시지지만 right 영향 가능성 미확정.
  - 카메라 물리 위치 / 각도 / 조명 변경.
  - USB 토폴로지 변경 (오늘 record 도중 3 회 변경 → 매번 00 재식별 필요).
- 단 right.json 의 git 추적 가능 마지막 modification 은 commit `3240bee` (5/9). 그 이후 변경 없음 추정.

### 3순위 — ACT 학습 부족
- mouse_right_o1 모델: b96 batch, ep10 = ~8,700 steps. ACT 표준 학습량 (30k-100k) 의 1/4 ~ 1/10.
- 단 ep20, ep5 모두 같은 증상 → 학습량 단독은 결정적 원인 아님.

### 4순위 — policy cache config.json 의 repo_id 혼동
- HF `/home/gunho/.cache/huggingface/hub/models--*mouse_right_o1*_ep{5,10,20}_*/snapshots/*/config.json` 모두 **`repo_id="ssafy-d101/mouse_right_o1_act_b96_ep20_..."`** 가리킴.
- 단 model.safetensors 의 SHA 는 HF 에서 각 ep 별로 다름 → 실제 weights 는 별개 가능성 높음.
- `41_upload_selected.sh` 의 config.json 동적 치환 누락 의심.

### 5순위 — calibration 좌표계 shift
- 활성 right.json vs 4/24 backup: shoulder_lift homing_offset 232 → 179 (53 step 차이, 약 4.66° 좌표계 shift).
- 5/13 record 와 5/14 eval 사이 calibration 변경 흔적은 git 에 없음. 단 사용자가 git 외 경로로 재calibrate 했는지 미확인.

## 영향 범위

- **모든 ACT policy eval** (`32_run_policy.sh`, `policy_daemon.py`).
- **mouse_right_o1** 만이 아니라 옛 모델 (pick_left_a1, desk_clear_left_a1, buds 시리즈 등) 도 비슷한 stuck 증상 (5/13 session_summary).
- shoulder_lift joint 특히 두드러짐. 다른 joint 도 종종 분포 밖 target 가능성 있음 (조사 필요).
- task 수행 못 함 → 사용자 직접 demo / 학습 사이클 모두 막힘.

## 임시 회피

| 회피 | 효과 |
|---|---|
| 사용자 직접 robot 끄고 손으로 shoulder_lift 안전 위치로 옮긴 후 재시작 | 단발성. stuck 해소만 |
| `MAX_RELATIVE_TARGET` 더 낮춤 (예: 5) | delta clamp 강화 — 큰 jump 만 막음. 분포 밖 absolute target 은 여전히 도달 가능 |
| 학습 데이터 시점 setup 그대로 (카메라 위치 / 조명 / 책상) eval | 환경 drift 의심 회피. 단 setup 재현 정확 안 됨 |

근본 회피 없음.

## 영구 해결안

### 1. LeRobot degrees mode 에 absolute clamp 추가 (1순위 원인 대응)

`record_with_safety.py` 또는 `runtime/` 에 monkey-patch: motor write 전 target 을 calibration 의 `range_min`/`range_max` 에서 유도한 degree 한계로 강제 clamp.

```python
def apply_motor_absolute_clamp_patch():
    # SOFollower.write_action 또는 motors_bus.write_positions wrap
    # target = clip(target, deg_min, deg_max) per joint
    ...
```

trade-off: 모델이 한계까지 가려는 의도 자체는 못 막지만, mechanical 한계 부딪혀 stuck 되는 cascade 는 막음.

### 2. 환경 drift 대응 (2순위 원인)

원천적으로는 record → train → eval 사이클을 **환경 고정** 한 채로 한 번에 돌리는 것 외엔 답 없음. 부분 완화:

- record 시작 시 robot 자세 / 카메라 view / 조명 사진 자동 저장 (sanity reference).
- eval 시작 시 위 reference 와 시각 비교 / state 분포 비교.
- 비교 결과 큰 차이 발견 시 warn + 사용자 confirm.

### 3. 학습량 늘림 (3순위 원인)

- mouse_right_o1: 현재 ep20 (~17k steps) — ep50 (~43k steps) 이상으로 재학습 권장.
- mouse_right_o1.env (MR 245) 의 TRAIN_STEPS=22960 (ep20 기준) 을 ep50 으로 늘려 재실행.

### 4. policy cache config.json fix (4순위)

`41_upload_selected.sh` 가 ep 별 upload 시 config.json 의 `repo_id` 동적 치환되도록 점검. 별도 MR.

### 5. calibration drift 검증 (5순위)

5/9 partial restore 작업 시 right.json 변경 여부 확정. 만약 변경됐다면 backup `right.20260424_210802.json` 으로 비교해서 좌표계 shift 측정. 학습 시점 좌표계와 다르면 stats 재계산 필요.

## 시도 로그

### 시도 A — 카메라 키 mismatch 의심 (❌ 실패)
- **날짜**: 2026-05-14 11:00
- **변경 내용**: 모델 config.json 의 input_features 확인.
- **결과**: `observation.images.front + observation.images.wrist_right` — eval.env 의 `CAMERA_MODE=front_wrist_right` 와 일치. 키 mismatch 아님.
- **교훈**: 카메라 키 자체는 정상. 단 32_run_policy.sh:386,442 의 right 분기 누락은 별개 follow-up.

### 시도 B — 학습 데이터 stats 분석 (✅ 진단 단서 확보)
- **날짜**: 2026-05-14 11:10
- **변경 내용**: `mouse_right_o1/meta/stats.json` 의 shoulder_lift action 통계 + ep0 per-step max delta.
- **결과**:
  - action sl: min=-105.41, max=104.97, mean=0.23, std=49.22
  - q01=-104.68, q50=14.21, q99=53.30 — **양극단 분포** (대부분 +14° 근방, 일부 -105° 극단)
  - ep0 per-step max delta sl=3.69° — 모델이 본 적 없는 10.46° delta 가 비정상 확정.
- **교훈**: 모델 target -114.20° 는 학습 데이터 max sl 음수 -105.41° 보다 8.79° 더 음수 — extrapolation 사고 분명.

### 시도 C — calibration 비교 (drift 의심) (🔶 부분 진단)
- **날짜**: 2026-05-14 11:30
- **변경 내용**: 활성 `right.json` vs 4/24, 4/21 backup 비교.
- **결과**:
  - 활성: ho=179, range=[899, 3271], cal degree range `[-104.26°, +104.26°]`.
  - 4/24 backup: ho=232, range=[846, 3220].
  - 4/21 backup: ho=224, range=[858, 3232].
  - git log: 5/9 commit `3240bee` 가 left.json 만 부분 복원 명시. right.json 변경 여부 미확정.
- **교훈**: backup 과 활성 사이 ~4.66° 좌표계 shift 존재. 단 학습 5/13 시점 cal 이 활성과 같은지 확정 못함 (git 외 변경 가능성).
- **다음 확인할 것**: `bimanual_follower_right.json` 도 같은 값 — bimanual setup 영향 가능성 점검.

### 시도 D — Codex 진단 round 1 (✅ 가설 정리)
- **날짜**: 2026-05-14 11:45 (task-mp4u5upf-f8dp3f)
- **변경 내용**: Codex 에 calibration / 음수값 처리 / ACT denormalize / shoulder_lift 특이성 / 옛 bug 005,006 연관성 진단 의뢰.
- **결과 (요지)**:
  - 1순위 원인: LeRobot degrees mode 가 calibration range 로 absolute clamp 안 함 (motors_bus.py:880). 모델이 cal 하한 밖 target 내면 그대로 통과.
  - bug 010 (5/9 motor swap) 은 follower_left 한정이라 right arm eval 직접 원인 가능성 낮음.
  - ACT config `ACTION=MEAN_STD` 정규화 — denormalize 무제한 → 분포 밖 출력 가능.
  - **별도 발견**: policy cache config.json 의 repo_id 가 ep5/10/20 모두 ep20 가리킴 — 41_upload_selected.sh 버그 가능성.
- **교훈**: shoulder_lift "음수값 계산 버그" 는 아님. degrees mode 의 absolute limit 보호 부재가 핵심 + 모델이 분포 밖 값 내는 것이 트리거.

### 시도 E — policy cache config.json 검증 (✅ 부가 발견)
- **날짜**: 2026-05-14 12:00
- **변경 내용**: 각 ep cache 의 config.json + model.safetensors 비교.
- **결과**:
  - config.json: **3개 모두 repo_id="ssafy-d101/mouse_right_o1_act_b96_ep20_..."** ← ep5/ep10/ep20 cache 가 같은 repo_id 가리킴.
  - model.safetensors: 모두 76 bytes (LFS pointer) — 실제 weights 는 LFS resolve 시 HF 에서 가져옴.
  - HF 의 각 ep sha 는 다름 (`b4527185b462`, `06fa41824305`, `77f15c9b265f`) — HF 에는 별개 weights 존재.
- **교훈**: cache config.json 의 repo_id 는 41_upload_selected.sh 의 fixed string 박힘 가능성. 실제 inference 가 어느 weights 로 도는지는 LFS resolve 결과 확인 필요. 단 weight 자체는 HF 에서 별개로 받음 추정.

### 시도 F — 시각 frame 추출로 환경 drift 검증 (✅ drift 부정)
- **날짜**: 2026-05-14 12:05~12:30
- **변경 내용**: HF 의 mouse_right_o1 ep0 wrist_right + front mp4 첫 frame 을 `/tmp/*.png` 로 추출. 지금 카메라 (robot rest 자세) 의 wrist_right snapshot (`/tmp/NOW_wrist_right_rest.png`) 와 비교.
- **결과**:
  - 1차 비교 (카메라 일반 자세): 책상 wood-grain ↔ 회색/베이지 차이 발견 → drift 추정.
  - 2차 비교 (robot rest 자세 후): 책상 wood-grain 일치, gripper 자세 일치, 카메라 거리 거의 같음. 1차에서 차이로 보인 건 robot 자세 차이로 인한 시야 변화.
- **결론**: **환경 drift 아님**. 시각 입력 OOD 아님 — 모델이 본 적 없는 입력으로 인한 garbage 출력이 아니다.
- **교훈**: snapshot 비교는 robot rest 자세에서 해야 정확. 자세 다르면 같은 카메라라도 시야 달라져 false positive.
- **남은 가설**: 환경 drift 가 빠지면서 가설 1, 3, 4, 5 만 남음. 1순위 (LeRobot degrees mode 의 absolute clamp 부재) 여전히 결정적. 3순위 (학습 부족) 도 강한 후보 — ACT 가 학습 부족 시 분포 boundary 에서 extrapolation 자주 함.

### 시도 G — Codex 진단 round 2 / motor absolute clamp patch 설계 (⏳ 예정)
- **계획**: shoulder_lift (그리고 다른 joint 도) calibration 기반 absolute clamp monkey-patch 작성. SOFollower.write_action / motors_bus.write_positions wrap.
- **상태**: 미구현. 시도 F drift 부정 확정 후 진행 우선순위 ↑.

### 시도 G — Codex 진단 round 2 / motor absolute clamp patch 설계 (⏳ 예정)
- **계획**: shoulder_lift (그리고 다른 joint 도) calibration 기반 absolute clamp monkey-patch 작성. SOFollower.write_action / motors_bus.write_positions wrap.
- **상태**: 미구현. 사용자가 시도 F 결과 확정 후 진행 결정.

## 관련 파일/링크

- **eval 로그 source**: 사용자의 32_run_policy.sh 출력 (붙여넣은 로그).
- **LeRobot core (degrees mode no clamp)**: `embedded/.venv/lib/python3.10/site-packages/lerobot/motors/motors_bus.py:858` (read), `:880` (write).
- **모델 config**: `embedded/.venv/lib/python3.10/site-packages/lerobot/policies/act/` 의 normalization.
- **dataset stats**: `~/.cache/huggingface/lerobot/ssafy-d101/mouse_right_o1/meta/stats.json` (action.min/max/mean/std).
- **활성 calibration**: `embedded/calibration/lerobot/shared/robots/so_follower/right.json`.
- **backup**: `embedded/calibration/lerobot/backups/right.20260424_210802.json`, `follower_right.20260421_*.json`.
- **5/9 partial restore commit**: `3240bee [S14P31D101-335] chore: shoulder_lift 모터 교체 후 cal 부분 복원 + legacy 파일 정리`.
- **관련 bug**: [005_policy_no_motion_observation_mismatch](./005_policy_no_motion_observation_mismatch.md), [006_policy_phase_stall_delta_batch_smoothness](./006_policy_phase_stall_delta_batch_smoothness.md), [010_motor_replacement_calibration_partial_restore](./010_motor_replacement_calibration_partial_restore.md).
- **5/13 session summary**: `outputs/session_summary_20260513.md` — "옛 잘 됐던 단일 task 모델도 같은 환경에서 task 수행 못함" 결론.
- **Codex 진단 session**: task-mp4u5upf-f8dp3f (round 1 calibration + degrees mode), Codex session ID `019e2431-ae56-7d83-ac1d-e67b0de6f1cc`.
- **추출된 비교용 frames**: `/tmp/mouse_right_o1_ep0_front_first.png`, `/tmp/hf_mouse_right_o1_wrist_right_first.png`.
