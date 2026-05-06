# 16. LeRobot Runtime Debug Notes

이 문서는 SO-101 policy inference 중 `Record loop is running slower` 경고를 추적하기 위한 런타임 메모입니다.

## 2026-04-30 Keys/Buds Inference FPS Issue

### 현상

- `ssafy-d101/desk_clear_keys_left_v1_act_v1` 실행 중 LeRobot record loop가 target FPS를 따라가지 못함.
- 관찰값:
  - target `FPS=30`일 때 약 `17-20Hz`
  - target `FPS=15`일 때 약 `3.6Hz`까지 떨어진 사례 있음
- `SVT [config] ... YUV420` 로그가 보였지만, 이는 카메라 입력 포맷이 아니라 저장용 비디오 인코더 출력 포맷입니다.

### 실행 Profile

- keys: `./scripts/lerobot/32_run_policy.sh keys_left`
- buds: `./scripts/lerobot/32_run_policy.sh buds_left`
- profile 파일:
  - `config/lerobot/eval_keys_left.env`
  - `config/lerobot/eval_buds_left.env`
- 두 profile 모두 `ARM_SIDE=left`를 포함합니다.

## Camera Input Format

### 확인 명령

```bash
v4l2-ctl -d /dev/video8 --get-fmt-video
```

### 결과 요약

```text
/dev/video8:
  Width/Height: 640/480
  Pixel Format: MJPG (Motion-JPEG)
  Size Image: 614989
  Colorspace: sRGB
```

### 해석

- 손목 카메라는 실제로 `MJPG`로 열려 있습니다.
- `SVT` 로그의 `YUV420`은 mp4/AV1 저장 인코더 포맷입니다.
- 따라서 `/dev/video8` 기준으로는 USB raw `YUYV` 포화 가설은 지지되지 않습니다.
- `/dev/video0`도 같은 방식으로 확인해서 `MJPG`인지 같이 기록해야 합니다.

## Dataset Schema Check

### `ssafy-d101/desk_clear_keys_left_v1`

원본 dataset:

```text
root: ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v1
robot_type: so_follower
fps: 30
total_episodes: 53
total_frames: 41568
codebase_version: v3.0
task: desk_clear_keys_left_pick_place
```

features:

```text
observation.state: shape [6]
action: shape [6]
observation.images.front: shape [480, 640, 3], dtype video
observation.images.wrist_left: shape [480, 640, 3], dtype video
observation.images.wrist_right: shape [480, 640, 3], dtype video
```

`validate_dataset_fast.py` 결과:

```text
[OK] dataset structure looks consistent.
video files: front=53, wrist_left=53, wrist_right=53
```

episode length:

```text
episode rows: 53
min: 170 frames
max: 1083 frames
avg: 784.3 frames
```

### `ssafy-d101/desk_clear_buds_left_v1`

원본 dataset:

```text
root: ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_buds_left_v1
robot_type: so_follower
fps: 30
total_episodes: 39
total_frames: 28945
codebase_version: v3.0
task: desk_clear_buds_left_pick_place
```

features:

```text
observation.state: shape [6]
action: shape [6]
observation.images.front: shape [480, 640, 3], dtype video
observation.images.wrist_left: shape [480, 640, 3], dtype video
observation.images.wrist_right: shape [480, 640, 3], dtype video
```

`validate_dataset_fast.py` 결과:

```text
[OK] dataset structure looks consistent.
video files: front=39, wrist_left=39, wrist_right=39
```

episode length:

```text
episode rows: 39
min: 294 frames
max: 897 frames
avg: 742.2 frames
```

## Policy Schema Check

### `ssafy-d101/desk_clear_keys_left_v1_act_v1`

```text
type: act
device: cuda
chunk_size: 50
n_action_steps: 50
input_features:
  observation.state [6]
  observation.images.front [3, 480, 640]
  observation.images.wrist_left [3, 480, 640]
  observation.images.wrist_right [3, 480, 640]
output_features:
  action [6]
```

dataset schema와 policy schema는 일치합니다.

## Current Working Hypotheses

### A. ACT queue 중복 전처리

ACT는 `n_action_steps=50`이므로 한 번 추론하면 50개 action을 queue에 쌓습니다.
LeRobot 기본 `predict_action()`은 action queue가 남아 있어도 매 프레임마다 카메라 3장을 torch/GPU 입력으로 변환합니다.
이 경우 50프레임 중 49프레임은 실제 policy forward 없이도 이미지 전처리 비용을 계속 냅니다.

