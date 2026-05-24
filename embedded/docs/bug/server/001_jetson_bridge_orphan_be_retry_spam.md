# 001 — j2.sh ^C 후 BE uvicorn orphan + jetson_bridge 무한 retry spam

작성시간: 2026-05-20T03:17:00+09:00
상태: diagnosed (코드 fix 안 확정, 발표 후 적용 권장)

## 증상

사용자가 `j2.sh` 종료하려고 ^C 눌렀는데 일부 process 가 살아남아 SSH 터미널에 retry 메시지가 영구히 spam:

```
gunho@jetson2 ~/S14P31D101-212-test-jetson_demo-001-qa $ [bridge] 연결 실패: [Errno 111] Connect call failed ('192.168.100.230', 9000), 5초 후 재시도
^C
gunho@jetson2 ~/S14P31D101-212-test-jetson_demo-001-qa $ [bridge] 연결 실패: [Errno 111] Connect call failed ('192.168.100.230', 9000), 5초 후 재시도
```

`pkill` / `kill -KILL` 로 강제 종료해야 멈춤. ^C 한두 번으로 안 끊어짐.

## 원인 (Codex 리뷰 + 코드 trace)

### 핵심 흐름

1. **`[bridge]` 메시지 출처** = `be/app/core/jetson_bridge.py:run_bridge()` — BE (FastAPI uvicorn, port 8000) 의 lifespan startup 에서 launch 되는 background task. Jetson 2호기 ws://192.168.100.230:9000/ws 로 영구 retry.
2. **BE uvicorn (PID 10907) PPID = 1** → orphan reparented. 처음엔 run_master 의 자식이었는데 run_master 죽으면서 init 에 reparent → BE 안 죽음. 단독으로 살아남아 `[bridge]` retry spam.
3. **`network/server.py` (Jetson 2호기 WS server, port 9000)** 는 run_master 의 자식. j2.sh ^C 시 같이 죽음. BE 의 jetson_bridge 가 그 죽은 server 에 무한 재접속 시도.

### 세부 분석 (Codex `agentId: a7c1d3459561216df`)

#### (a) jetson_bridge 영구 retry — 의도 vs bug

`run_bridge()` docstring "연결이 끊기면 5초 후 자동 재접속" + `while True:` 로 영구 루프 (`be/app/core/jetson_bridge.py:100-108`). **영구 retry 자체는 intentional design** (2호기 WS server 일시 재시작 견디기). 단 **graceful shutdown bug**:

- `asyncio.CancelledError` 명시 처리 없음 (`be/app/core/jetson_bridge.py:202-229`).
- heartbeat task cancel 은 `ConnectionClosed`/일반 `Exception` 경로에서만 (`be/app/core/jetson_bridge.py:120-122`). 정상 task cancellation 경로용 `finally`/`CancelledError` 정리 없음.

#### (b) run_master Popen process group 분리 누락

`run_master.py:23-29` `subprocess.Popen()` 에 `start_new_session=True` 또는 `preexec_fn=os.setsid` 누락. POSIX 에서 `creationflags=0` (Windows 전용). `cmd = f"exec {cmd}"` 로 shell layer 만 제거.

종료 시 `os.killpg(os.getpgid(p.pid), signal.SIGTERM)` (`run_master.py:148`) — 자식이 별도 process group 이 아니라 run_master 의 group 그대로일 가능성 → `killpg` 가 run_master 자신에게도 SIGTERM. 일부 자식이 SIGTERM graceful shutdown 처리 못 하고 orphan.

#### (c) BE uvicorn 의 lifespan shutdown 누락

- `be/app/main.py:16` — `app = FastAPI()` lifespan 인자 없음. startup 에 `create_db()` 만 등록 (`be/app/main.py:36-38`).
- `be/app/api/ws.py:169-178` — `setup(app)` 이 startup event 안에서 `asyncio.create_task(jetson_bridge.run_bridge())` 호출. **task handle 저장 안 함** (fire-and-forget). bridge, mock simulation, heartbeat, watchdog 모두 동일 패턴.
- `ws.py` 에 shutdown event 없음. bridge task cancel/await 코드 없음.

uvicorn 이 SIGTERM 받아 FastAPI shutdown 들어가도 앱 코드 차원에서 `jetson_bridge` task 명시 cancel/await 안 함. Missing piece:

