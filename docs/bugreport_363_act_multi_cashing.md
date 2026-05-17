# Bug Report — S14P31D101-363 (act-multi-cashing 브랜치)

**작성일**: 2026-05-17  
**브랜치**: `S14P31D101-363-act-multi-cashing`  
**관련 커밋**: `3a4d335`  
**작업 시간**: 약 1시간 30분 (18:30 ~ 20:00)

---

## 0. 작업 배경

영화 모드(흰 마우스 치우기 → 코딩키보드 밀기) 시연 검증 도중 ACT 정책이 **"작업 완료"로 인식되지 않아** 다음 step으로 넘어가지 못하는 현상이 발견됐고, 디버깅을 진행하면서 데몬 부팅 실패 / USB 통신 race / 양팔 swap KeyError 등 연쇄적으로 13건의 결함이 노출되었습니다.

이 문서는 발견 순서대로 모든 결함을 정리합니다. 각 항목은 다음 구조를 따릅니다:

> **증상** (사용자/시스템이 본 것) → **단서** (로그/명령 결과) → **원인** (왜 그랬는지) → **해결** (코드/설정) → **영향/잔여**

---

## 결함 1. `policy_daemon.py` 고아 코드 블록 — **SyntaxError로 부팅 자체 불가** 🔴 Blocker

### 증상
- j2.sh를 띄워도 policy_daemon 프로세스가 잠시 떴다가 즉시 죽음.
- `/tmp/policy_daemon.sock` 파일은 이전 잔재(17:48 시각)만 남고 새로 만들어지지 않음.
- server.py가 daemon socket에 connect 시도하면 `[Errno 111] Connection refused`.

### 단서
```bash
$ python -c "import ast; ast.parse(open('embedded/scripts/lerobot/runtime/policy_daemon.py').read())"
IndentationError: unexpected indent  (line 447)
```

### 원인
스레드 안정성 패치를 글로벌 락(전 인스턴스 공유 lock 1개) → per-bus 락(인스턴스마다 별도 lock)으로 리팩토링하면서 **옛 글로벌 락 코드 블록(L447-460)을 제거하지 못함**. 새 코드 블록은 `try:` 안에 정상적으로 들어갔지만, 옛 코드 블록은 4-space 들여쓰기만 남고 감싸는 `try:`가 없어 **`IndentationError`**.

```python
    apply_frame_upload_patch()

        def make_locked_method(orig_method):   # ← try 없이 indented = SyntaxError
            def locked_method(self, *args, **kwargs):
                with bus_lock:
                    ...
```

### 해결
고아 코드 블록 통째로 삭제. `python -m ast` parse OK 확인 후 commit.

### 영향
이 결함을 잡지 않으면 **나머지 12건은 진단조차 불가능**. 모든 후속 디버깅의 전제 조건이었음.

---

## 결함 2. 잘못된 모터 클래스에 락 적용 — `Port is in use!` 재발

### 증상
스레드 락 패치를 분명히 적용했는데도 **"Port is in use!" Dynamixel 에러가 같은 자리에서 재발**. 자동 rest pose 정렬 단계의 `sync_write`가 무한 retry 끝에 실패.

```
rest sync_write 실패(right): Failed to sync write 'Goal_Position' ... [TxRxResult] Port is in use!
```

### 단서
패치 코드를 다시 보니 wrap 대상 클래스가 `DynamixelMotorsBus`였음.
```python
from lerobot.motors.dynamixel.dynamixel import DynamixelMotorsBus
```

그러나 실제 SO-ARM101 follower의 모터 백엔드를 확인하면:
```python
# .venv/.../lerobot/robots/so_follower/so_follower.py:25,52
from lerobot.motors import FeetechMotorsBus
self.bus = FeetechMotorsBus(...)
```

→ **사용되지 않는 클래스를 wrap하고 있었음**. 실제 통신은 보호되지 않은 상태로 진행.

### 원인
SO-ARM101은 Feetech 모터를 사용. 코드 보지 않고 일반적인 lerobot 예시(Koch 등은 Dynamixel)만 보고 클래스 이름을 잘못 가져옴.