조치:

- `scripts/lerobot/runtime/record_with_safety.py`에 `LEROBOT_ACT_QUEUE_FASTPATH` 기본 ON 패치 추가.
- queue가 남아 있고 temporal ensemble을 쓰지 않는 ACT에서는 이미지 전처리를 건너뛰고 queued action만 반환합니다.

비교:

```bash
./scripts/lerobot/32_run_policy.sh keys_left
LEROBOT_ACT_QUEUE_FASTPATH=false ./scripts/lerobot/32_run_policy.sh keys_left
```

### B. 카메라 입력이 YUYV로 열림

현재 `/dev/video8`은 `MJPG` 확인됨. `/dev/video0`도 확인 필요.

```bash
v4l2-ctl -d /dev/video0 --get-fmt-video
v4l2-ctl -d /dev/video8 --get-fmt-video
```

### C. GPU 추론 병목

확인:

```bash
nvidia-smi dmon -s u -c 60
```

GPU util이 지속적으로 높으면 policy forward 병목입니다. 낮으면 카메라/전처리/IO 쪽을 우선 봅니다.

### D. Dataset 저장/인코딩 병목

SVT 로그는 episode 저장/비디오 인코딩입니다. 루프 중 실시간 병목인지, episode 종료 후 저장 병목인지 구분해야 합니다.

## Timing Probe

다음 실행에서 단계별 시간을 찍을 수 있습니다.

```bash
LEROBOT_RECORD_TIMING=true ./scripts/lerobot/32_run_policy.sh keys_left
```

출력 예:

```text
[timing] robot.get_observation: ...
[timing] predict_action.full: ...
[timing] predict_action.queue: ...
[timing] robot.send_action: ...
[timing] dataset.add_frame: ...
```

해석:

- `robot.get_observation`이 크면 카메라 latest frame/state read 문제입니다.
- `predict_action.full`만 크고 `predict_action.queue`가 작으면 ACT forward는 정상적인 chunk 비용입니다.
- `predict_action.queue`도 크면 postprocess나 queue fastpath가 제대로 안 먹는 것입니다.
- `robot.send_action`이 크면 `MAX_RELATIVE_TARGET` 때문에 현재 위치를 다시 읽는 비용 또는 모터 IO 병목입니다.
- `dataset.add_frame`이 크면 이미지 저장 queue/PNG/비디오 처리 병목입니다.

## 현재 결론

- 원본 record dataset의 schema는 깨져 있지 않습니다.
- `keys`/`buds` 모두 policy가 기대하는 camera/state/action 구조와 맞습니다.
- 현재 FPS 문제는 record metadata 누락보다는 런타임 처리 비용 문제로 보는 것이 맞습니다.

## 2026-04-30 카메라 병목이 해결된 것처럼 보인 이유

현재 판단은 다음과 같이 분리합니다.

```text
카메라/USB 문제가 완전히 해결됐다: 아직 확정 아님
카메라 raw 포맷이 YUYV로 떨어져 USB 2.0을 포화했다: 현재 증거로는 가능성 낮음
LeRobot/ACT 런타임에서 불필요한 이미지 전처리 비용이 있었다: 확인되어 fastpath 적용
keys/buds의 이상 동작 주원인이 카메라 병목이다: pen_v1 비교 이후 가능성 낮아짐
keys/buds의 이상 동작 주원인이 dataset/model 분포 문제다: 현재 가장 유력
```

### 무엇을 실제로 고쳤나

`scripts/lerobot/runtime/record_with_safety.py`에 `LEROBOT_ACT_QUEUE_FASTPATH`를 기본 ON으로 추가했습니다.

ACT는 `n_action_steps=50`이면 한 번 policy forward로 50개 action을 만들고 내부 queue에서 하나씩 꺼냅니다.
그런데 LeRobot 기본 경로는 queue에 action이 남아 있는 tick에서도 카메라 3장의 observation을 policy 입력 형태로 전처리합니다.
이 전처리는 실제 새 action chunk를 만들지 않는 49개 tick에서는 낭비입니다.

fastpath는 다음 조건에서 이미지 전처리를 건너뜁니다.

```text
policy._action_queue에 queued action이 남아 있음
ACT temporal ensemble을 쓰지 않음
```

즉, 고친 것은 카메라 장치나 USB 토폴로지가 아니라 `ACT queued action을 꺼낼 때의 불필요한 이미지 전처리`입니다.

비교 실행:

