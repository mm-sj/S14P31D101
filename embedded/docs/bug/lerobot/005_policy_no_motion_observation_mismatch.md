# 005 — policy eval 무동작과 학습/eval 관측 분포 불일치 의심

← [AGENTS.md](./AGENTS.md)

작성시간: 2026-05-04T16:26:15+09:00
상태: partial

## 증상

- LeRobot ACT policy eval 중 로봇이 거의 움직이지 않거나, task를 시작하지 못하고 제자리에서 작은 보정만 하는 것처럼 보인다.
- `record_with_safety.py` action log에서는 `robot.send_action`이 정상 호출되고, `clamp=0.00`인데도 실제 task 진행이 보이지 않는다.
- 사용자는 버즈 grasp task에서 다음과 같은 데이터 구성을 사용했다.
  - 앞쪽 방향 약 20 episode
  - 위쪽 방향 약 10 episode
  - 다른 방향 약 10 episode
  - 시작 시 elbow를 편 자세는 대체로 공통
- `elbow_flex` delta가 약 `+3deg`처럼 가장 크게 보이는데도 실제로는 눈에 띄는 움직임이 없어, delta 해석이 혼동을 만들었다.
- 2026-05-04 19시경, `eval_buds_keys_left_v6_add45.env`를 `EVAL_CAMERA_BACKEND=zmq`로 실행하자 policy가 다시 움직이기 시작했다. 움직임 품질은 아직 만족스럽지 않지만, direct/raw 계열 eval에서의 무동작은 camera backend mismatch가 실제 원인 중 하나였음이 확인됐다.

관찰된 로그 예:

```text
[timing] robot.get_observation: 1.2ms
[timing] predict_action.queue: 0.6ms
[rt] s=1020 dmax=4.25 clamp=0.00
[snap @ s=1020]
       delta   clamp
  sp   -0.42   +0.00
  sl   -4.25   +0.00
  ef   +3.30   +0.00
  wf   -1.00   +0.00
  wr   +0.49   +0.00
  gr   +0.27   +0.00
```

## 재현 조건

현재까지 확인된 재현 조건:

1. 왼팔 policy를 `scripts/lerobot/32_run_policy.sh`로 실행한다.
2. 학습 dataset은 `front`, `wrist_left`, `wrist_right` 3개 카메라를 사용한다.
3. record 시에는 오른팔이 왼쪽 작업영역을 보는 보조 카메라 자세를 잡는다.
4. eval profile에서 보조 카메라 팔 설정이 누락되면 오른팔이 임의 자세로 남아 `wrist_right` 관측이 학습 때와 달라진다.
5. 반대쪽 카메라를 켜도, pose/시야/시작 자세/물체 방향/데이터 분포가 학습 때와 충분히 다르다면 policy가 여전히 움직이지 않을 수 있다.

아직 확정되지 않은 조건:

- 동일한 물체 위치/방향/시작 자세/aux camera pose에서 같은 policy가 움직이는지 여부.
- 방향별 데이터를 섞은 것이 평균 action을 만든 것인지, checkpoint/profile/cache가 잘못된 것인지.
- `front` RealSense 15fps와 wrist camera 30fps 혼합이 어느 정도 영향을 주는지.

## 근본 원인

아직 전체 성능 저하의 단일 원인은 확정되지 않았다. 다만 `record=ZMQ`, `eval=direct` camera backend mismatch는 무동작 증상에 실제 영향을 준 원인으로 확인됐다.

### 확인된 것 1 — record/eval aux camera 설정 불일치

`config/lerobot/record.env`에는 다음 설정이 있었다.

```text
AUX_CAMERA_ARM_ENABLE=auto
AUX_CAMERA_ARM_SIDE=opposite
ARM_SIDE=left
```

따라서 왼팔 record 시 오른팔이 `config/lerobot/follower_right_camera_aux_pose.json` 자세를 잡고, `wrist_right`가 왼쪽 작업영역을 보는 상태로 데이터가 수집된다.