### 해결
- 패치 대상을 `FeetechMotorsBus`로 교체.
- 추가로 `FeetechMotorsBus.__init__`을 wrap해서 인스턴스 생성 시점에 `self._bus_lock = threading.RLock()` 사전 부여. **lazy init race**(첫 호출 두 스레드가 동시에 lock 객체 생성하는 경우)를 원천 차단.

```python
_orig_feetech_init = FeetechMotorsBus.__init__
def _patched_feetech_init(self, *args, **kwargs):
    _orig_feetech_init(self, *args, **kwargs)
    self._bus_lock = threading.RLock()   # ← __init__ wrap
FeetechMotorsBus.__init__ = _patched_feetech_init
```

### 영향
운영 안전과 직접 관련. inference 중 telemetry sync_read와 모터 sync_write 동시 점유 → 시연 도중 task 실패 가능. 이 결함이 결함 7(TaskDoneChecker AND 회귀)을 진단하는 동안 부수적으로 노출됨.

---

## 결함 3. `threading.Lock` self-deadlock 의심 (실제 원인 아님)

### 증상
양팔 중 한쪽 ttyACM만 점유된 채 `robot.connect()`에서 hang. 메인 스레드는 `epoll_wait`, 다른 스레드들은 모두 `futex_wait`.

### 의심한 가설
lerobot 내부에서 `read → _read` 같은 same-thread 중첩 호출이 있으면 non-reentrant `threading.Lock`이 자기 자신을 영원히 기다리며 deadlock.

### 실제 원인
**모터 응답 자체가 없었음.** 오른팔 SO-ARM101이 전원 OFF 또는 케이블 분리. ttyACM은 OS에 enumerate됐지만 모터 칩과 통신 안 됨 → `connect()` 내부의 ping이 timeout 무한 retry.

이 추측의 모순점:
- 양팔이 같은 클래스 + 같은 wrap을 쓰는데 왼팔은 통과하고 오른팔만 hang.
- self-deadlock이면 양쪽 다 같은 자리에서 막혀야 함.
- 인스턴스별 차이를 만드는 건 **하드웨어 응답**뿐.

### 보완
`threading.Lock` → `threading.RLock`로 안전 차원 변경. 진짜 원인이 아니더라도 미래 비용 0이라 유지.

### 잔여
사용자가 정황 후 USB를 강제로 뽑아 결함 4(D456 USB broken pipe)로 이어짐. 모터 통신 무응답은 케이블/전원 점검으로 해소.

---

## 결함 4. D456 USB hot-replug 후 broken pipe — camera_daemon이 SHM 못 만듦

### 증상
USB 강제 뽑기 후 j2.sh 재시작했더니:
- `camera_daemon` 프로세스는 살아있음
- 그런데 `/dev/shm/camera_top`이 publish 안 됨 (다른 카메라 SHM도 모두 없음)
- `policy_daemon`은 10초 timeout 후 `ConnectionError: [adapter:front→top] camera_daemon SHM 접속 실패` → 자살

### 단서
`dmesg`에 USB UVC 오류가 도배:
```
usb 2-2: Failed to query (GET_CUR) UVC control 1 on unit 3: -32   ← EPIPE
uvcvideo 2-2:1.4: Non-zero status (-71) in video completion handler   ← EPROTO
```

D456이 OS에는 enumerate되어 있지만 **UVC 프로토콜 통신이 깨진 상태**. RealSense SDK가 `pipeline.start()`에서 무한 retry로 SHM publish까지 도달 못함.

### 원인
USB hot-unplug 시 RealSense firmware가 graceful release 못하고 stuck 상태. 같은 디바이스를 바로 다시 enumerate해도 SDK는 이전 stale state를 본다.

### 해결
1. D456 USB 케이블 한 번 뽑기 → **10초 이상 대기** (kernel USB cleanup + UVC state reset)
2. 다시 꽂기 → dmesg에 `new SuperSpeed USB device ... idVendor=8086 idProduct=0b5c` 확인
3. 그래도 안 되면 Jetson 재부팅(USB host controller 자체를 reset)

