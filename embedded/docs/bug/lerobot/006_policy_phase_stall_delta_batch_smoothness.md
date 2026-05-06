# 006 — policy가 초반 동작 후 특정 phase에서 멈추고 delta 해석이 혼동됨

← [AGENTS.md](./AGENTS.md)

작성시간: 2026-05-04T19:10:09+09:00
상태: investigating

## 증상

- `ssafy-d101/desk_clear_buds_keys_left_v6_act_v1_add45` 계열 policy를 ZMQ eval로 실행하면, direct eval 때와 달리 로봇팔이 움직이기 시작한다.
- batch 64, 약 3000 step checkpoint는 처음에 버즈를 찾고 gripper를 벌리는 동작까지는 매우 매끄럽게 수행한다.
- 그러나 gripper를 벌린 뒤 특정 자세에서 멈추고, task의 다음 phase인 접근/집기/이동으로 넘어가지 못한다.
- runtime log에서는 `clamp=0.00`이고 target-current delta가 남아 있는데도 실제로는 움직임이 진행되지 않는 것처럼 보인다.
- 사용자는 이전 작은 batch 모델이 마치 10fps처럼 "움직이고 멈추고, 움직이고 멈추는" 느낌이었고, batch 64 모델은 더 매끄럽게 움직인다고 보고했다.

관찰 로그:

```text
[timing] robot.send_action: 4.1ms
[timing] dataset.add_frame: 0.1ms
[timing] predict_action.full: 36.0ms
WARNING 2026-05-04 18:59:44 t_record.py:423 Record loop is running slower (24.0 Hz) than the target FPS (30 Hz). Dataset frames might be dropped and robot control might be unstable.
[timing] predict_action.queue: 0.6ms
[timing] robot.get_observation: 1.2ms
[rt] s=1210 dmax=2.76 clamp=0.00
[timing] robot.send_action: 4.3ms
[timing] dataset.add_frame: 0.1ms
[timing] predict_action.queue: 0.6ms
[timing] robot.get_observation: 1.3ms
[rt] s=1220 dmax=2.76 clamp=0.00
[timing] robot.send_action: 4.2ms
[timing] dataset.add_frame: 0.1ms
[timing] predict_action.queue: 0.7ms
[timing] robot.get_observation: 1.1ms
[rt] s=1230 dmax=2.76 clamp=0.00
[snap @ s=1230]
       delta   clamp
  sp   +0.23   +0.00
  sl   +0.07   +0.00
  ef   -2.76   +0.00
  wf   +0.15   +0.00
  wr   +0.80   +0.00
  gr   +0.48   +0.00
```

## 재현 조건

현재까지 확인된 조건:

1. 왼팔 policy eval profile을 ZMQ backend로 실행한다.
2. 64 batch, 약 3000 step으로 학습한 buds/keys add45 policy를 사용한다.
3. policy는 초반 search/open gripper 동작까지는 매끄럽게 수행한다.
4. gripper를 벌린 뒤 다음 동작으로 넘어가지 못하고 비슷한 target delta를 반복한다.
5. record loop는 target 30Hz 대비 약 24Hz 경고를 출력한다.

아직 확정되지 않은 조건:

- 같은 dataset의 다른 checkpoint(1000/2000/5000/10000 등)에서도 동일하게 멈추는지.
- gripper open 직후의 demonstration label이 episode마다 일관적인지.
- action target 자체가 멈춰 있는지, target은 움직이지만 follower state가 따라가지 못하는지.
- gripper open phase가 너무 길게 학습돼 "open 후 hold"가 평균 동작으로 된 것인지.

## 근본 원인

아직 확정된 단일 원인은 없다.

### 확인된 것 1 — clamp/safety로 막힌 상황은 아님

로그상 `clamp=0.00`이 반복된다. 즉 `MAX_RELATIVE_TARGET` 또는 safety clamp가 action을 잘라서 못 움직이는 상황은 아니다.

### 확인된 것 2 — delta는 속도 명령이 아님