반면 기존 eval profile들에는 `AUX_CAMERA_ARM_*` 변수가 없었다. `scripts/lerobot/32_run_policy.sh`의 `setup_aux_camera_arm()`는 다음 조건을 사용한다.

```bash
if [[ "${AUX_CAMERA_ARM_ENABLE:-false}" != "true" ]]; then
  return 0
fi
```

즉 미설정이면 `false`로 처리되고, `auto`도 eval에서는 true로 취급되지 않는다. 이로 인해 학습 시 `wrist_right` 시야와 eval 시 `wrist_right` 시야가 달라질 수 있었다.

### 확인된 것 2 — record/eval camera backend 불일치 (ZMQ vs direct)

`23_record_task_session.sh`는 시작 시 `config/lerobot/teleop.env`를 source하는데, 그
파일의 `ROBOT_CAMERAS`는 다음과 같이 모든 카메라가 ZMQ relay 경유로 잡혀 있다.

```text
ROBOT_CAMERAS='{ front: {type: zmq, ..., port: 5555, ...},
                 wrist_left: {type: zmq, ..., port: 5556, ...},
                 wrist_right: {type: zmq, ..., port: 5557, ...} }'
```

ZMQ relay는 `scripts/lerobot/relay/realsense_relay.py`와 `opencv_relay.py`로 구현돼
있고, 두 스크립트 모두 `cv2.imencode(".jpg", image, [IMWRITE_JPEG_QUALITY, 80])`로
인코딩한 뒤 base64로 publish한다. 즉 **train dataset의 모든 프레임은 JPEG quality
80 round-trip을 거친 손실 압축 이미지**이고, ZMQ 큐잉 지연도 함께 들어가 있다.

반면 `32_run_policy.sh`는 `robot.env`만 source하고, 기존 left eval profile은
`EVAL_CAMERA_BACKEND=direct`로 설정돼 있어 `select_robot_cameras()`가
`build_direct_robot_cameras()`로 다음과 같은 raw 카메라를 만든다.

```text
{ front: {type: intelrealsense, serial_number_or_name: ...},
  wrist_left: {type: opencv, index_or_path: /dev/v4l/by-path/...},
  wrist_right: {type: opencv, index_or_path: /dev/v4l/by-path/...} }
```

이 경로에는 ZMQ relay의 추가 JPEG q80 round-trip과 ZMQ 큐잉 지연이 없다. 단, wrist UVC camera 자체가 `MJPG`로 동작할 수 있으므로 "완전한 무압축 raw"라고 표현하면 부정확하다. 정확한 표현은 "direct eval은 ZMQ relay의 추가 JPEG q80 재압축 경로를 거치지 않는다"이다.

결과:

- **픽셀 분포가 다르다**. 같은 카메라/같은 시야라도 train 프레임은 8x8 블록
  quantization, chroma subsampling, edge ringing 등 JPEG q80 특유의 미세 패턴이
  들어가 있고, eval 프레임은 그렇지 않다. ACT의 visual encoder는 raw pixel을
  학습했으므로 이런 미세 분포 차이에서 OOD가 될 수 있다.
- **observation latency가 다르다**. train에서는 `obs(t) → action(t)` 매핑이 ZMQ
  큐잉 지연(수십~수백 ms) 위에서 학습됐는데, eval에서는 더 fresh한 프레임이 같은
  policy에 들어와 시점이 어긋난다.
- 작은 물체(buds, keys) grasp처럼 visual feature가 중요한 task에서 이 격차가
  실패 원인 중 하나가 될 수 있다.

이 mismatch는 `AUX_CAMERA_*` 설정이나 시작 자세를 맞춰도 해소되지 않는다. 해당
설정은 시야 위치만 맞출 뿐 픽셀 분포 자체는 그대로 다르기 때문이다. 실제로 aux camera를 맞춘 뒤에도 무동작이 남았고, eval backend를 ZMQ로 맞춘 뒤 움직임이 재개됐다.

### 확인된 것 3 — delta는 속도 명령이 아니라 목표-현재 위치 차이에 가깝다

`delta=3deg`는 “3도만큼 즉시 움직이라는 속도 명령”이 아니라, 현재 tick에서 policy/action target과 현재 관절 위치 사이의 차이로 봐야 한다.

