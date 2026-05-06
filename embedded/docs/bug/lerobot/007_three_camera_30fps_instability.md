# 007 — 3개 카메라 30fps 운용 시 record/eval loop가 30Hz를 안정적으로 못 맞춤

← [AGENTS.md](./AGENTS.md)

작성시간: 2026-05-04T19:10:09+09:00
상태: partial

## 증상

- LeRobot record/eval loop가 target `FPS=30`을 안정적으로 맞추지 못하고 약 24Hz 경고를 출력한다.
- 사용자는 "카메라 영상이 큰 것도 아니고, RealSense는 USB 3.0, wrist camera 2대는 USB 2.0인데 왜 3개 영상을 30fps로 안정적으로 못 하는가"를 질문했다.
- 현재 log에서는 개별 timing이 작게 보인다.
- 2026-05-04 저녁, `DISPLAY_DATA=true`로 LeRobot/Rerun preview를 켰을 때 화면이 깔끔하게 뜨는 것을 확인했다. 이는 별도 ZMQ preview가 아니라 record loop 내부 observation을 표시하는 경로라 direct/raw record 표준으로 채택했다.

```text
[timing] predict_action.full: 36.0ms
[timing] predict_action.queue: 0.6ms
[timing] robot.get_observation: 1.2ms
[timing] robot.send_action: 4.1ms
[timing] dataset.add_frame: 0.1ms
WARNING ... Record loop is running slower (24.0 Hz) than the target FPS (30 Hz).
```

겉으로는 `get_observation`, `send_action`, `dataset.add_frame`이 빠르지만, 실제 control loop 전체는 30Hz deadline(33.3ms)을 자주 넘긴다.

## 재현 조건

현재 설정/추정 조건:

1. `front`, `wrist_left`, `wrist_right` 3개 카메라를 사용한다.
2. dataset/eval target FPS는 30이다.
3. `front` RealSense는 15fps, wrist camera 2대는 30fps로 설정돼 있을 수 있다.
4. ZMQ relay 경로에서는 각 frame이 JPEG q80으로 encode/base64 publish되고, LeRobot ZMQCamera가 다시 base64 decode/JPEG decode한다.
5. policy inference full path는 약 36ms가 찍히며, 이것만으로도 30Hz deadline인 33.3ms를 넘는다.

아직 확정되지 않은 조건:

- 실제 USB topology에서 세 카메라가 같은 root hub/bus를 공유하는지.
- RealSense depth stream이 꺼져 있는지, color만 쓰는지.
- wrist camera가 실제로 MJPG 640x480@30을 안정적으로 내는지.
- ZMQ relay encode/decode CPU cost가 loop delay의 주된 원인인지.
- LeRobot record loop의 camera read thread와 policy inference scheduling이 어떤 지점에서 blocking되는지.

## 근본 원인

아직 policy 품질까지 포함한 단일 원인은 확정되지 않았다. 다만 record preview 경로는 ZMQ relay가 아니라 direct camera + LeRobot DISPLAY_DATA/Rerun으로 가는 것이 현재 운영 기준으로 정리됐다.

### 확인된 것 1 — 30Hz budget은 매우 빡빡하다

30fps control loop의 frame budget은 약 33.3ms다. 로그에서 `predict_action.full: 36.0ms`가 한 번이라도 full path로 찍히면 그 tick은 이미 30Hz budget을 넘는다.

ACT는 action queue를 쓰므로 매 tick full inference를 하지는 않는다. 하지만 full inference tick, camera wait, ZMQ decode, robot send, Python scheduling이 겹치면 평균 loop가 24Hz로 내려갈 수 있다.

### 확인된 것 2 — ZMQ는 preview/분배에는 유리하지만 무료가 아니다

ZMQ relay 경로는 카메라를 한 번만 열어 record/eval과 preview가 같은 stream을 볼 수 있게 하는 장점이 있다. 그러나 현재 구현은 다음 비용을 갖는다.

```text
camera frame
-> OpenCV/RealSense capture
-> cv2.imencode(".jpg", quality=80)
-> base64 encode
-> JSON serialize
-> ZMQ publish
-> ZMQ receive
-> JSON parse
-> base64 decode
-> cv2.imdecode
-> policy/dataset input
```

따라서 USB bandwidth만으로 판단하면 부족하다. CPU encode/decode, memory copy, Python scheduling, ZMQ queueing까지 포함해야 한다.

### 확인된 것 3 — USB 3.0/2.0 표기만으로 안정 FPS를 보장하지 않음