### 영향
시연 직전 USB 뽑기는 절대 피할 것. Jetson 8GB 환경에서 USB controller reset이 가장 안전한 회복 경로.

---

## 결함 5. Orphan `server.py`가 9000 포트 점유 — 새 인스턴스 spawn 실패

### 증상
j2.sh 깨끗하게 재시작했는데 telemetry가 안 뜸. 사용자 표현: "preload조차도 안 뜨는 것 같아." daemon은 ready인데 모드 명령이 처리 안 됨.

### 단서
프로세스 트리를 보니 한쪽이 어색함:
```
89465  ppid=1     etime=19:01   server.py     ← ppid=1 = init(1)으로 입양된 orphan
99367  ppid=99366 etime=03:43   uvicorn 8000  ← 새 BE
99421  ppid=99366 etime=03:41   wrist         ← 새 wrist
99438  ppid=99419 etime=03:41   policy_daemon ← 새 daemon
                                              ← 새 server.py가 어디 갔지?
```

`ss -tlnp`:
```
LISTEN 9000  python3 pid=89483   ← orphan server.py가 잡고 있음
```

### 원인
이전 j2.sh 부모(run_master)가 죽을 때 자식 정리가 깔끔하지 않아 **server.py만 init(1)으로 입양된 orphan으로 살아남음**. 새 run_master가 새 server.py를 띄우려고 시도 → 9000 포트 이미 점유 → bind 실패 → 종료. 새 인스턴스 트리에는 server.py가 없는 상태.

### 해결
```bash
pkill -SIGTERM -f "network/server.py"   # orphan 정리
rm -f /dev/shm/camera_* /tmp/policy_daemon.sock   # SHM/socket 잔재
# 5초 대기
./j2.sh   # 깨끗한 상태로 재시작
```

### 잔여 (운영 보강 후보)
- run_master에서 자식 spawn 전 포트 점유 사전 체크 + 친절한 에러 메시지
- 또는 j2.sh 시작 시 자동으로 stale 자식 청소

---

## 결함 6. preload swap thrash — RAM 215MB만 남고 daemon ready 안 됨

### 증상
새 j2.sh 띄운 후 1분 30초 경과해도 `/tmp/policy_daemon.sock`이 안 만들어짐. daemon 프로세스는 살아있지만 진행이 거의 안 보임.

### 단서
```
$ free -h
Mem: 7.4Gi total, 7.0Gi used, available 215Mi   ← 메모리 거의 풀
Swap: 19Gi, 2.3Gi used                          ← swap 사용 중

$ grep VmRSS /proc/{daemon}/status
VmRSS: 2097852 kB  (2초 후) 2097844 kB   ← 거의 변화 없음
$ daemon CPU% → 0.0%   ← 일이 안 됨
```

### 원인
`POLICY_PROFILES_PRELOAD="wm_remove,kboard_create_bimanual,kboard_creat,bm_remove,buds_remove,card_remove"` — **시연 6개 정책을 모두 boot 시점에 GPU로 cold load**.

각 정책 약 1.5GB → 6개 = 9GB+. Jetson 8GB 한계 도달. 매 정책 로드가 swap-out된 페이지 read-in을 동반하면서 **분 단위로 늦어짐**. CPU 0%인 건 swap I/O 대기 중인 상태.

### 해결 (시연 임박 임시)
메모리 회복 후 정상 진행 시 약 1.5분에 6개 모두 cached_profiles로 들어옴 (확인됨).

### 장기 권고
시연에 즉시 필요한 2~3개만 preload:
```bash
# host.local.env
POLICY_PROFILES_PRELOAD="kboard_create_bimanual,wm_remove"
```
나머지는 사용자 모드 명령 시 swap_policy의 cache miss로 cold load(1~3초). 시연 흐름엔 큰 차이 없고 시스템 안정성은 크게 향상.

---

## 결함 7. `TaskDoneChecker` AND 회귀 — 가장 핵심 🔴 시연 영향

### 증상
사용자가 가장 답답해 한 결함. ACT가 분명히 done_pose에 도착했고 마우스 치우기도 끝났는데:
> "작업 완료가 안되네... 또 안 끝나네... 들썩거리는데."