따라서 로봇이 잘 움직이는 중에도 target이 조금씩 앞으로 진행하고 robot state가 잘 따라가면 delta는 작게 유지될 수 있다.

중요한 판단 기준은 delta 크기 단독이 아니라 다음 세 값이다.

```text
action target 자체가 시간에 따라 진행하는가
state가 그 target을 따라 움직이는가
delta 방향이 일관적인가, 아니면 왕복/평균화되는가
```

현재 `[snap]` 로그만으로는 action target span과 state span을 충분히 판단하기 어렵다.

### 추정 1 — 방향 variation을 적은 수로 섞으면서 conditional ambiguity 발생

앞쪽 20개, 위쪽 10개, 다른 방향 10개처럼 방향별 episode 수가 불균형하거나 적으면, 같은 시작 자세/비슷한 관측 근처에서 서로 다른 접근 경로 label이 섞인다.

ACT/BC는 이런 경우 평균 action을 낼 수 있다. 평균 action은 공통 성분인 “elbow 시작 보정”만 남고, shoulder/wrist/gripper의 task trajectory가 약해져 실제로는 안 움직이는 것처럼 보일 수 있다.

현재 사용자의 “elbow는 3deg로 잡히는데 task가 시작되지 않는다”는 관찰은 이 추정과 맞는다. 다만 아직 확정은 아니다.

### 추정 2 — 시작 자세 또는 ready/search pose mismatch

학습 episode 시작이 rest에서 elbow를 펴고 ready/search로 올라가는 흐름인데, eval 시작 자세가 해당 분포와 조금 다르면 첫 action chunk부터 OOD가 될 수 있다.

같은 `rest`라는 이름이어도 실제 joint state, gripper 상태, aux camera pose, 물체 위치가 다르면 policy는 학습 때의 초기 관측과 다른 입력을 받는다.

### 추정 3 — camera FPS 혼합 영향

현재 설정은 front RealSense 15fps, wrist camera 30fps, dataset FPS 30fps일 수 있다. 이 경우 record loop 30Hz에서 front frame이 사실상 2 tick에 한 번 반복될 수 있다.

가능한 영향:

- 같은 front image에 서로 다른 action label이 붙는다.
- wrist/state는 변하지만 front는 멈춘 것처럼 보인다.
- 카메라 간 시간 동기화가 흐려진다.

다만 record와 eval 모두 같은 15/30 혼합이면 분포 자체는 일관될 수 있으므로, 이것만으로 “완전 무동작”을 설명하기에는 아직 부족하다.

## 영향 범위

- `scripts/lerobot/32_run_policy.sh`
  - eval profile의 `AUX_CAMERA_ARM_ENABLE` 설정 여부에 따라 보조 카메라 팔이 preflight 단계에서 움직이는지 결정된다.
  - `EVAL_CAMERA_BACKEND` (direct|zmq) 가 train 경로와 일치하지 않으면 픽셀 분포/지연이 달라진다.
- `config/lerobot/eval_keys_left*.env`
- `config/lerobot/eval_buds_left*.env`
- `config/lerobot/eval_buds_keys_left_v6*.env`
- `config/lerobot/record.env`
  - record 시 aux camera pose가 학습 분포에 들어간다.
- `config/lerobot/teleop.env`
  - record가 source하는 `ROBOT_CAMERAS`가 ZMQ relay 경유로 고정돼 있어 train 경로의 표준이 된다.
- `scripts/lerobot/relay/realsense_relay.py`, `scripts/lerobot/relay/opencv_relay.py`
  - JPEG quality 80 round-trip이 일어나는 지점.
- `scripts/lerobot/runtime/record_with_safety.py`
  - action/timing log 해석에 사용된다.
- 학습 dataset/protocol
  - 방향별 episode 수, 시작/종료 pose, gripper phase, aux camera 시야 일관성이 policy 동작에 직접 영향.

## 임시 회피

1. 왼팔 eval profile에는 record와 동일하게 오른팔 aux camera pose를 명시한다.

