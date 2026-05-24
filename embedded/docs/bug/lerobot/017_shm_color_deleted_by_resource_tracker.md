# 017 — camera_daemon color SHM이 reader 프로세스 종료 시 resource_tracker에 의해 unlink됨

작성시간: 2026-05-24T16:30:00+09:00
상태: resolved

## 증상

camera_daemon이 정상 실행 중임에도 `/dev/shm/camera_top`, `/dev/shm/camera_arm-left`,
`/dev/shm/camera_arm-right` 가 `/proc/<pid>/fd` 에서 `(deleted)` 로 표시됨.

```
/proc/96143/fd/8  → /dev/shm/camera_top (deleted)
/proc/96143/fd/13 → /dev/shm/camera_arm-left (deleted)
/proc/96143/fd/15 → /dev/shm/camera_arm-right (deleted)
/proc/96143/fd/10 → /dev/shm/camera_top_depth  ← 생존
```

color SHM이 삭제되면 policy_daemon이 카메라에 연결할 수 없어 runtime 초기화 실패:
```
[adapter:front→top] camera_daemon SHM 접속 실패 (10.0s 초과)
```

## 재현 조건

1. camera_daemon 실행 → color SHM 생성
2. policy_daemon(또는 다른 소비자)이 color SHM에 `SharedMemoryReader`로 접속
3. policy_daemon 재시작(또는 초기화 실패로 종료)
4. camera_daemon color SHM이 `(deleted)` 상태로 전환

**depth SHM이 살아남는 이유**: `camera_top_depth` 는 camera_daemon 내부의
`_broadcast_depth_loop`만 attach → 해당 루프는 camera_daemon이 살아있는 한 종료 안 됨.
color SHM은 policy_daemon / top_to_server 등 외부 프로세스도 attach → 해당 프로세스 종료 시 삭제.

## 근본 원인

**Python `multiprocessing.shared_memory.SharedMemory.__init__`은 `create=False`(읽기 전용 attach)일 때도
`resource_tracker.register(name, "shared_memory")`를 호출한다.**

```python
# CPython Lib/multiprocessing/shared_memory.py
resource_tracker.register(self._name, "shared_memory")  # create=True/False 공통
```

프로세스 종료 시 `resource_tracker` 가 cleanup 루틴을 실행하면서 등록된 모든 SHM에
`shm_unlink()` 를 호출한다. Linux에서 unlink는 이름만 제거하므로:

- camera_daemon의 FD는 여전히 유효 → 데이터 존재
- 새 소비자는 이름으로 접근 불가 → `FileNotFoundError`
- camera_daemon의 `/proc/pid/fd` 에 `(deleted)` 표시

**초기 촉발**: wrist USB 뽑힘 또는 잘못된 ENV로 첫 camera_daemon 실행 실패 →
Python 종료 시 "2 leaked shared_memory objects to clean up at shutdown" 경고와 함께
resource_tracker가 color SHM 2개(또는 3개)를 unlink. 이후 camera_daemon이 재시작해도
외부 프로세스(policy_daemon 실패 초기화 등)가 attach → exit → 다시 unlink 반복.

## 영향 범위

- policy_daemon 초기화: `ShmCameraAdapter.connect()` → `CameraClient.start()` → `SharedMemoryReader.__init__` — color SHM 없으면 10s timeout 후 실패
- top_to_server: `SharedMemoryReader("top")` 직접 사용 — 동일하게 영향
- wrist_to_server: `SharedMemoryReader("arm-left")`, `SharedMemoryReader("arm-right")`
- record/eval: `ShmCameraAdapter`를 통한 ACT 학습·추론 모두

## 임시 회피

camera_daemon을 재시작하면 `SharedMemoryWriter.__init__`이 기존 SHM을 unlink 후 재생성:

```bash
pkill -f camera_daemon
uv run python embedded/vision/camera_daemon.py
```

단, 이후 policy_daemon 등이 다시 종료되면 동일 현상 재발.

## 영구 해결안

**`SharedMemoryReader.__init__`에서 resource_tracker 등록 해제**.

reader는 SHM의 소유자가 아니므로 unlink 책임이 없음. attach 직후 resource_tracker에서
제거하면 reader 프로세스 종료 시 SHM이 unlink되지 않는다.

```python
# vision/shm_transport.py — SharedMemoryReader.__init__ 끝에 추가
from multiprocessing import resource_tracker as _rt
try:
    _rt.unregister(self._shm._name, "shared_memory")
except Exception:
    pass
```

Python 3.10: `self._shm._name` = `/camera_top` (슬래시 포함, POSIX 이름).

## 시도 로그

### 시도 A — resource_tracker.unregister() 를 SharedMemoryReader.__init__ 에 추가 (✅ 성공)
- **날짜**: 2026-05-24
- **변경 내용**: `vision/shm_transport.py` `SharedMemoryReader.__init__` 끝에 `resource_tracker.unregister` 호출 추가 (5줄)
- **결과**: reader 프로세스 종료 후 `/dev/shm/camera_top` 등 color SHM 이름이 유지됨
- **교훈**: Python SharedMemory reader는 반드시 resource_tracker 등록을 해제해야 함.
  writer만 unlink 책임을 가지도록 설계 강제 필요.

## 관련 파일/링크

- `embedded/vision/shm_transport.py` — SharedMemoryReader.__init__ (수정 대상)
- `embedded/vision/camera_daemon.py` — SharedMemoryWriter 생성 (lines 162-180)
- `embedded/vision/lerobot_camera_adapter.py` — ShmCameraAdapter → CameraClient → SharedMemoryReader
- `embedded/vision/camera_client.py` — CameraClient.start() → SharedMemoryReader
- CPython 이슈: https://bugs.python.org/issue39959 (shared_memory resource_tracker double-unlink)