USB 3.0 RealSense 1대와 USB 2.0 wrist camera 2대라고 해도 다음 변수가 남는다.

- 실제 root hub 공유 여부
- UVC camera가 같은 controller에 몰렸는지
- cable/hub 품질
- MJPG/YUYV 실제 negotiated format
- camera driver buffer와 OpenCV backend blocking
- CPU가 JPEG encode/decode를 동시에 처리할 여유
- RealSense SDK 내부 buffer와 warmup

특히 USB 2.0 camera가 raw YUYV로 잡히면 640x480@30도 bus 사용량이 커진다. MJPG로 잡혀야 USB bandwidth는 줄지만, 대신 decode/encode CPU 비용이 생긴다.

### 추정 1 — 3카메라 30fps보다 15fps 통일이 더 안정적일 수 있음

작은 manipulation task에서 30fps 이미지 3개를 안정적으로 처리하는 것보다, 15fps로 정확히 동기화되고 loop가 안정적인 편이 policy에는 더 나을 수 있다.

현재 front가 15fps이고 wrist가 30fps라면, dataset 30fps에서 front frame이 2 tick에 한 번 반복될 수 있다. 이는 camera 간 temporal alignment를 흐릴 수 있다.

### 추정 2 — 이전의 "10fps처럼 끊기는 움직임"은 runtime FPS와 policy 출력 noise가 함께 만든 현상일 수 있음

사용자는 이전 모델이 "끼익 움직이고 멈추고"를 반복했다고 보고했다. 이 현상은 다음이 합쳐져 생길 수 있다.

- loop가 30Hz를 못 맞춰 action update가 불규칙해짐.
- small batch checkpoint의 action target이 chunk마다 흔들림.
- ZMQ/camera queue latency가 관측을 늦게 전달함.
- gripper/phase transition에서 policy가 target을 평균화함.

따라서 "그래픽 연산능력 부족" 하나로 설명하기 어렵다. batch 64가 더 매끄러웠다는 사실도 GPU runtime 문제가 아니라 policy 출력 smoothness 문제일 가능성을 높인다.

### 확인된 것 4 — Rerun DISPLAY_DATA는 direct preview로 적합함

`DISPLAY_DATA=true`는 별도 프로세스가 카메라를 다시 여는 방식이 아니다. LeRobot record loop가 이미 읽은 observation frame을 Rerun에 표시한다.

따라서 구조는 다음과 같다.

```text
camera
-> LeRobot record direct read
   -> dataset frame
   -> Rerun display_data
```

이 방식은 기존 `21_record_with_preview.sh`의 ZMQ relay preview와 다르다.

```text
camera
-> ZMQ relay JPEG q80/base64
   -> record
   -> preview
```

따라서 앞으로 direct/raw dataset 수집에서는 `DISPLAY_DATA=true`, `RECORD_WITH_PREVIEW=false`를 표준으로 둔다.

## 영향 범위

- `config/lerobot/teleop.env`
  - ZMQ camera FPS, JPEG quality, camera key 구성.
- `config/lerobot/robot.env`
  - eval ZMQ/direct camera 설정.
- `scripts/lerobot/20_record_pen.sh`
  - direct record camera config를 조립하고 DISPLAY_DATA를 record runtime에 전달한다.
- `scripts/lerobot/23_record_task_session.sh`
  - 기본으로 20번 direct record를 호출하고, 21번 ZMQ preview는 legacy로만 호출한다.
- `scripts/lerobot/21_record_with_preview.sh`
  - ZMQ preview legacy wrapper.
- `scripts/lerobot/relay/realsense_relay.py`
  - RealSense capture, JPEG encode, ZMQ publish.
- `scripts/lerobot/relay/opencv_relay.py`
  - wrist camera capture, JPEG encode, ZMQ publish.
- `scripts/lerobot/32_run_policy.sh`
  - eval camera backend selection, relay auto-start.
- `scripts/lerobot/runtime/record_with_safety.py`
  - timing debug log.
- LeRobot upstream `t_record.py`
  - target FPS 대비 slow loop warning 발생 지점.

## 임시 회피

1. 표준 record는 direct + Rerun preview로 실행한다.

```bash
./scripts/lerobot/20_record_pen.sh
```

기본 `config/lerobot/record.env`가 다음 값을 갖는다.

```env
RECORD_CAMERA_BACKEND=direct
DISPLAY_DATA=true
RECORD_WITH_PREVIEW=false
START_PREVIEW=false
FPS=30
```