```env
AUX_CAMERA_ARM_ENABLE=true
AUX_CAMERA_ARM_SIDE=opposite
AUX_CAMERA_ARM_HOLD=true
AUX_CAMERA_SETUP_WAIT_S=4
```

1.5. 왼팔 eval profile에서 카메라 backend도 train과 같은 ZMQ로 맞춘다.

```env
EVAL_CAMERA_BACKEND=zmq
MANAGE_ZMQ_RELAYS=true
```

   `32_run_policy.sh`가 자동으로 RealSense/wrist relay를 띄우고, 학습 때와 같은
   JPEG q80 round-trip을 거친 프레임이 policy에 들어간다. record가 떠 있던 상태와
   포트가 충돌하지 않는지 (5555/5556/5557) 확인한다.

2. `32_run_policy.sh` 실행 시 다음 로그를 확인한다.

```text
[aux_camera] right follower를 camera_aux 자세로 이동합니다.
```

3. 학습 데이터와 완전히 같은 조건에서 1회 eval한다.

```text
같은 policy repo/checkpoint
같은 시작 joint pose
같은 gripper 상태
같은 물체 위치
같은 물체 방향
같은 aux camera pose
같은 camera key 의미
```

4. 같은 조건에서 움직이면 데이터 일반화/variation 문제로 분리한다. 같은 조건에서도 안 움직이면 checkpoint, cache, schema, camera key, train 실패를 먼저 본다.

5. 방향 variation을 검증할 때는 섞은 dataset 대신 한 방향 subset만으로 짧은 policy를 학습한다.

```text
앞쪽 20개만 학습
위쪽/다른 방향 제외
batch 16
3000/5000 step checkpoint 비교
```

## 영구 해결안

아직 확정되지 않았다. 현재 계획은 다음 순서다.

### Step 1 — eval aux camera 설정을 profile별로 명시

왼팔 policy eval profile에 `AUX_CAMERA_ARM_ENABLE=true`, `SIDE=opposite`, `HOLD=true`를 명시한다. `robot.env` 전역 기본값으로 넣지 않는다.

이유:

- aux camera pose는 hardware identity가 아니라 task/policy-specific 관측 조건이다.
- 오른팔 task나 다른 policy에서 opposite aux가 필요하지 않을 수 있다.
- profile을 보면 해당 policy가 어떤 보조 시야를 기대하는지 추적 가능하다.

### Step 2 — profile별 pose path override 지원

기본은 `config/lerobot/follower_<side>_camera_aux_pose.json`를 사용하되, policy마다 다른 aux pose가 필요하면 eval profile에서 `AUX_CAMERA_POSE_PATH`로 override할 수 있게 한다.

### Step 3 — action target/state span 진단 추가

현재 delta/clamp 로그만으로는 “작은 delta지만 target이 진행 중인지”를 판단하기 어렵다. 최근 30~50 frame 기준으로 다음 값을 출력하는 진단이 필요하다.

```text
action_span
state_span
action_delta_between_ticks
gripper open/close trend
```

해석 기준:

- `action_span` 작음 + `state_span` 작음: policy가 거의 hold target만 냄.
- `action_span` 큼 + `state_span` 작음: 로봇/토크/제어 문제.
- `action_span` 큼 + `state_span` 큼: 실제 움직임은 있음.
- elbow만 span 있고 나머지 작음: 공통 초기 자세 보정만 학습되고 grasp trajectory는 평균화됐을 가능성.

### Step 4 — dataset protocol 재검증

방향 variation은 소량으로 섞지 말고 균형 있게 수집한다.

```text
앞쪽 20
위쪽 20
다른 방향 20
```

또는 방향별 policy를 분리하고 상위 logic/vision이 policy를 선택한다.

### Step 5 — FPS 통일 실험

front 15fps + wrist 30fps 혼합 영향을 분리하기 위해, 모든 카메라와 dataset FPS를 15로 맞춘 짧은 dataset/policy를 별도로 학습해 비교한다.

```env
FPS=15
EVAL_FRONT_FPS=15
EVAL_WRIST_LEFT_FPS=15
EVAL_WRIST_RIGHT_FPS=15
```