```bash
./scripts/lerobot/32_run_policy.sh keys_left
LEROBOT_ACT_QUEUE_FASTPATH=false ./scripts/lerobot/32_run_policy.sh keys_left
```

fastpath ON에서 loop warning이 줄고, OFF에서 다시 느려지면 이 최적화가 효과를 낸 것입니다.

주의: `32_run_policy.sh`는 `record_with_safety.py`를 통해 실행되므로, 이 패치 이후 실행한 `pen_v1` 테스트에도 fastpath가 적용되어 있습니다.
따라서 `pen_v1`이 정상에 가깝게 움직였다는 사실은 "3카메라 rig가 fastpath 적용 상태에서 운용 가능하다"는 증거이지,
"아무 최적화 없이 카메라 병목이 완전히 사라졌다"는 증거는 아닙니다.

순수 비교가 필요하면 같은 policy로 아래 두 실행을 비교합니다.

```bash
./scripts/lerobot/32_run_policy.sh pen_right
LEROBOT_ACT_QUEUE_FASTPATH=false ./scripts/lerobot/32_run_policy.sh pen_right
```

현재 fastpath가 ACT에 적절하다고 보는 이유는 LeRobot `ACTPolicy.select_action()` 구현 때문입니다.
temporal ensemble을 쓰지 않는 경우 `select_action()`은 action queue가 비어 있을 때만 observation batch로 새 chunk를 만들고,
queue가 남아 있으면 batch를 사용하지 않고 `self._action_queue.popleft()`만 수행합니다.
따라서 queue가 남아 있는 tick에서 observation preprocessor를 건너뛰는 것은 policy 출력을 바꾸지 않는 최적화입니다.

### 이게 정확도를 올리는 LeRobot 의도였나

아닙니다. ACT에서 매 tick 새 추론을 해서 정확도를 올리는 로직은 `temporal_ensemble_coeff`를 설정했을 때의 temporal ensemble 모드입니다.
이 모드는 LeRobot config에서도 `n_action_steps=1`이어야 한다고 명시되어 있습니다.
이유는 매 step마다 policy를 다시 query해서 여러 action chunk를 ensemble해야 하기 때문입니다.

현재 확인한 policy config:

```text
pen_v1_act_v1:
  chunk_size=50
  n_action_steps=50
  temporal_ensemble_coeff=null

desk_clear_keys_left_v1_act_v1:
  chunk_size=50
  n_action_steps=50
  temporal_ensemble_coeff=null

desk_clear_buds_left_v1_act_v1:
  chunk_size=50
  n_action_steps=50
  temporal_ensemble_coeff=null
```

따라서 현재 정책들은 "매 tick 추론해서 정확도를 올리는 모드"가 아니라
"한 번 추론해서 50개 action chunk를 만들고, 그 50개를 순서대로 실행하는 모드"입니다.

병목이 생긴 이유는 우리 코드가 잘못 작성해서라기보다 LeRobot record loop가 policy 종류와 내부 queue 상태를 모르는 generic pipeline으로 짜여 있기 때문입니다.
generic `predict_action()`은 policy가 ACT인지, queue가 남아 있는지와 무관하게 먼저 observation을 torch tensor로 바꾸고 preprocessor를 실행한 뒤 `policy.select_action()`을 호출합니다.
이 구조는 모든 policy에 대해 단순하고 보수적이지만, ACT non-temporal-ensemble queue 모드에서는 50 tick 중 49 tick의 이미지 전처리가 결과에 쓰이지 않는 비용이 됩니다.

그래서 현재 fastpath는 다음 경우에만 작동하도록 제한합니다.

```text
config.type == "act"
config.n_action_steps > 1
config.temporal_ensemble_coeff is None
policy._action_queue에 action이 남아 있음
```

temporal ensemble을 쓰는 ACT, 다른 policy 타입, queue가 빈 tick에서는 기존 LeRobot 경로를 그대로 탑니다.

### 무엇이 해결됐다고 보면 안 되나

- `robot.get_observation` 자체가 느린지 여부는 아직 별도 timing으로 봐야 합니다.
- RealSense나 wrist UVC의 실제 read latency가 0이 된 것이 아닙니다.
- `Record loop is running slower` 경고가 사라지거나 줄어도, policy 출력이 안정적이라는 뜻은 아닙니다.
- `Relative goal position magnitude had to be clamped`가 반복되면 속도보다 dataset/model 분포 문제가 더 중요합니다.

### 왜 pen_v1 비교가 중요했나