```python
app.state.jetson_bridge_task = asyncio.create_task(...)
@app.on_event("shutdown")
async def _stop_bridge():
    app.state.jetson_bridge_task.cancel()
    await asyncio.gather(app.state.jetson_bridge_task, return_exceptions=True)
```

#### (d) SSH 터미널에 retry spam 영구 보이는 이유

- `j2.sh:41-44` — `run_master.py` 실행 결과 전체를 `tee -a "$LOG"` 로 redirect.
- `run_master.py:23-29` `Popen()` child 에 stdout/stderr 미지정 → child 들이 run_master 의 stdout/stderr 상속 → 결국 tee.
- **HYPOTHESIS**: ^C 시 `tee` 가 같이 안 죽음 (shell/job-control). BE 가 orphan 되어도 pipe write end 잡고있어 tee 가 EOF 못 받고 계속 SSH tty 로 출력. 경로: `BE stderr → pipe → tee → SSH tty`.

### 운영 정리 commands (즉시 실행)

```bash
pgrep -af 'uvicorn app\.main:app'
pkill -TERM -f 'uvicorn app\.main:app'; sleep 2; pkill -KILL -f 'uvicorn app\.main:app'
```

특정 PID 직접:

```bash
kill -TERM <BE_PIDS>
sleep 2
kill -KILL <BE_PIDS>
```

## 수정 (코드 fix 안, 발표 후 적용)

3-piece minimal diff:

### Fix 1: `run_master.py:23-29` — start_new_session

```diff
     return subprocess.Popen(
         cmd,
         shell=True,
         cwd=cwd,
         env=full_env,
+        start_new_session=(os.name != 'nt'),
         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
     )
```

자식이 별도 session/process group leader 가 되어 `killpg(getpgid(p.pid), SIGTERM)` 이 정확히 그 자식 group 만 죽임. run_master 자신 영향 X.

부작용:
- Ctrl-C 가 child 에게 직접 terminal SIGINT 로 가지 않을 수 있음. 현재도 run_master 가 KeyboardInterrupt → killpg 로 전달하니까 흐름 그대로.
- child 가 먼저 죽으면 `os.getpgid(p.pid)` 가 실패 — `run_master.py:148-149` 가 이미 except 로 삼킴.

### Fix 2: `be/app/api/ws.py:169` — task handle 저장 + shutdown cancel

```diff
-        asyncio.create_task(jetson_bridge.run_bridge())
+        app.state.jetson_bridge_task = asyncio.create_task(jetson_bridge.run_bridge())

+    @app.on_event("shutdown")
+    async def _stop_bridge():
+        app.state.jetson_bridge_task.cancel()
+        await asyncio.gather(app.state.jetson_bridge_task, return_exceptions=True)
```

mock simulation / heartbeat / watchdog task 도 같은 패턴 (app.state 에 handle 저장 + shutdown 에서 cancel/gather) 으로 통일 권장.

### Fix 3: `be/app/core/jetson_bridge.py:202-229` — CancelledError catch

```diff
         try:
             logger.info(f"[bridge] 2호기 연결 시도: {url}")
             async with websockets.connect(url) as ws:
                 ...
+        except asyncio.CancelledError:
+            if hb_task is not None:
+                hb_task.cancel()
+            _ws_connection = None
+            raise
         except Exception as e:
             logger.warning(f"[bridge] 연결 실패: ..., 5초 후 재시도")
             await asyncio.sleep(5.0)
```

CancelledError 가 sleep(5.0) 안에서 propagate 되도록.

## 결과

발표 D-2 (2026-05-21 09:00 — 하루 미뤄짐) 시점 기준:
- **운영 워크어라운드 적용 완료** — `pkill -f 'uvicorn app.main:app'` 으로 즉시 정리. 사용자 + 팀원 흐름 분리 정리.
- **코드 fix 3건** 미적용 (발표 후 별도 commit 권장). 시연 흐름은 운영 가이드로 충분.

## 관련

- Codex agentId: `a7c1d3459561216df` (SendMessage 로 후속 review 가능)
- BE process spawn 흐름: `run_master.py:109` (`Backend` named process, cwd=be, uvicorn app.main:app)
- 9000 ws 사용처: `network/client.py:16`, `network/ws_publisher.py:41`, `policy_daemon.py:1505,1514`
- 함께 발견된 운영 trap: `embedded/docs/bug/camera/002_dual_j2_camera_daemon_shm_unlink.md` — 동일 패턴 (다중 j2.sh 가동 시 충돌)