### Step 6 — record/eval camera backend 통일

train과 eval이 같은 카메라 경로를 거치도록 한다. 다음 중 하나를 선택한다.

1. **eval을 ZMQ로 맞추기 (즉시 적용 가능, 시도 G에서 채택)**: 모든 left eval
   profile에 `EVAL_CAMERA_BACKEND=zmq`, `MANAGE_ZMQ_RELAYS=true`를 명시한다.
   기존 학습 dataset을 그대로 쓰면서 입력 분포를 맞추는 가장 빠른 방법이다.
2. **record를 direct로 통일 (장기 정합)**: `teleop.env`의 `ROBOT_CAMERAS`를
   direct backend로 바꾸거나, record가 record-specific 카메라 설정을 따르도록
   분리한다. JPEG q80 손실이 사라지고 latency도 줄지만, 새 dataset으로 다시
   학습해야 한다.

옵션 1로 무동작이 일부 해소됐으므로, 기존 ZMQ dataset을 쓰는 policy는 eval도 ZMQ로 맞추는 것이 현재의 운영 기준이다. 이후 새 dataset은 `record=direct + DISPLAY_DATA/Rerun preview`, `eval=direct`로 통일하는 방향으로 전환한다. 즉 기존 policy 재현은 ZMQ legacy, 신규 학습은 direct/direct가 기준이다.

## 시도 로그

### 시도 A — timing/action log 해석 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: `record_with_safety.py`의 timing/action 로그를 기준으로 `robot.get_observation`, `predict_action.queue/full`, `robot.send_action`, `dataset.add_frame`, `delta`, `clamp`를 해석했다.
- **결과**: 부분 성공 — `send_action`이 호출되고 `clamp=0`이므로 safety clamp로 막힌 상황은 아닌 것으로 보인다. 다만 delta만으로는 policy가 실제로 target을 진행시키는지 판단할 수 없음을 확인했다.
- **교훈**: `delta`는 속도 명령이 아니다. action target span과 state span을 추가로 봐야 한다.

### 시도 B — aux camera train/eval mismatch 확인 (✅ 성공)
- **날짜**: 2026-05-04
- **변경 내용**:
  - `config/lerobot/record.env`의 `AUX_CAMERA_ARM_ENABLE=auto`, `AUX_CAMERA_ARM_SIDE=opposite`, `ARM_SIDE=left` 확인.
  - 기존 left eval profile들에 `AUX_CAMERA_ARM_*` 변수가 없음을 확인.
  - `scripts/lerobot/32_run_policy.sh`의 `setup_aux_camera_arm()`가 미설정 시 `false`로 fallback하고, `auto`도 true로 처리하지 않음을 확인.
- **결과**: 성공 — record는 오른팔 aux camera pose를 포함한 관측으로 수집됐지만, eval은 그렇지 않을 수 있음이 확인됐다.
- **교훈**: left policy eval profile에는 aux camera 설정을 task-specific으로 명시해야 한다.

### 시도 C — left eval profile에 aux camera 설정 추가 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: left-arm eval profile들에 아래 설정을 추가했다.

```env
AUX_CAMERA_ARM_ENABLE=true
AUX_CAMERA_ARM_SIDE=opposite
AUX_CAMERA_ARM_HOLD=true
AUX_CAMERA_SETUP_WAIT_S=4
```

- **결과**: 부분 성공 — `bash -n scripts/lerobot/32_run_policy.sh`는 통과했고, profile 설정상 `ARM_SIDE=left`이면 오른팔이 `follower_right_camera_aux_pose.json` 자세로 이동해야 한다. 하지만 사용자는 반대쪽 카메라가 켜져도 여전히 policy가 잘 안 움직인다고 보고했다.
- **교훈**: aux camera mismatch는 실제 문제였지만, 단일 원인은 아닐 수 있다. 시작 자세, checkpoint, camera key, 데이터 ambiguity, FPS 혼합을 계속 확인해야 한다.