`delta`는 현재 tick에서 policy target과 현재 encoder/state 사이 차이에 가깝다. `ef=-2.76`처럼 차이가 찍혀도, 이것이 곧 "계속 2.76도/s로 움직이라"는 뜻은 아니다.

움직임 여부를 판단하려면 다음 값이 필요하다.

```text
action_target(t)가 시간에 따라 변하는가
state(t)가 action_target(t)를 따라 변하는가
delta(t)가 한 방향으로 유지되는가, 왕복하는가
```

가능한 해석:

- `action_span` 작음 + `state_span` 작음: policy가 gripper open 이후 거의 hold target만 냄.
- `action_span` 큼 + `state_span` 작음: 로봇 제어/토크/통신/물리 부하 문제.
- `action_span` 큼 + `state_span` 큼: 실제 움직임은 있으나 사용자가 보기에는 부족한 속도/진폭.
- 특정 motor만 delta가 남음: 해당 관절이 target 근처에서 deadband, 부하, 마찰, 작은 target 반복에 걸렸을 가능성.

현재 로그만으로는 어느 경우인지 확정할 수 없다.

### 추정 1 — gripper open 이후 phase label이 불안정

gripper를 벌린 직후 demonstration이 episode마다 다음처럼 섞였을 수 있다.

```text
open 후 바로 접근
open 후 잠깐 hold
open 후 손목/엘보 보정
open 후 사람 teleop가 망설임
```

ACT/BC는 phase 전환 신호가 약하면 평균 target을 낼 수 있다. 이 경우 초반 공통 동작(search, gripper open)은 잘 배우지만, gripper open 이후에는 "기다림/작은 보정"이 평균 행동으로 남아 멈춘 것처럼 보일 수 있다.

### 추정 2 — batch 64가 움직임을 매끄럽게 만든 이유

batch size는 eval runtime의 GPU 연산 속도를 직접 빠르게 하는 값이 아니다. batch 64로 학습했다고 policy inference가 더 빠른 model이 되는 것은 아니다.

그럼에도 움직임이 더 매끄러워진 이유는 다음 가능성이 크다.

- 큰 batch는 gradient noise를 줄여 policy가 demonstration의 고주파 흔들림을 덜 따라간다.
- action chunk/temporal ensemble이 받는 target sequence가 더 안정적이어서 "끼익 움직이고 멈춤"처럼 보이는 target 흔들림이 줄어든다.
- 작은 batch 모델은 visual/action label noise를 더 많이 따라가서 chunk마다 target 방향이 흔들렸을 수 있다.
- 즉 batch 64의 매끄러움은 그래픽 연산능력 향상 때문이 아니라, 학습된 policy가 출력하는 action trajectory가 더 저주파/안정적으로 바뀐 결과일 가능성이 높다.

다만 큰 batch는 phase 전환을 덜 민감하게 배우거나, 소수 phase label을 평균화할 수도 있다. 현재 "open까지는 매끄럽지만 이후 멈춤"은 이 부작용과도 맞는다.

### 추정 3 — 이전의 10fps 같은 움직임은 ZMQ 문제만은 아님

ZMQ backend mismatch는 direct eval 무동작의 원인 중 하나였다. 하지만 "끼익 움직이고 멈춤"은 다음 요인이 섞일 수 있다.

- control loop가 목표 30Hz를 못 맞춰 action chunk가 끊겨 보임.
- 작은 batch checkpoint의 action target이 chunk마다 불안정함.
- camera frame latency/jitter로 관측이 흔들림.
- phase label ambiguity로 target 방향이 자주 바뀜.

따라서 이전 증상을 전부 ZMQ 문제로 단정하면 안 된다. ZMQ는 "입력 분포를 train과 맞추는 해결책"이고, motion smoothness는 policy 출력 품질과 runtime 주기까지 함께 봐야 한다.

## 영향 범위

- `scripts/lerobot/32_run_policy.sh`
  - eval profile, camera backend, aux camera pose, policy repo 선택에 영향.