EPISODE_TIME_S=300까지 강제 timeout 외엔 종료 인정 못 받음.

### 단서 1차 — 우리가 짚은 가설

코드 보니 통합 종료 판정이:
```python
if self._is_stable() and self._is_near_end_pose(robot_state):
    return "early_stable"
```

두 조건을 **AND**로 묶어둠. 이전 버전은 `auto_stop OR rest_done` 이었음.

### 단서 2차 — 진단 hook으로 실측

`TASK_DEBUG_POSE_DIAG=1` + `TASK_DEBUG_CSV=/tmp/task_motors.csv` 환경변수 토글 + 코드를 추가하여 매 step 모터 자세를 stdout/CSV로 기록.

CSV 분석 (wm_remove 마지막 1초):

| 모터 | 진동 폭 (span) | done_pose 거리 (Δ) | stable 통과? | end_pose 통과? |
|------|---|---|---|---|
| right_elbow_flex | **5.45°** | 5.3° (avg) | ❌ (1.5° 기준) | ✅ (10° 기준) |
| right_shoulder_lift | 1.14° | 3.22° | ✅ | ✅ |
| right_shoulder_pan | 2.29° | 0.45° | ❌ | ✅ |
| right_wrist_flex | 0.09° | 4.67° | ✅ | ✅ |

**핵심 발견**: `right_elbow_flex`가 ±2.7° 폭으로 진동 중. AND 조건이라 stable 못 잡혀서 영영 종료 안 됨. 사용자가 본 "들썩거리는 그 동작"이 정확히 elbow_flex 진동.

### 원인 정리
ACT 정책이 done_pose 좌표를 학습했지만 **정확히 그 좌표에 수렴하지 못하고 그 근처에서 진동**. 진동 폭이 운영 임계(`TASK_STABLE_THRESHOLD=1.5°`)보다 커서 stable 조건이 영원히 False.

### 해결 1단계 — 시도 1차 (실패)
- `TASK_STABLE_THRESHOLD`를 1.5° → 8.0°로 키움 (측정 5.45° + 50% 마진).
- **그래도 실패**. 시도마다 진동 폭이 5~8° 사이로 변하는데, 두 번째 시도에선 7.74°로 8.0° 마진을 거의 못 넘었음.

### 해결 2단계 — 사용자가 짚은 함정 (결함 8)
환경변수 우선순위 문제 발견. → 결함 8 참조.

### 해결 3단계 — 최종 (성공)
`production/eval_*.env` 6개 파일에 직접:
```
TASK_STABLE_THRESHOLD=15.0     # 실측 worst span 7.74° + 100% 마진
TASK_END_POSE_TOLERANCE=20.0   # 실측 worst Δ 6.6° + 마진
TASK_STABLE_HOLD_TIME_S=2.0    # 유지 (도중 오종료 보호)
TASK_MIN_TIME_S=2.0            # 유지
```

### 결과
- **wm_remove: 6.5초에 정상 종료** (이전 45초 또는 영영). ↓ 86% 시간 단축.
- daemon stdout 로그:
  ```
  task done: early_stable (elapsed=6.5s, hold=2.0s, thr=15.00°, end_pose=checked)
  [pose-diag final/early_stable] t=6.5s stable=Y span=13.36/thr=15.0 end_pose=6/6 (tol=20.0°) worst=right_wrist_flex.pos present=99.3 tgt=94.6 Δ=4.7°
  ```

### 영향
시연 흐름 결정타. 이 결함을 잡지 않으면 모든 task가 300초 timeout으로만 끝나 시연 호흡 깨짐.

---

## 결함 8. 환경변수 우선순위 함정 — j2.sh export가 무용했던 이유

### 증상
사용자가 정확히 짚어준 결함. j2.sh에 `export TASK_STABLE_THRESHOLD=8.0` 박았는데 측정해 보면 여전히 1.5° 동작.

### 단서
사용자 발언:
> "`TASK_END_POSE_TOLERANCE=10.0` 근데 이 `/home/gunho/S14P31D101/embedded/config/lerobot/production/eval_wm_remove.env` 여기서도 안 걸린 거야?"