### 시도 D — `AUX_CAMERA_POSE_PATH` override 지원 추가 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: `scripts/lerobot/32_run_policy.sh`에서 profile별로 aux pose 파일을 직접 지정할 수 있도록 `AUX_CAMERA_POSE_PATH`를 command override 목록과 pose path resolution에 추가했다.
- **결과**: 부분 성공 — 기본 동작은 유지하면서 향후 policy별 aux pose 분리가 가능해졌다. 실제 policy 성능 회복 여부는 별도 검증 필요.
- **교훈**: policy마다 보조 카메라 pose가 달라질 수 있으므로, 기본 path 규칙만으로 고정하지 않는 편이 안전하다.

### 시도 E — 방향 variation/평균 action 가설 수립 (조사 중)
- **날짜**: 2026-05-04
- **변경 내용**: 사용자가 설명한 dataset 구성(앞쪽 20, 위쪽 10, 다른 방향 10)을 바탕으로, 공통 elbow 초기 보정은 살아있지만 방향별 접근 trajectory가 평균화됐을 가능성을 세웠다.
- **결과**: 미확정 — 한 방향 subset 학습 실험이 아직 필요하다.
- **교훈**: “데이터가 늘었는데 안 움직임”은 양 문제가 아니라 서로 다른 의도/phase가 같은 관측 근처에 섞인 문제일 수 있다.

### 시도 F — front 15fps / wrist 30fps 혼합 가설 수립 (조사 중)
- **날짜**: 2026-05-04
- **변경 내용**: front RealSense가 15fps, wrist camera가 30fps일 때 dataset FPS 30에서 front frame이 반복될 수 있다는 가설을 기록했다.
- **결과**: 미확정 — 모든 카메라를 15fps로 맞춘 짧은 dataset/policy 비교 실험이 필요하다.
- **교훈**: FPS 혼합은 완전 무동작의 1순위 원인이라고 단정할 수 없지만, 작은 물체 grasp task에서는 학습 신호를 흐릴 수 있다.

### 시도 G — record/eval camera backend mismatch 확인 후 ZMQ로 통일 (✅ 성공)
- **날짜**: 2026-05-04
- **변경 내용**:
  - `23_record_task_session.sh`가 `teleop.env`를 source하고, 그 파일의
    `ROBOT_CAMERAS`가 `front/wrist_left/wrist_right` 모두 `type: zmq`로 잡혀 있음을
    확인했다.
  - `relay/realsense_relay.py:23-27`, `relay/opencv_relay.py:22-26`에서
    `cv2.imencode(".jpg", image, [IMWRITE_JPEG_QUALITY, 80])` 후 base64 publish를
    확인했다. 즉 train dataset은 모두 JPEG q80 손실 압축을 거친 프레임이다.
  - `32_run_policy.sh:308-339`의 `select_robot_cameras()`가
    `EVAL_CAMERA_BACKEND=direct`일 때 `build_direct_robot_cameras()`로 RealSense/
    OpenCV를 raw로 잡고, 모든 left eval profile이 `direct`로 설정돼 있음을
    확인했다 → eval은 JPEG round-trip 없는 raw 프레임을 받는다.
  - 모든 left eval profile (`eval_buds_left.env`, `eval_buds_left_clean.env`,
    `eval_keys_left.env`, `eval_keys_left_v2.env`, `eval_keys_left_v5.env`,
    `eval_buds_keys_left_v6.env`, `eval_buds_keys_left_v6_add45.env`)에서
    `EVAL_CAMERA_BACKEND=zmq` + `MANAGE_ZMQ_RELAYS=true`로 변경했다.
  - `32_run_policy.sh`는 ZMQ 모드일 때 `wait_for_robot_cameras()` →
    `ensure_zmq_stream()`이 자동으로 relay를 띄우고 종료 시
    `cleanup_zmq_relays()`로 정리한다.
