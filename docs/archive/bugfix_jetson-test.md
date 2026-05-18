# jetson-test 브랜치 버그픽스 정리

`jetson-test` 브랜치에서 `master` 분기 이후 처리한 버그픽스 모음. 시연 환경(1호기 Jetson Orin = j1, 2호기 Jetson Orin = j2) 통합 과정에서 드러난 문제들이 대부분이다.

순서는 최신 → 과거.

---

## 1. ACT 가동 시 D456(Top) 카메라 EBUSY 로 즉사
**Commit:** `fdaf683` fix(act): D456 baton-pass + lerobot 가 점유한 동안 FE Top View 미러
**파일:** `embedded/scripts/top_to_server.py`, `embedded/scripts/lerobot/32_run_policy.sh`, `embedded/scripts/lerobot/runtime/record_with_safety.py`

- **증상:** `00c49f5` 로 D456 Top 카메라가 1호기→2호기로 이전된 뒤, 2호기에서 `top_to_server.py` 가 D456 을 상시 점유. ACT 정책 진입 시 lerobot 이 D456 을 열지 못하고 EBUSY 로 즉시 사망.
- **원인:** `32_run_policy.sh` 의 baton-pass(센더 일시 종료 → lerobot 점유 → 종료 후 재기동) 패턴이 wrist 카메라만 대상으로 짜여 있어 top 이 빠져 있었음.
- **수정:**
  1. `top_to_server.py` 에 SIGTERM 핸들러를 추가해 `pkill -SIGTERM` 시 KeyboardInterrupt 로 변환, `finally` 의 `camera.stop()` 도달 보장(wrist 와 동일 패턴).
  2. `32_run_policy.sh` 에 top baton SIGTERM + on_exit 재기동 블록 추가.
  3. `record_with_safety.py` 의 `LEROBOT_TO_BE_CAMERA_ID` 에 `front→top` 매핑 추가 → ACT 점유 동안 FE Top View 가 정책 시야 그대로 미러. `patched_get_observation` 5fps throttle 적용(30Hz JPEG 인코딩 CPU 낭비 회피).

---

## 2. LCD 터치 모드 변경이 DB/ACT/FE 어디에도 반영 안 됨
**Commit:** `4477c83` fix(mode): LCD 터치도 BE /api/robot/mode 로 통합
**파일:** `embedded/main.py`, `embedded/network/ws_publisher.py`

- **증상:** LCD 터치로 모드를 바꿔도 History DB 미저장 / ACT 시퀀스(`run_mode_sequence`) 미트리거 / FE 모드 표시 미갱신 / BE state_manager 미갱신.
- **원인:** LCD 터치는 `MODE_STATE.set` 만 호출하고 `ws_publisher` 가 status WS 메시지를 2호기 `server.py` 로 보내는 구조였는데, `server.py` 분기에 status 핸들러가 없어 broadcast 가 끊어졌고 BE `jetson_bridge` 의 status 핸들러도 dead code 였음. 음성 STT 는 `/api/robot/command`, FE 는 `/api/robot/mode` 로 BE 진입했지만 LCD 만 BE REST 진입점이 없었음.
- **수정:** LCD `on_touch_event` 콜백을 `_on_lcd_touch` 로 분리, `MODE_STATE.set`(LCD 즉각 피드백)은 유지하되 `httpx.Client` 로 BE `/api/robot/mode` 를 daemon 스레드(5s timeout)로 호출. `ws_publisher` 의 status WS 송출/`_on_mode_change`/subscribe 관련 dead code 제거.

---

## 3. E-Stop 발동돼도 FE 오버레이가 안 뜸
**Commit:** `d6afe90` fix(voice): e_stop payload 에 eStopped 필드 박아 FE 오버레이 발동
**파일:** `embedded/network/ws_publisher.py`

- **증상:** 음성 "멈춰" / LCD 터치 E-Stop 이 발동돼도 FE 가 조용함.
- **원인:** `useJabisWebSocket.ts:132` 가 `data.eStopped`(camelCase) boolean 으로 게이팅하는데, 1호기 `ws_publisher` 는 `data.reason` 만 보내고 있었음. BE Web UI 경로는 자체 broadcast 에서 `e_stopped` 를 찍어 `snakeToCamel` 변환 통과했으나 1호기 직송 경로는 그렇지 않았음.
- **수정:** source 단(`ws_publisher`)에서 `eStopped=True` 를 직접 박아 `server.py`/BE `jetson_bridge` 가 raw relay 만 해도 FE 게이팅이 정상 동작. `send_estop_resume` 도 대칭으로 `eStopped=False` 명시.

---

## 4. libcudss 동적링크 실패 + perception 로그 도배
**Commit:** `827df45` fix: libcudss LD_LIBRARY_PATH + perception broadcast 로그 도배 차단
**파일:** `j1.sh`, `embedded/network/client.py`

- **증상 A:** torch 2.10(dustynv) 가 `libcudss` 를 못 찾아 import 단계에서 실패. `run_master.py` 가 vision 서브프로세스 cwd 를 `embedded/` 로 바꾸므로 상대경로는 `embedded/embedded/...` 로 풀려 미스매치.
- **수정 A:** `j1.sh` 가 `nvidia-cudss-cu12` wheel 의 `.so` 경로를 **절대경로**로 `LD_LIBRARY_PATH` 에 추가.
- **증상 B:** 2호기 `server.py` 가 perception broadcast 를 모든 WS 클라이언트에 echo 하는데 1호기는 이 메시지를 소비하지 않으면서 INFO 로그로 분당 수백 줄 출력 → 콘솔 가독성 0.
- **수정 B:** `network/client.py` 에서 perception broadcast 로그를 INFO → DEBUG.