2. 기존 ZMQ dataset/policy 재현이 필요할 때만 legacy profile을 명시한다.

```bash
RECORD_ENV=config/lerobot/record_zmq_legacy.env RECORD_WITH_PREVIEW=true ./scripts/lerobot/23_record_task_session.sh
```

3. 3개 camera를 모두 15fps로 맞춘 profile/dataset을 별도로 테스트한다.

```env
FPS=15
ZMQ_FRONT_FPS=15
ZMQ_WRIST_LEFT_FPS=15
ZMQ_WRIST_RIGHT_FPS=15
EVAL_FRONT_FPS=15
EVAL_WRIST_LEFT_FPS=15
EVAL_WRIST_RIGHT_FPS=15
```

4. ZMQ JPEG quality를 올리는 실험과 FPS 안정성 실험을 분리한다.

```text
q80 @ 15fps
q95 @ 15fps
q80 @ 30fps
```

5. 실제 USB topology를 확인한다.

```bash
lsusb -t
v4l2-ctl --list-devices
v4l2-ctl -d <device> --list-formats-ext
```

6. record/eval 중 relay log에서 actual capture fps와 read failure를 확인한다.

7. 30fps가 꼭 필요하지 않다면, 우선 15fps로 안정적인 dataset/policy를 만든다.

## 영구 해결안

운영 기준은 `direct camera + DISPLAY_DATA/Rerun preview`로 정리했다. 다만 이 방식으로 새 dataset을 수집하고 재학습한 policy의 성공률 검증은 아직 남아 있다.

### 선택된 방향 — direct record/eval + Rerun preview

표준 설정:

```env
RECORD_CAMERA_BACKEND=direct
DISPLAY_DATA=true
RECORD_WITH_PREVIEW=false
START_PREVIEW=false
```

적용 파일:

```text
config/lerobot/record.env
scripts/lerobot/20_record_pen.sh
scripts/lerobot/23_record_task_session.sh
scripts/lerobot/21_record_with_preview.sh
```

기존 ZMQ 설정은 `config/lerobot/record_zmq_legacy.env`로 보존한다.

남은 검증:

```text
direct + Rerun preview로 pilot dataset 수집
25_review_dataset.sh로 영상/episode 확인
GPU 서버에서 3000 step 짧은 학습
eval도 direct backend로 실행
성공률/phase stall 여부 확인
```

아래 옵션들은 fallback 또는 장기 개선안이다.

### 옵션 A — 15fps 운영을 표준화

가장 단순하다. 작은 물체 manipulation에서 15fps로도 충분하면 모든 camera/dataset/eval FPS를 15로 통일한다.

장점:

- loop deadline이 66.7ms로 늘어나 안정성이 커진다.
- front/wrist temporal mismatch가 줄어든다.
- policy inference full tick 36ms가 budget 안에 들어온다.

단점:

- 빠른 손동작/짧은 contact phase의 temporal resolution이 낮아진다.

### 옵션 B — capture service를 개선

현재 ZMQ JSON/base64/JPEG 구조 대신 더 효율적인 frame sharing 구조를 만든다.

후보:

```text
shared memory
ZeroMQ multipart binary JPEG
JPEG q95/q100 without JSON/base64
raw frame IPC
GStreamer tee
```

목표:

- 카메라는 한 프로세스만 open한다.
- record/eval과 preview가 같은 frame을 본다.
- 불필요한 base64/JSON copy를 줄인다.
- train/eval pixel distribution을 일치시킨다.

### 옵션 C — direct record/eval + 별도 preview 포기 또는 delayed review

record/eval은 direct backend로 맞추고, 실시간 preview는 포기하거나 LeRobot 내부 display/review로 대체한다.

장점:

- ZMQ JPEG q80 재압축을 제거한다.
- train/eval path가 단순해진다.

단점:

- 같은 camera를 별도 preview 프로세스가 동시에 열면 device busy/FPS drop이 생길 수 있다.
- 사용자가 record 중 카메라를 보며 조정하기 어렵다.

이 옵션은 Rerun `DISPLAY_DATA=true`가 깔끔하게 동작하는 것을 확인하면서 우선순위가 낮아졌다.

## 시도 로그