- **결과**: 성공 — `eval_buds_keys_left_v6_add45.env`를 ZMQ backend로 실행했을 때 policy가 다시 움직이기 시작했다. 움직임 품질은 아직 별도 문제로 남았지만, direct eval에서의 무동작은 record/eval camera backend mismatch와 관련 있음이 확인됐다.
- **교훈**: train과 eval은 카메라 capture 파이프라인까지 픽셀 단위로 같은 경로를
  거쳐야 한다. `aux camera 시야`를 맞춰도 backend가 다르면 ACT는 본 적 없는
  분포를 받는다. `EVAL_CAMERA_BACKEND` 같은 dual-path 옵션을 둘 때는 train 경로의
  default가 보이도록 코멘트로 묶어두는 게 안전하다.
- **주의**: ZMQ 모드는 record 직후 같은 RealSense를 잡는다면 device busy로 relay
  실행이 실패할 수 있으니, eval 직전 record 프로세스/relay가 모두 종료됐는지
  확인 필요. ZMQ 포트 5555/5556/5557을 사용한다.

### 시도 H — ZMQ 전환 후 남은 품질 문제를 별도 이슈로 분리 (✅ 성공)
- **날짜**: 2026-05-04
- **변경 내용**: ZMQ eval로 "아예 안 움직임"은 해소됐지만, gripper open 이후 특정 자세에서 멈추는 현상과 24Hz runtime 경고가 새로 관찰됐다.
- **결과**: 성공 — backend mismatch 이슈와 policy phase stall/runtime throughput 이슈를 분리했다. 후자는 [006_policy_phase_stall_delta_batch_smoothness.md](./006_policy_phase_stall_delta_batch_smoothness.md), [007_three_camera_30fps_instability.md](./007_three_camera_30fps_instability.md)에 기록한다.
- **교훈**: ZMQ 통일은 입력 분포 mismatch를 줄이는 조치이지, dataset phase ambiguity, checkpoint 선택, control loop 주기 문제를 자동으로 해결하지는 않는다.

### 시도 I — 신규 dataset은 direct/direct 표준으로 전환 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: `record.env`를 direct camera + `DISPLAY_DATA=true` Rerun preview 표준으로 바꾸고, 기존 ZMQ record 설정은 `record_zmq_legacy.env`로 보존했다.
- **결과**: 부분 성공 — 신규 record/eval에서 camera backend mismatch가 재발하지 않도록 운영 기준을 분리했다. 이 경로로 수집한 dataset의 재학습/eval 성공률은 아직 검증 전이다.
- **교훈**: 기존 ZMQ dataset으로 학습한 policy는 ZMQ eval이 맞고, 앞으로 raw/direct 분포를 쓰려면 record부터 direct로 다시 수집해야 한다.

## 다음 확인할 것

1. 같은 학습 조건 그대로 eval한다.

```text
같은 시작 pose
같은 object pose
같은 aux camera pose
같은 policy repo
```

2. 실행 로그에서 실제 policy repo를 확인한다.

```text
policy_repo_id=...
```

3. 카메라 key 의미가 학습 때와 같은지 확인한다.

```text
front
wrist_left
wrist_right
```

4. action/state span 진단을 추가하거나, parquet에서 recent window를 분석한다.
5. 한 방향 subset만으로 학습해 방향 mixture 문제가 맞는지 분리한다.
6. FPS=15 통일 dataset을 짧게 만들어 혼합 FPS 영향을 분리한다.

## 관련 파일/링크

- `config/lerobot/record.env`
- `config/lerobot/eval_keys_left.env`
- `config/lerobot/eval_keys_left_v2.env`
- `config/lerobot/eval_keys_left_v5.env`
- `config/lerobot/eval_buds_left.env`
- `config/lerobot/eval_buds_left_clean.env`
- `config/lerobot/eval_buds_keys_left_v6.env`
- `config/lerobot/eval_buds_keys_left_v6_add45.env`
- `scripts/lerobot/32_run_policy.sh`
- `scripts/lerobot/runtime/record_with_safety.py`
- `config/lerobot/follower_right_camera_aux_pose.json`
- `docs/16_LeRobot_runtime_debug.md`
- 관련 이전 문서:
  - [001_aux_camera_arm_snap_back.md](./001_aux_camera_arm_snap_back.md)
  - [003_aux_camera_hold_port_contention.md](./003_aux_camera_hold_port_contention.md)
