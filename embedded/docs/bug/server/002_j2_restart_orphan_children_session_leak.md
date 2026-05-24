# 002 — j2.sh 재시작 후 자식 process 좀비 누적 (start_new_session 세션 분리)

작성시간: 2026-05-21T05:20:00+09:00
상태: diagnosed (코드 fix 미적용, 발표 후 적용 권장)
연관: [001](001_jetson_bridge_orphan_be_retry_spam.md) — 같은 root cause (run_master 자식 별도 세션 + 부모 정리 흐름 실패).

## 증상

D-Day 새벽 j2.sh 재시작 cycle 누적 중 `pgrep` 시 자식 process 가 20개 누적:

```
PIDs: 24793 24794 25531 25533 25540 25546 25547 25548 25553 25554 \
      25590 25591 25592 25608 25609 25610 25625 25626 29556 29558
```

= **2 cycle 분 (10×2)** 의 자식이 살아남아 있음. 정상은 한 cycle 8~10개.

추가 증상:
- `pkill -TERM -f "run_master.py"` 가 자식 정리 못함 (SIGTERM 발송됐는데 자식 안 죽음)
- `kill -9 <PID>` 직접 발송만 정리 가능
- 결과: motor port (`/dev/ttyACM0/1`) 점유, 8000/8001/9000 port 충돌, VRAM 누수 위험

## 재현

```bash
bash ./j2.sh                                    # cycle 1: 자식 10개
^C 또는 SIGTERM 발송 (또는 j2.sh PID kill)        # → 자식 일부/전부 살아남음
bash ./j2.sh                                    # cycle 2: 자식 10개 신규 + 좀비 10개
pgrep -af "run_master|policy_daemon|server.py"  # → 20개 (좀비 누적)
```

## 원인

### 핵심: run_master.py:28 `start_new_session=True`

```python
# run_master.py:23-30
return subprocess.Popen(
    cmd,
    shell=True,
    cwd=cwd,
    env=full_env,
    start_new_session=(os.name != 'nt'),       # ← 자식 별도 세션 분리
    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
)
```

자식이 별도 process group → j2.sh 부모 kill 시 자식한테 SIGTERM 자동 propagate **안 됨**.

### Cleanup 흐름 실패 조합

run_master.py 는 `KeyboardInterrupt` 분기에서 자식 정리 코드 보유 (line 139~149):

```python
except KeyboardInterrupt:
    ...
finally:
    for p in processes:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
```

근데 **다음 시나리오에서 이 cleanup 이 안 돔**:

| 종료 방법 | run_master cleanup 동작? | 자식 정리? |
|---|---|---|
| `Ctrl+C` (SIGINT) | ✅ (KeyboardInterrupt) | ✅ |
| `kill <j2.sh_pid>` (SIGTERM) | ❌ run_master 한테 안 옴 (j2.sh 가 propagate 안 함) | ❌ 좀비 |
| `kill -9 <j2.sh_pid>` (SIGKILL) | ❌ trap 불가 | ❌ 좀비 |
| `pkill -TERM -f run_master.py` | △ SIGTERM 받지만 handler 없음 | ❌ 좀비 |
| `kill -9 <pid_list>` 전 자식 | — | ✅ (직접) |

### 왜 pkill -TERM 이 안 먹는가

- run_master.py 가 `signal.signal(SIGTERM, ...)` handler 등록 안 함 → SIGTERM 받으면 기본 동작 = 즉시 종료 (자식 정리 코드 안 돔)
- j2.sh 도 trap 없음 → 부모 죽어도 자식 propagate 안 함

## 영향

D-Day 시연 흐름에서:
- 재시작 cycle 마다 자식 누적 → 메모리/포트/USB 점유
- motor port (`/dev/ttyACM0/1`) busy → 새 cycle 의 policy_daemon 이 robot connect 실패 가능
- VRAM 누수 (각 좀비 policy_daemon 이 800MB+ 유지)
- 시연 직전 cycle 이 늘수록 발생 위험 증가

본 케이스에서는 `kill -9 <pid_list>` 로 직접 정리해서 시연 영향 없었지만, 재시작 횟수가 늘면 절차 비용 큼.

## 워크어라운드 (현재 운영 절차)

j2.sh kill 후 자식 PID 다 모아서 직접 SIGKILL:

```bash
pids=$(pgrep -f "run_master.py --node j2|policy_daemon.py|network/server.py|\
wrist_to_server.py|vision.camera_daemon|uvicorn app.main:app --host 0.0.0.0|j2.sh|vite" \
| tr '\n' ' ')
kill -9 $pids
```

## 해결안 (발표 후 적용 권장)

### 옵션 A — run_master.py 에 SIGTERM handler 추가 (최소 변경)

```python
def main():
    ...
    def shutdown_handler(signum, frame):
        raise KeyboardInterrupt  # finally 분기 재사용
    signal.signal(signal.SIGTERM, shutdown_handler)
    ...
```

- 장점: 변경 1줄+1함수. `pkill -TERM -f run_master.py` 한 줄로 자식 다 정리.
- 단점: SIGKILL 은 여전히 자식 좀비 (trap 불가). 운영 절차 = SIGTERM only.

### 옵션 B — j2.sh 에 trap 추가 (run_master propagate)

```bash
#!/usr/bin/env bash
# j2.sh
cleanup() {
  kill -TERM "$RUN_MASTER_PID" 2>/dev/null
  wait "$RUN_MASTER_PID"
}
trap cleanup SIGTERM SIGINT EXIT

uv run python run_master.py --node j2 ... &
RUN_MASTER_PID=$!
wait $RUN_MASTER_PID
```

- 장점: `kill <j2.sh_pid>` 도 cleanup 발동
- 단점: j2.sh 구조 큰 변경

### 옵션 C — start_new_session=False 로 되돌리기

- 장점: 자식이 j2.sh 의 process group 에 속함 → 부모 SIGTERM 시 자동 propagate
- 단점: **S14P31D101-362 의 의도 역행** (line 13-16 주석 = `bash→uv→python` 계층 제거로 `killpg` 가 python 에 직통하게 한 변경). 옵션 A 또는 B 가 안전.

### 권장: **옵션 A + 운영 절차 강화**

1. run_master.py 에 SIGTERM handler 추가 (옵션 A) — 변경 최소.
2. 운영 절차: j2.sh kill 대신 **`pkill -TERM -f "run_master.py --node j2"`** 사용.
3. SIGKILL (`-9`) 는 비상시에만 + PID list 정리 절차 병기.

## 참고

- `run_master.py:13-16` 의 `exec` 추가는 **bash → uv → python** 계층 제거를 위한 기존 fix (S14P31D101-362). 본 buguri 와 무관 + 그대로 유지.
- 001 (jetson_bridge orphan) 과 본 002 는 같은 root cause family (run_master 자식 정리 흐름 실패). 옵션 A 적용 시 001 도 부분 해결.