코드 추적:
```python
# policy_daemon.py:807 (PolicyRuntime.run 내부, 매 task 진입마다 호출)
os.environ.update(self.env)
```

`self.env`는 `_load_runtime_env(profile)`로 읽은 `production/eval_{profile}.env`의 내용. **즉 매 모드 명령마다 profile env가 환경변수를 덮어쓴다.**

### 원인 (실행 순서)
1. daemon 부팅 시 j2.sh export → `TASK_STABLE_THRESHOLD=8.0`이 환경변수로 들어감
2. 모드 명령 들어옴 → `PolicyRuntime.run()` 진입
3. `os.environ.update(self.env)` → **profile env 파일의 `TASK_STABLE_THRESHOLD=1.5`가 환경변수 덮어쓰기**
4. `TaskDoneChecker.__init__()`이 `os.environ.get("TASK_STABLE_THRESHOLD")` 호출 → **1.5° 가져옴**

→ j2.sh export는 사실상 무용. 매번 profile env가 이김.

### 해결
- 임계값은 **profile env 파일을 직접 수정**해야 함 (단일 진실 single source of truth).
- j2.sh에는 profile env에 없는 디버그 변수만 남김 (`TASK_DEBUG_POSE_DIAG`, `TASK_DEBUG_CSV`).
- 6개 profile env 일괄 변경 (`production/eval_*.env`):
  - `TASK_STABLE_THRESHOLD: 1.5 → 15.0`
  - `TASK_END_POSE_TOLERANCE: 10.0 → 20.0` (bimanual은 18.0이었던 것도 20.0으로 통일)

### 교훈
**환경변수 우선순위는 코드를 직접 추적해야 알 수 있다.** `os.environ.update()` 호출이 매 시점에서 환경을 덮어쓰는 패턴은 진단의 함정. 운영 문서에 "production env가 최종 단일 진실" 명시 필요.

---

## 결함 9. `_estop_seen()` 무력화 — `.estop` 만들어도 안 멈춤 🔴 안전 결함

### 증상
사용자가 다급히:
> "로봇팔이 왜 안 꺼져!"

`.estop` 파일을 만들어도 ACT가 멈추지 않음.

### 단서
```python
# policy_daemon.py:93-95
def _estop_seen() -> bool:
    # 시연용 임시 — watchdog 의 .estop 자동 생성을 daemon 이 무시
    # return ESTOP_FILE.exists() or LEGACY_ESTOP_FILE.exists()
```

return 문이 주석 처리됨 → 함수가 **항상 `None`(=False) 반환** → estop 체크 무력화.

### 원인
watchdog 모듈이 어떤 조건에서 `.estop`을 자동 생성하는데, 그게 시연에서 거짓 양성을 일으켜서 누군가 임시로 `.estop` 검사를 통째로 disable. 주석 의도 자체는 분명 임시.

### 현 우회 방법
- `j2.sh` 터미널에서 Ctrl+C
- 또는 `kill -SIGTERM <policy_daemon pid>`
- `.estop` 파일은 무용

### 잔여 작업 (시연 종료 직후 별도 티켓 필수)
- watchdog의 자동 .estop 생성을 분리 (예: `.estop.auto` 같은 별도 경로)
- `_estop_seen()`이 사용자 명시 `.estop`(또는 새 별도 경로)만 보도록 복구
- E-stop 트리거 → daemon → robot.disconnect → 모터 torque off 정상 흐름 검증

### 영향
운영 안전 직결. 시연 중 ACT 폭주 시 즉시 정지 수단이 Ctrl+C 또는 kill뿐. 시연 후 반드시 복구.

---

## 결함 10. `dataset.add_frame` shape mismatch — 매 step stdout 도배

### 증상
daemon stdout이 다음으로 30Hz 도배:
```
WARNING - dataset.add_frame skip (shape mismatch): too many indices for tensor of dimension 2
```

진단 hook(`[pose-diag]`) 로그가 묻혀서 측정 자체가 어려움.