- `scripts/lerobot/runtime/record_with_safety.py`
  - timing/action debug log 출력 지점.
- `config/lerobot/eval_buds_keys_left_v6_add45.env`
  - 현재 batch 64 add45 policy 검증 profile.
- LeRobot ACT policy checkpoint 선택
  - batch size, step, checkpoint에 따라 action trajectory smoothness와 phase 전환 성능이 달라질 수 있다.
- dataset protocol
  - gripper open 직후 demonstration 일관성이 직접 영향.

## 임시 회피

1. 같은 dataset의 다른 checkpoint를 비교한다.

```text
1000 / 2000 / 3000 / 5000 / 10000 step
```

2. gripper open 직후 구간을 dataset review로 확인한다.

```bash
./scripts/lerobot/25_review_dataset.sh ssafy-d101/desk_clear_buds_keys_left_v6
```

3. 64 batch 모델이 open phase에서 멈추면, batch 16/32 checkpoint도 같은 조건으로 비교한다.

4. eval debug log는 `delta` 단독이 아니라 action/state span을 추가로 확인한다.

## 영구 해결안

아직 확정되지 않았다. 우선순위는 다음과 같다.

1. eval 로그에 rolling window action/state span을 추가한다.

```text
recent_action_span[30f]
recent_state_span[30f]
recent_target_step_delta[30f]
gripper_target_trend
```

2. dataset에서 gripper open 이후 1~2초 구간을 phase별로 분류한다.

```text
open -> approach
open -> hold
open -> wrist adjust
open -> failed/hesitation
```

3. protocol을 정한다.

```text
find -> open -> immediately descend/approach
```

또는 open 이후 짧은 hold가 필요하다면 모든 episode에서 같은 길이로 유지한다.

4. batch/step sweep은 "성공률"과 "phase 전환"을 기준으로 평가한다. validation loss나 초반 움직임의 부드러움만으로 선택하지 않는다.

## 시도 로그

### 시도 A — ZMQ backend로 무동작을 해소한 뒤 phase stall 분리 (✅ 성공)
- **날짜**: 2026-05-04
- **변경 내용**: eval camera backend를 ZMQ로 맞춘 뒤 direct eval 무동작과 gripper open 이후 phase stall을 별도 문제로 분리했다.
- **결과**: 성공 — policy가 움직이기 시작했으므로 입력 분포 mismatch는 줄었지만, gripper open 이후 멈춤은 남았다.
- **교훈**: camera backend 정합은 필요한 조건일 뿐, dataset phase label과 checkpoint 품질을 대체하지 않는다.

### 시도 B — delta/clamp 로그 재해석 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: `dmax=2.76`, `clamp=0.00`, `ef=-2.76`, `gr=+0.48` 로그를 해석했다.
- **결과**: 부분 성공 — safety clamp로 막힌 것은 아니지만, delta만으로 "왜 안 움직이는지"를 판정할 수 없음을 확인했다.
- **교훈**: 다음에는 action target span과 state span을 함께 기록해야 한다.

### 시도 C — batch 64 smoothness 가설 기록 (조사 중)
- **날짜**: 2026-05-04
- **변경 내용**: batch 64 모델이 작은 batch 모델보다 더 매끄럽게 움직인다는 관찰을 기록했다.
- **결과**: 미확정 — 큰 batch가 action trajectory noise를 줄였을 가능성이 있지만, phase 전환을 평균화했는지는 checkpoint 비교가 필요하다.
- **교훈**: batch size는 eval FPS를 직접 올리는 값이 아니다. 움직임 smoothness 변화는 주로 학습된 action 출력 분포 변화로 봐야 한다.

## 관련 파일/링크

- `config/lerobot/eval_buds_keys_left_v6_add45.env`
- `scripts/lerobot/32_run_policy.sh`
- `scripts/lerobot/runtime/record_with_safety.py`
- [005_policy_no_motion_observation_mismatch.md](./005_policy_no_motion_observation_mismatch.md)