`pen_v1`도 `front`, `wrist_left`, `wrist_right` 3개 카메라를 policy 입력으로 씁니다.
같은 3카메라 rig에서 `pen_v1`이 물리적으로 비교적 정상 동작한다면, 단순 USB bandwidth 포화만으로 `keys`/`buds` 오작동을 설명하기 어렵습니다.

따라서 현재 작업 방향은 두 갈래입니다.

1. 런타임 쪽은 fastpath와 timing probe로 병목을 계속 확인합니다.
2. 모델 쪽은 오염 episode를 제거한 clean dataset으로 `keys`/`buds` policy를 다시 학습합니다.

이 둘은 서로 배타적이지 않습니다. 카메라/전처리 비용은 줄였고, 동시에 policy가 이상한 action을 내는 원인은 clean 재학습으로 줄이는 흐름입니다.

## 2026-04-30 추가 결론: USB 병목보다 Dataset 시작 자세 오염 가능성이 큼

`pen_v1`도 policy schema상 카메라 3개를 사용합니다.

```text
observation.images.front
observation.images.wrist_left
observation.images.wrist_right
observation.state [6]
action [6]
```

그런데 `pen_v1`은 같은 카메라 구성에서 물리 동작이 정상에 가깝게 보였습니다.
따라서 USB bandwidth 자체가 주원인이라는 가설은 우선순위가 낮아졌습니다.

### 시작 state 비교

`pen_v1` 첫 state는 오른팔 rest 근처에 매우 좁게 모입니다.

```text
team_em/pen_v1 first_state:
  shoulder_pan mean= 87.98 std=1.23
  shoulder_lift mean=-103.04 std=0.50
  elbow_flex mean=96.30 std=0.14
  wrist_flex mean=59.38 std=1.58
  wrist_roll mean=11.60 std=1.18
  gripper mean=1.05 std=0.19
```

반면 `keys`와 `buds`는 일부 episode가 rest가 아닌 자세에서 시작합니다.

```text
ssafy-d101/desk_clear_keys_left_v1:
  bad first_state episodes: 5 / 53
  short episodes <400 frames: ep037 len=170
  notable bad episodes: ep010, ep031, ep037

ssafy-d101/desk_clear_buds_left_v1:
  bad first_state episodes: 9 / 39
  short episodes <400 frames: ep015 len=366, ep023 len=294
  notable bad episodes: ep005, ep010, ep015, ep018, ep023, ep025, ep026
```

예: `keys` ep037은 episode 첫 state가 left rest와 크게 다릅니다.

```text
left rest:
  shoulder_pan=-89.58 shoulder_lift=-103.30 elbow_flex=95.91 wrist_flex=72.35 wrist_roll=7.34 gripper=1.12

keys ep037 first:
  shoulder_pan=-70.33 shoulder_lift=-4.57 elbow_flex=7.38 wrist_flex=78.42 wrist_roll=3.21 gripper=13.06
```

### 해석

- `keys`/`buds` dataset은 schema는 맞지만, 일부 episode 시작 상태가 오염되어 있습니다.
- ACT policy는 episode 시작 분포에 민감합니다.
- 추론 시 사용자가 left rest에서 시작해도, 학습 데이터 안에 중간 자세 시작 episode가 섞이면 초반 action이 불안정할 수 있습니다.
- `Relative goal position magnitude had to be clamped` 경고는 policy가 현재 자세에서 너무 먼 goal을 낸다는 뜻입니다.
- 이 경고가 반복되면 단순 FPS 문제가 아니라 policy 출력이 시작 자세/분포와 안 맞는 신호로 봐야 합니다.

### 다음 조치

1. `keys`/`buds` dataset에서 bad/short episode를 제외한 clean subset으로 재학습합니다.
2. 또는 dataset repo를 새 버전으로 만들어 오염 episode를 제거합니다.
3. 새 수집에서는 모든 episode 시작을 반드시 `follower_left_rest_pose.json` 근처로 맞춥니다.
4. record session에서 시작 state가 rest에서 멀면 저장을 막는 preflight check를 추가하는 것이 좋습니다.

## 2026-04-30 Buds 움직임 정지 추가 진단

### 결론

`buds_left_clean`이 움직이다가 멈추는 현상은 현재까지 GPU/USB/FPS보다 policy 품질 문제가 더 유력합니다.
특히 offline action probe에서 `pen_v1`은 학습 데이터 첫 구간의 ground truth action을 잘 따라가지만,
`buds` policy는 첫 50프레임 action chunk부터 ground truth와 크게 어긋납니다.