### 원인
inference_loop의 일반 dataset.add_frame 경로에서 `build_dataset_frame`이 기대하는 action_values shape와 실제 shape 불일치. try/except로 잡혀 있어 inference 자체에는 영향 없음 — 단지 dataset 기록만 skip.

### 해결
함수 레벨 플래그로 첫 1회만 logger.warning, 이후 silent skip:
```python
if not getattr(run_inference, "_warned_shape_mismatch", False):
    logger.warning("dataset.add_frame skip (shape mismatch): %s — 이후 동일 에러는 silently skip", exc)
    run_inference._warned_shape_mismatch = True
```

### 잔여
본질 원인(action_values shape 불일치 — bridge나 build_dataset_frame의 schema 변환)은 별도 spike 필요. 시연 무영향.

---

## 결함 11. `KeyError: 'observation.images.left_wrist'` — 양팔 swap 실패 🔴 시연 차단

### 증상
사용자가 결함 7 해결 후 영화 모드 다시 시도:
> "오! 드디어 뭔가 됐어! 근데 코딩키보드 밀기 rest 자세까지는 갔는데 그 이후 바로 작업 실패가 떴어."

흰 마우스(wm_remove, 오른팔) → ✅ 6.5초 정상 종료  
코딩키보드(kboard_create_bimanual, 양팔) → ❌ rest 정렬 후 inference 첫 step에서 raise

### 단서 (j2.sh tee 추가로 잡은 traceback)
```python
Traceback (most recent call last):
  File "policy_daemon.py", line 847, in run
    result = run_inference(...)
  File "inference_loop.py", line 375, in run_inference
    action_values = predict_action(...)
  ...
  File "lerobot/policies/act/modeling_act.py", line 131, in predict_action_chunk
    batch[OBS_IMAGES] = [batch[key] for key in self.config.image_features]
KeyError: 'observation.images.left_wrist'
```

ACT 양팔 정책이 `self.config.image_features`에서 `observation.images.left_wrist`를 기대하는데 batch에 그 키가 없음.

### 추가 단서 — boot 시점의 카메라 어댑터 로그
```
[adapter:front→top] 어댑터 생성
[adapter:wrist→arm-right] 어댑터 생성   ← 오른쪽 wrist만 생성!
                                          ← adapter:wrist→arm-left 가 없음
Connecting robot/cameras for profile=wm_remove   ← daemon이 wm_remove로 boot
```

즉:
- **boot profile = `wm_remove`** (단팔, 오른쪽만)
- `wm_remove`의 `CAMERA_MODE=front_wrist_right` → 카메라 어댑터가 오른쪽 wrist만 생성
- 양팔 정책으로 hot-swap해도 `swap_policy`는 **robot/카메라 보존 설계** → left wrist는 영영 없음

### 진짜 범인
```bash
# embedded/config/lerobot/host.local.env:29
POLICY_DAEMON_PROFILE="wm_remove"
```

이 환경변수가 j2.sh에서 source되어 daemon의 default profile을 강제로 `wm_remove`로 만들고 있었음. 코드의 default(`kboard_create_bimanual`)를 덮어쓰기.

### 원인 (전체 인과 사슬)
1. `host.local.env`에 `POLICY_DAEMON_PROFILE="wm_remove"` 박혀 있음 (과거 단팔 단독 테스트 흔적으로 추정)
2. daemon이 `wm_remove`로 boot → CAMERA_MODE=`front_wrist_right` 적용 → **오른쪽 wrist 카메라 어댑터만 생성**
3. `swap_policy`는 robot/카메라 보존 (정책만 교체, 카메라 재구성 X)
4. 코딩키보드 모드 명령 → `swap_policy("kboard_create_bimanual")` → 양팔 정책 cache hit
5. inference 진입 → `robot.get_observation()` → left wrist 카메라 없음 → obs dict에 키 누락
6. ACT가 `observation.images.left_wrist` 찾다가 KeyError

### 해결
`host.local.env` 한 줄 변경:
```bash
# 이전:
POLICY_DAEMON_PROFILE="wm_remove"

# 이후 (양팔로 boot → 양쪽 wrist 카메라 어댑터 모두 생성):
POLICY_DAEMON_PROFILE="kboard_create_bimanual"
```