---

## 5. j2.sh 가 wrist 디바이스를 오인 점유
**Commit:** `8ff6939` fix(j2): host.local.env 를 source 해서 wrist sender 디바이스 오인 점유 차단
**파일:** `j2.sh`

- **증상:** 2호기에서 (a) Right Wrist 슬롯에 Top 카메라 영상이 흐르고 (b) `top_to_server.py` 가 `RealsenseCamera.start()` 에서 errno=16 EBUSY 로 사망.
- **원인:** `j2.sh` 가 `host.local.env` 를 source 하지 않으면 `wrist_to_server.py` 의 `HOST_WRIST_*_DEVICE` 가 비어 정수 인덱스(0/1) fallback 으로 떨어짐. `cv2.VideoCapture(1)` 이 GSTREAMER 백엔드를 통해 D456 의 `/dev/video9`(IR/metadata interface) 를 잡아버림.
- **수정:** `j2.sh` 에 `host.local.env` source 추가. `sh j2.sh`(dash) 호환 위해 POSIX `[ ]` + `.` 사용.

---

## 6. 음성 스택 numpy/opencv ABI 충돌 + wake word framework 혼재
**Commit:** `e74c8fe` fix(voice): numpy<2 강제 + wake word inference_framework=onnx
**파일:** `embedded/pyproject.toml`, `embedded/main.py`, `embedded/uv.lock`

- **증상:** 음성/wake word 파이프라인 import 실패. `tflite-runtime`/`mediapipe` 가 numpy<2 ABI 로 컴파일된 반면 lerobot 0.4.4 가 numpy>=2 를 요구.
- **수정:**
  - `numpy>=2.0.0,<2.3.0` → `numpy>=1.26,<2`
  - `opencv-python>=4.10,<4.11` (4.13 은 numpy>=2 요구)
  - `[tool.uv] override-dependencies = ["numpy<2"]` 로 lerobot 의 요구를 1호기 환경에서 풀어줌.
  - `MultiWakeWordDetector(inference_framework="onnx")` 명시. `KEYWORD_MODELS` 가 `hey_jarvis`(내장) + `stop_ko.onnx` 혼합이라 단일 framework 강제 필요.

---

## 7. torch wheel 이 Orin SM_87 미지원 → cudaErrorNoKernelImageForDevice
**Commit:** `808ae29` fix(embedded): torch wheel 인덱스를 dustynv 미러로 교체
**파일:** `embedded/pyproject.toml`, `embedded/uv.lock`

- **증상:** ACT 추론 시 `cudaErrorNoKernelImageForDevice`.
- **원인:** `download.pytorch.org/whl/cu126` 의 wheel 은 SBSA(SM_80/90) 빌드만 제공. Jetson Orin(SM_87) kernel 호출 불가.
- **수정:** torch wheel 인덱스를 `pypi.jetson-ai-lab.io/jp6/cu126`(JetPack 6 + Orin cp310 aarch64) 로 영구 전환. 티켓 328 후속.

---

## 8. /api/robot/mode 가 mode_switch 명령을 2호기에 송출하지 않음
**Commit:** `4abf43b` fix: /api/robot/mode 라우트가 mode_switch 명령을 2호기에 송출하도록
**파일:** `be/app/api/robot.py`

- **증상:** "외출" 등 모드 클릭 시 lerobot 정책이 무동작.
- **원인:** `_current_mode` 캐시만 갱신하고 끝남 → 2호기 `server.py` 의 `run_mode_sequence` 미트리거.
- **수정:** `/command` 라우트(action=mode_switch) 와 동일 패턴 적용.
  - `def` → `async def` + session 의존성 추가.
  - e_stop 상태에서 mode_switch 차단(idle 만 허용).
  - History DB 에 mode_switch 이력 저장.
  - `jetson_bridge.send_message` 로 2호기 `server.py` 에 mode_switch payload 송출 → `MODE_STEPS[mode]` 시퀀스 → `32_run_policy.sh`.
  - 실연결 실패 시 mock 모드 아니면 `code:4001` 반환 → FE 낙관적 업데이트 롤백.
  - `mode_change` FE broadcast 는 `jetson_bridge:118` 의 status 회신 broadcast 가 처리(중복 방지).

---

## 공통 패턴 메모

- **카메라 점유 충돌**: D456 1호기→2호기 이전이 도화선. host.local.env 미적용·baton-pass 누락·정수 인덱스 fallback 등 점유 경합이 반복적으로 발생. 새 카메라/센더 추가 시 (a) `host.local.env` 매핑, (b) `32_run_policy.sh` baton SIGTERM/재기동 블록, (c) `record_with_safety.py` 카메라 ID 매핑 세 곳을 함께 갱신해야 함.
- **모드 변경 진입점 일원화**: 음성/FE/LCD 모두 BE `/api/robot/mode` 로 들어오도록 통합. 각 진입점이 별도 경로를 가지면 DB·ACT·FE 동기화가 침묵 결함으로 이어짐.
- **WS payload self-describe**: e_stop 같은 상태 게이트 필드는 source 에서 박아두면 모든 relay 가 raw 통과해도 FE 가 정상 동작. consumer 마다 변환 로직 두지 말 것.
- **Jetson Orin 환경**: torch/numpy/opencv 등 ABI 의존성은 dustynv·jetson-ai-lab 미러 우선, lerobot(2호기 전용)의 요구사항은 `[tool.uv] override-dependencies` 로 1호기에서 격리.
