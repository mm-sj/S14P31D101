# 002 — 두 j2.sh 동시 가동 시 camera_daemon SHM 접속 timeout

작성시간: 2026-05-20T02:21:00+09:00
상태: resolved (operational workaround) + open (code hardening)

## 증상

- 두 ssh 세션에서 j2.sh 각각 띄우면 외부 SHM consumer 모두 접속 실패.
- 구체 증상:
  - `policy_daemon` boot 시 `ConnectionError: [adapter:front→top] camera_daemon 연결 실패: [top] camera_daemon SHM 접속 실패 (10.0s 초과)`.
  - `wrist_to_server` 도 동일: `[arm-left] camera_daemon SHM 접속 실패 (5.0s 초과)`, `[arm-right] ...`.
  - `[Errno 2] No such file or directory: '/camera_top'` / `'/camera_arm-left'` / `'/camera_arm-right'`.
- `ls /dev/shm/camera_*` → 아무 file 없음.
- 단 camera_daemon 자체는 살아서 캡처 30fps 로그를 계속 출력 ("[top] 캡처 30.0 fps" 등).

## 원인

`embedded/vision/shm_transport.py:90-97` (`SharedMemoryWriter.__init__`) 의 잔재 정리 로직:

```python
try:
    existing = shared_memory.SharedMemory(name=name)
    existing.close()
    existing.unlink()                    # ← 다른 process 가 publish 중인 file 도 unlink
    logger.warning("[%s] 기존 SHM 잔재 제거", camera_id)
except FileNotFoundError:
    pass
```

이 로직은 "이전 crash 후 남은 잔재 file" 가정. 그러나 **다른 j2.sh 가 동시 가동 중**이면 그 daemon의 publish 중인 SHM file 도 강제 unlink.

연쇄 흐름:
1. ssh1 의 j2.sh 가 camera_daemon 띄움 → `/dev/shm/camera_top` 등 4개 생성, 첫 daemon 가 mmap 한 상태로 publish 시작.
2. ssh2 의 j2.sh 가 camera_daemon 띄움.
3. 두 번째 daemon 의 `SharedMemoryWriter.__init__` 가 기존 file 잔재로 오인하고 `unlink()` 호출. file 사라짐.
4. 두 번째 daemon 의 `[top] open` 은 D456 점유 경쟁으로 EBUSY (errno 16) → 두 번째 daemon은 capture thread 종료.
5. 첫 번째 daemon 은 이미 mmap 한 메모리에 write 계속 (Linux semantics: unlink 후에도 fd 가 살아있는 한 메모리 접근 가능, dirent 만 사라짐). 자기 자신은 정상 동작.
6. 외부 consumer (policy_daemon, wrist_to_server) 는 `/dev/shm/camera_top` file 자체가 없으므로 `shm_open()` FileNotFoundError → 접속 실패.

핵심 차이: `unlink()` 는 dirent 제거 (file system 노출 끊기), 이미 열린 fd 의 메모리 접근은 유지. 새 consumer 는 dirent 없으면 attach 불가.

## 수정

### 운영 워크어라운드 (즉시)

j2.sh 는 **단일 instance** 만 가동. 다른 ssh 세션에서 띄우기 전에 기존 자식 process 전체 정리:

```bash
pgrep -af "j2.sh|run_master|camera_daemon|policy_daemon|wrist_to_server"
pkill -TERM -f "j2.sh|run_master.py|vision.camera_daemon|policy_daemon.py|wrist_to_server"
sleep 5
pkill -KILL -f "j2.sh|run_master.py|vision.camera_daemon|policy_daemon.py|wrist_to_server"
rm -f /dev/shm/camera_* /tmp/policy_daemon.sock
```

그 후 단일 j2.sh 만 시작.

### 코드 보강 (open — 후속)

`SharedMemoryWriter.__init__` 의 잔재 정리 로직에 **이미 다른 process 가 사용 중인 SHM 은 보존** 가드 필요:

옵션 A: `fuser /dev/shm/<name>` 으로 사용 중 process 있으면 unlink 거부 + RuntimeError. j2.sh 두 번째 가동을 빠르게 fail.

옵션 B: `flock(2)` lock file (`/var/run/<svc>.lock`) — daemon 단일 instance 보장. systemd-style.

옵션 C: shm_open 후 header 의 frame_id seqlock 봐서 최근 활성 (예: timestamp 가 1s 안) 이면 거부.

운영 영향 큰 옵션 A 가 가장 직접적. 단 fuser 결과가 race 가능 (체크 직후 죽으면 fail-fast 오인). 합리적 trade-off.

## 결과

운영 워크어라운드로 즉시 해소. 단일 j2.sh 만 가동 시 SHM 4개 정상 publish:

```
/dev/shm/camera_arm-left
/dev/shm/camera_arm-right
/dev/shm/camera_top
/dev/shm/camera_top_depth
```

policy_daemon boot OK, preload 6/6 success (card_remove loaded 16547ms), `/tmp/policy_daemon.sock` 생성. ShmCameraAdapter 3개 모두 warmup OK.

코드 보강 (옵션 A/B/C) 은 발표 후 별도 작업.

## 관련

- F1 검증 진척: [`docs/jetson_roi_integration/plan.md`](../../../../docs/jetson_roi_integration/plan.md)
- 동시 가동 검출 메모리: `~/.claude/projects/.../memory/feedback_gui_toggle.md` (공용 장비 룰)
- 후속 작업: SharedMemoryWriter 잔재 정리 안전화 (위 옵션 A/B/C 중 택일)