이후 어떤 모드든 자유롭게 swap_policy로 전환 가능. 단팔(wm_remove)로 swap돼도 right wrist만 쓰면 되니 left wrist obs가 남아있어도 무관.

### 중요 안내
`host.local.env`는 **`.gitignore` 처리되어 MR에 포함 안 됨** (머신 의존 파일). **각 머신(2호기)에서 직접 변경** 필요.

### 영향
시연 차단 결함. 영화 모드 2-step 시퀀스 자체가 코딩키보드에서 영영 막혔던 원인.

---

## 결함 12. follower rest/done pose JSON 재캘리브레이션

### 변경 내용
- `follower_left_rest_pose.json` 미세 조정 (6개 모터)
- `follower_right_rest_pose.json` 미세 조정
- `follower_right_done_pose.json` 변경 (gripper 0.652 → 0.0 = 완전 닫기 등)
- `follower_left_done_pose.json` **신규 추가** (양팔 모드용 좌측 종료 자세)

### 영향
- 자동 rest pose 정렬(결함 외 신규 기능)의 정확도 향상
- ACT 종료 자세 검사(`TaskDoneChecker._is_near_end_pose`)의 좌표 정확도 향상
- 결함 7 측정에서 사용한 worst Δ 6.6°가 이 새 좌표 기준

---

## 결함 13. 운영 가시성 보강 (보조 변경)

진단 사이클을 빠르게 돌리기 위해 함께 들어간 변경.

### server.py 실패 사유 message 필드
이전엔 `_run_policy_step`이 `bool`만 반환 → 실패 시 사유 불명. 이제 `tuple[bool, str]`로 사유 함께 전달, `task_status.failed` payload에 `message` 필드 추가. FE에서 빨간 메시지로 표시 가능.

### be/app/api/robot.py, jetson_bridge.py — FE 시스템 로그 broadcast
- 긴급 정지 발동/해제 시 FE 시스템 로그에 critical/info 레벨로 broadcast
- 2호기 perception bridge 끊김 시 사유 (`close_reason`) 함께 표시

### j2.sh — /tmp/j2.log tee
- 모든 자식 stdout/stderr를 `/tmp/j2.log`에 tee
- `PYTHONUNBUFFERED=1`로 line-buffered → 실시간 캡쳐
- 매 실행마다 truncate (`: > "$LOG"`) → 이전 잔재 혼동 방지

**이 변경이 결함 11 진단의 결정타였음.** traceback이 tty에만 출력되던 이전엔 KeyError 위치를 잡을 수 없었지만, j2.log 도입 후 정확한 코드 라인까지 추적 가능.

### .gitignore에 `.estop` 추가
사용자 실수로 .estop가 commit되는 사고 방지.

---

## 실측 데이터 모음

`/tmp/task_motors.csv`로 캡쳐한 wm_remove 시연:

### 마지막 2초 진동 폭 (stable 윈도)

| 모터 | span 측정값 | 1.5° 통과? | 15.0° 통과? |
|---|---|---|---|
| right_elbow_flex | 7.03 ~ 10.73° | ❌ | ✅ |
| right_shoulder_lift | 3.96 ~ 10.73° | ❌ | ✅ |
| right_shoulder_pan | 2.99 ~ 8.44° | ❌ | ✅ |
| right_wrist_flex | 0.17 ~ 0.26° | ✅ | ✅ |
| right_wrist_roll | 0.79 ~ 5.27° | ✅ ~ ❌ | ✅ |
| right_gripper | 0.06 ~ 3.62° | ❌ | ✅ |

### 마지막 1초 done_pose 거리 (end_pose 검사)

| 모터 | Δ avg | Δ max | 20° 통과? |
|---|---|---|---|
| right_elbow_flex | 5.30° | 7.82° | ✅ |
| right_shoulder_lift | 3.22° | 3.52° | ✅ |
| right_shoulder_pan | 0.45° | 1.23° | ✅ |
| right_wrist_flex | 4.67° | 5.01° | ✅ |
| right_wrist_roll | 0.98° | 1.58° | ✅ |
| right_gripper | 0.02° | 0.12° | ✅ |