### 시도 A — 30Hz slow loop 경고 기록 (✅ 성공)
- **날짜**: 2026-05-04
- **변경 내용**: `Record loop is running slower (24.0 Hz) than the target FPS (30 Hz)` 로그를 수집했다.
- **결과**: 성공 — policy가 ZMQ로 움직이기 시작한 뒤에도 runtime loop 안정성 문제가 남아 있음을 확인했다.
- **교훈**: camera backend mismatch와 runtime FPS 문제는 별도 이슈로 추적해야 한다.

### 시도 B — GPU 부족 가설 재검토 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**: batch 64 모델이 작은 batch 모델보다 더 매끄럽다는 관찰을 바탕으로 "GPU 연산 부족이면 batch 64가 더 좋아질 이유가 약하다"는 점을 기록했다.
- **결과**: 부분 성공 — inference 속도 자체보다 policy 출력 smoothness, camera/backend latency, control loop deadline 문제가 더 유력해졌다.
- **교훈**: 학습 batch size와 eval runtime FPS를 혼동하면 안 된다. batch 64는 inference compute를 줄이는 값이 아니다.

### 시도 C — 3카메라 30fps 불안정 원인 후보 정리 (조사 중)
- **날짜**: 2026-05-04
- **변경 내용**: USB bandwidth, UVC format, RealSense SDK, ZMQ JPEG/base64, CPU encode/decode, Python scheduling을 후보로 정리했다.
- **결과**: 미확정 — `lsusb -t`, `v4l2-ctl --list-formats-ext`, relay actual fps, CPU usage 측정이 필요하다.
- **교훈**: "USB3 + USB2 카메라니까 30fps가 당연히 된다"는 가정은 부족하다. 실제 negotiated format과 end-to-end pipeline cost를 봐야 한다.

### 시도 D — direct 30fps profile과 Rerun preview 확인 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**:
  - `record_direct_30fps.env`로 ZMQ/preview 없는 direct 30fps record baseline을 만들었다.
  - `DISPLAY_DATA=true`를 켜서 LeRobot/Rerun preview가 깔끔하게 뜨는 것을 확인했다.
  - `DISPLAY_DATA=true`는 별도 카메라 open이 아니라 record observation 표시 경로임을 확인했다.
- **결과**: 부분 성공 — direct record에서 Rerun preview를 사용할 수 있는 운영 가능성이 확인됐다. 실제 direct dataset 재학습/eval 성공률은 아직 미검증이다.
- **교훈**: preview를 위해 ZMQ relay를 쓸 필요가 없다. direct/raw record 분포를 유지하려면 `DISPLAY_DATA=true`가 더 적합하다.

### 시도 E — record.env를 direct + Rerun 표준으로 승격 (🔶 부분 성공)
- **날짜**: 2026-05-04
- **변경 내용**:
  - `config/lerobot/record.env`를 direct 30fps + `DISPLAY_DATA=true` + `RECORD_WITH_PREVIEW=false` 표준으로 변경했다.
  - 기존 ZMQ record 설정은 `config/lerobot/record_zmq_legacy.env`로 보존했다.
  - `record_direct_30fps.env`는 중복 profile이 되어 제거했다.
  - `scripts/lerobot/23_record_task_session.sh` 기본 경로를 20번 direct record로 맞추고, 21번은 legacy ZMQ preview로만 사용하게 안내했다.
  - `scripts/lerobot/21_record_with_preview.sh`에 legacy 경고를 추가했다.
- **결과**: 부분 성공 — 코드/설정 기준은 direct + Rerun으로 정리됐다. 실제로 이 경로로 수집한 dataset을 학습해 policy 품질이 회복되는지는 후속 검증이 필요하다.
- **교훈**: workflow 기준을 명확히 하지 않으면 `record=ZMQ`, `eval=direct` 같은 분포 mismatch가 다시 생긴다. 표준 record entrypoint는 `20_record_pen.sh`로 둔다.

## 관련 파일/링크

- `config/lerobot/teleop.env`
- `config/lerobot/record.env`
- `config/lerobot/record_zmq_legacy.env`
- `config/lerobot/robot.env`
- `config/lerobot/eval_buds_keys_left_v6_add45.env`
- `scripts/lerobot/relay/realsense_relay.py`
- `scripts/lerobot/relay/opencv_relay.py`
- `scripts/lerobot/32_run_policy.sh`
- `scripts/lerobot/runtime/record_with_safety.py`
- [005_policy_no_motion_observation_mismatch.md](./005_policy_no_motion_observation_mismatch.md)
- [006_policy_phase_stall_delta_batch_smoothness.md](./006_policy_phase_stall_delta_batch_smoothness.md)