### 추가한 진단 도구

```bash
scripts/lerobot/diagnostics/inspect_policy_action.py
```

이 스크립트는 로봇을 움직이지 않고, LeRobot record loop와 같은 `preprocessor -> policy.select_action -> postprocessor`
경로로 특정 dataset frame에서 policy가 내는 `n_action_steps` action chunk를 확인합니다.

예:

```bash
UV_CACHE_DIR=/tmp/uv-cache HF_DATASETS_CACHE=/tmp/hf-datasets-cache \
uv run python scripts/lerobot/diagnostics/inspect_policy_action.py \
  --dataset-repo ssafy-d101/desk_clear_buds_left_v1_clean \
  --dataset-root /home/gunho/.cache/huggingface/lerobot/ssafy-d101/desk_clear_buds_left_v1_clean \
  --policy-path /home/gunho/.cache/huggingface/hub/models--ssafy-d101--desk_clear_buds_left_v1_act_v1_clean/snapshots/4ff2f86cbac8bea8fb3b42915f881e317605f2d0 \
  --task desk_clear_buds_left_pick_place \
  --episode 0 \
  --frame 0
```

### Offline probe 결과

`buds_left_clean` policy를 `buds_left_v1_clean` 학습 데이터 episode 0, frame 0에 대해 실행:

```text
dataset fps: 30
window frames: 50

state[0]:       [ -90.90, -103.21,   95.65,   73.14,    7.34,    1.47]
gt action[0]:   [ -89.36, -102.99,   89.67,   72.40,    8.13,    0.81]
pred action[0]: [ -68.79, -105.11,   89.69,   68.89,    9.34,   -0.51]

gt span:        [  28.66,    0.09,   14.86,    0.35,    0.26,    0.20]
pred span:      [  11.23,    0.91,    0.58,    0.21,    0.26,    0.13]
abs mae pred-gt:[  17.84,    2.31,    2.69,    3.32,    1.23,    1.43]
```

`pen_v1` policy를 `pen_v1` 학습 데이터 episode 0, frame 0에 대해 실행:

```text
dataset fps: 30
window frames: 50

state[0]:       [  89.05, -102.95,   96.18,   59.60,   10.86,    1.30]
gt action[0]:   [  77.36, -104.53,   96.79,   59.74,   -4.88,    0.68]
pred action[0]: [  78.59, -105.93,   97.78,   58.84,   -6.00,    0.58]

gt span:        [   2.02,    0.09,    9.14,    1.76,    0.09,    0.00]
pred span:      [   1.23,    0.27,    6.20,    1.43,    0.25,    0.12]
abs mae pred-gt:[   1.63,    1.28,    1.10,    1.03,    1.28,    0.05]
```

해석:

- `pen_v1`은 첫 50프레임에서 ground truth action과 prediction이 대체로 같은 방향/크기입니다.
- `buds_left_clean`은 첫 50프레임부터 shoulder_pan 예측이 크게 틀리고, elbow_flex 움직임도 거의 못 따라갑니다.
- 따라서 `buds_left_clean`이 물리적으로 잘 안 움직이는 것은 runtime loop보다 policy가 task trajectory를 제대로 학습하지 못한 영향이 큽니다.

### Eval 결과 재현

`eval_desk_clear_buds_left_clean_20260430_141507`에 저장된 실제 실행 frame 0을 다시 같은 policy에 넣으면
저장된 action과 거의 같은 작은 action이 재현됩니다.

```text
dataset fps: 15
gt action[0]:   [ -87.39, -102.95,   88.63,   69.42,    9.31,   -0.20]
pred action[0]: [ -87.39, -103.00,   88.71,   69.03,    9.31,   -0.19]

gt span:        [   0.24,    0.16,    0.20,    0.09,    0.01,    0.02]
pred span:      [   0.23,    0.14,    0.18,    0.09,    0.02,    0.03]
```

즉 eval 저장 파이프라인이 action을 망가뜨린 것이 아니라,
실제 실행 당시 camera/state observation에 대해 policy가 작은 action을 낸 것입니다.

### GPU 상태

2026-04-30 14시대 확인:

```text
RTX 4050 Laptop GPU
gpu util: 0%
mem util: 0%
memory used: 23 MiB / 6141 MiB
temperature: 43 C
power: 5.37 W
```

이 순간에는 GPU가 꽉 차서 policy가 멈춘 상태가 아니었습니다.