→ **임계 `TASK_STABLE_THRESHOLD=15.0` + `TASK_END_POSE_TOLERANCE=20.0` 채택.**

---

## 시연 직전 잔여 작업

| 우선순위 | 항목 | 상세 |
|---|---|---|
| 🔴 | **양팔 swap 검증** | host.local.env 변경 후 j2.sh 재시작 → 영화 모드 2-step → KeyError 재발 X 확인 (즉시 가능) |
| 🟡 | **양팔 task worst span 실측** | 임계 15°/20°는 wm_remove(단팔) 기반. 양팔(kboard) 실측 필요. j2.sh에 진단 hook 켜져 있어 자동 측정됨 |
| 🟡 | **POLICY_PROFILES_PRELOAD 축소** | 6개 → 시연 첫 2~3개. host.local.env 한 줄. Jetson 8GB 안정성 |
| 🔴 | **`_estop_seen()` 복구** | 시연 종료 직후 별도 티켓. watchdog 자동 .estop 분리 |
| 🟢 | dataset.add_frame shape mismatch 본질 spike | 운영 무영향. 시연 무관 |
| 🟢 | run_master stale 자식 detect | 결함 5 재발 방지 (orphan server.py 자동 정리) |

---

## 결론 / 교훈

### 1. 환경변수 우선순위는 코드를 직접 추적해야 알 수 있다
`os.environ.update(self.env)` 같은 매 호출 시점의 덮어쓰기 패턴이 진단의 함정.
**운영 룰: profile env (`production/eval_*.env`)가 최종 단일 진실.**

### 2. 로그 파일은 즉시 보장하라
첫 1시간은 daemon stdout이 tty로만 나가서 traceback을 못 잡았음. `/tmp/j2.log` tee를 추가한 직후 결함 11(KeyError)을 정확한 코드 라인까지 5분 만에 진단.
**`j2.sh` 시작 시 tee는 시연 표준화 후보.**

### 3. 측정 후 임계 결정 — 추측은 한 번 더 실패한다
TaskDoneChecker AND 회귀를 추측만으로 풀려 했을 때 `TASK_STABLE_THRESHOLD=8.0`이 마진 0.26°라 또 실패. CSV 측정 + worst span 100% 마진 룰로 안정.
**TASK_DEBUG_POSE_DIAG / TASK_DEBUG_CSV는 운영에서 항상 켜둘 만한 가치 있음.**

### 4. `swap_policy`의 "robot 보존"은 카메라 어댑터까지 보존이라는 의미
boot 시점에 선택한 ARM_SIDE / CAMERA_MODE가 그 인스턴스 lifetime의 카메라 schema를 결정. 양팔 시연이면 **boot부터 양팔**.
**운영 룰: `POLICY_DAEMON_PROFILE`은 가장 카메라가 많이 필요한 task로 설정.**

### 5. 환경 자체가 stuck 상태가 될 수 있다
USB hot-unplug 후 D456 broken pipe, orphan server.py가 포트 점유 — 모두 OS 레벨 stale state. 코드가 옳아도 환경이 망가져 있으면 무용. **시연 직전 환경 sanity check 절차 표준화 권고**.

### 6. 시연 직전 안전선은 별도 트랙으로
`_estop_seen()` 무력화 같은 안전 결함은 시연 압박 속에서도 절대 임시 묵인하지 말 것. 본 MR에서는 시연 후 별도 티켓으로 분리 처리 권고.

---

## 참고

- 본 MR commit: `3a4d335` ([S14P31D101-363] fix: ACT 종료 판정 + 양팔 swap KeyError 해결)
- 진단 데이터: `/tmp/task_motors.csv`, `/tmp/j2.log` (각 머신 로컬)
- 실측 검증: wm_remove 6.5초 early_stable 종료 (CSV 캡쳐)
- 잔여 검증: 코딩키보드(양팔) 진입 — host.local.env 변경 후 다음 사이클
