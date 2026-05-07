# 008 — record_with_safety.py 자식 프로세스가 stdout/stderr 0줄로 즉사 (32/23 공통, Rerun 미출현)

작성시간: 2026-05-07T17:00:00+09:00
상태: resolved

## 증상

- `32_run_policy.sh` (b64 정책 inference) 와 `23_record_task_session.sh` (record, 내부적으로 `20_record_pen.sh` 호출) 모두 동일.
- `RUN_LOG_FILE` 안에 `Running: uv run python scripts/lerobot/runtime/record_with_safety.py ...` 줄 직후 곧장 `[warn] policy 실행 종료 코드 != 0, 루프 중단` 만 찍히고 자식 프로세스의 stdout/stderr는 **한 줄도 기록되지 않음**.
- **Rerun 뷰어 창은 띄워지지만 검은 화면**(데이터 stream 비어있음). 즉 자식이 `lerobot_record.py:437 init_rerun(...)` 까지는 도달했고, 그 직전 `:435 logging.info(pformat(asdict(cfg)))` 출력은 RUN_LOG_FILE 에 보이지 않음. 자식은 record loop의 첫 frame 직전에 silent하게 종료.
- 비교: 같은 워크플로우의 b16 case90 정책(`buds_left_o1_act_b16_case90_cs100_as25_lr5e5_step15000`)은 2026-05-06 21:21 실행 시 `[rt] s=...`, `[timing] predict_action.full ...`, `WARNING ... Record loop is running slower (13.4 Hz)` 같은 child stdout 가 정상 누적됨.

대표 실패 로그 (마지막 시도):
- `outputs/policy_eval_logs/20260507_165323_eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5_20260507_165318.log`

## 재현 조건

- 브랜치: `S14P31D101-329-feat-network_lerobot-003-em`
- lerobot 0.4.4 / Python 3.10.12 / Ubuntu 6.8.0-110 / RTX 4050 Laptop (6 GiB) — `nvidia-smi` 기준 5751 MiB free, OOM 아님
- env: `config/lerobot/eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5.env`
  - 정책 `ssafy-d101/buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5` (ACT, chunk_size=80, n_action_steps=40, input_features에 wrist_right 포함)
  - direct camera backend, AUX_CAMERA_ARM_ENABLE=true
- 하드웨어: `/dev/so101_left → ttyACM0`, RealSense `8086:0b5c` 인식, wrist by-path 갱신 후(`2.3.1` left, `1.4.1` right) preflight 통과 (로그 38–39행).
- 명령:
  ```bash
  PYTHONUNBUFFERED=1 \
    EVAL_ENV=config/lerobot/eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5.env \
    ./scripts/lerobot/32_run_policy.sh
  ```

23_record 측은 같은 시점 사용자가 시도, 동일하게 자식 출력 0줄로 종료 (사용자 보고, 별도 로그 첨부 예정).

## 근본 원인

**현재까지 확인된 것**: 미확정. 자식 도달 지점은 최소 `init_rerun()` 호출 시점(`lerobot_record.py:437`) 이후 ~ record loop 첫 frame 이전. 그 사이에 raise/abort 한 것으로 보이나 stderr 가 RUN_LOG_FILE 까지 도달하지 않아 지점 미확정.

**모순점**: `lerobot.utils.utils.init_logging()` (utils.py:130) 은 `logger.handlers.clear()` 후 `StreamHandler()` 를 `INFO` 레벨로 추가 (utils.py:170). StreamHandler 기본 stream = `sys.stderr`. 즉 record main `:435 logging.info(pformat(asdict(cfg)))` 호출 결과가 stderr 로 가야 하고, `32_run_policy.sh:844 "${CMD[@]}" >"$LOG_PIPE" 2>&1 &` 가 stderr 를 RUN_LOG_FILE 에 합류시킴. 그런데 0줄 — 이 합류 어디에선가 손실되거나, 자식이 logging.info 호출 전에 raise.

**다음 확인할 것**:
- 콘솔에서 `record_with_safety.py` 를 LOG_PIPE 우회해 직접 실행, stderr를 터미널에 직빵으로 받아 traceback 확보. (008 의 임시 회피 명령)
- `dmesg --since '10 min ago'` 로 SIGKILL/SIGSEGV/USB error 흔적.
- `--display_data=false` 로 init_rerun 단계 skip → fail 위치를 init_rerun 전후로 이등분.
- 위 traceback 확보 후 normalization stats / shape mismatch / 카메라 open 실패 / dataset schema / Rerun init 실패 등 어느 단계인지 확정.
- b16 정책은 직전에 정상이었으므로 b64 체크포인트(stats, hyperparams) 자체 문제 가능성 우선.

**기각된 가설**:
- ❌ 카메라 by-path stale — robot.env 갱신 후 preflight 통과.
- ❌ Python stderr block-buffering — PYTHONUNBUFFERED=1 + FIFO EOF 보강 후에도 0줄 (시도 A).
- ❌ GPU OOM — 사용량 23 MiB / 5751 MiB free.
- ❌ `eval_` prefix 누락 — env 정정 후에도 동일 증상.
- ❌ Rerun viewer 미출현 — viewer 창은 정상 띄워짐(검은 화면). init_rerun 자체는 통과.

## 영향 범위

- `scripts/lerobot/runtime/record_with_safety.py` 를 자식으로 띄우는 모든 entrypoint:
  - `scripts/lerobot/32_run_policy.sh`
  - `scripts/lerobot/33_run_policy_no_wrist_right.sh` (32 wrapper)
  - `scripts/lerobot/23_record_task_session.sh`
  - `scripts/lerobot/20_record_pen.sh` (호출 경로 동일하면 함께 영향)
- Rerun 뷰어 미출현 — 자식이 첫 init 전에 죽으니 `--display_data` 처리도 도달 못 함. 별도 Rerun 단독 점검은 추후.

## 임시 회피

콘솔에서 자식을 직접 실행해 stderr를 터미널 직빵으로 받기 (32_run_policy.sh의 named-pipe 우회):

```bash
cd /home/gunho/project/em/embedded
PYTHONUNBUFFERED=1 uv run python scripts/lerobot/runtime/record_with_safety.py \
  --robot.type=so101_follower \
  --robot.port=/dev/so101_left \
  --robot.id=left \
  --policy.path=ssafy-d101/buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5 \
  --dataset.repo_id=ssafy-d101/eval_buds_left_b64_smoke_$(date +%H%M%S) \
  --dataset.single_task=desk_clear_buds_left \
  --dataset.fps=30 --dataset.episode_time_s=300 --dataset.reset_time_s=8 \
  --dataset.push_to_hub=false --dataset.num_episodes=1 --play_sounds=false \
  '--robot.cameras={ front: {type: intelrealsense, serial_number_or_name: "248622302354", width: 640, height: 480, fps: 30, warmup_s: 3, use_depth: false}, wrist_left: {type: opencv, index_or_path: "/dev/v4l/by-path/pci-0000:00:14.0-usb-0:2.3.1:1.0-video-index0", width: 640, height: 480, fps: 30, warmup_s: 1, fourcc: "MJPG", backend: 200}, wrist_right: {type: opencv, index_or_path: "/dev/v4l/by-path/pci-0000:00:14.0-usb-0:1.4.1:1.0-video-index0", width: 640, height: 480, fps: 30, warmup_s: 1, fourcc: "MJPG", backend: 200}}' \
  --robot.max_relative_target=10 --resume=false 2>&1 | tee /tmp/b64_smoke.log
```

⚠️ ESTOP file watch 없음. 사람이 옆에 있을 것.

## 영구 해결안

✅ 적용 완료 (2026-05-07, 시도 H 참조).

1. **`scripts/lerobot/32_run_policy.sh` Fix 1 패턴 적용** — LOG_PIPE/`mkfifo`+`read -t 0.2` 패턴을 제거하고 `setsid -- "${CMD[@]}" <&0 &` 로 자식 spawn. 자식 stdout/stderr 는 부모 fd 1/2 inherit (line 795 의 `exec > >(tee -a "$RUN_LOG_FILE") 2>&1` 가 RUN_LOG_FILE 에 자동 합류). ESTOP file watch 는 별도 `while kill -0 "$CMD_PID"; do … sleep 0.2; done` polling 으로 분리.
2. **process-group kill 보강** — `setsid` 로 자식이 새 process group. `kill -- -"$CMD_PID"` 로 손자(예: lerobot image_writer multiprocess) 까지 그룹 단위 종료. ESTOP/abort_now 양쪽 적용.
3. **`wait_status == 127` 가드** — 이미 reaped 된 PID 에 대한 wait 에러 방어.
4. **`cleanup_logs()` 함수**는 LOG_PIPE 제거로 dead code. 후속 정리 commit 에서 함수 자체 삭제 예정 (TODO 주석 유지).
5. **episode_timer 트리거 단순화** — 이전엔 자식 stdout 의 `Recording episode` 라인 매칭으로 기동했으나 부모가 자식 stdout 을 직접 read 하지 않는 새 패턴에서는 자식 spawn 직후 단순 기동. 정확한 episode 시작 매칭이 필요해지면 후속에 `tail -F "$RUN_LOG_FILE"` 사이드카 패턴 검토.

## 시도 로그

### 시도 A — `PYTHONUNBUFFERED=1` export + 32_run_policy.sh FIFO EOF partial-line 출력 보강 (❌ 실패)
- **날짜**: 2026-05-07
- **변경 내용**:
  - `scripts/lerobot/32_run_policy.sh:729` `export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"` 추가.
  - `scripts/lerobot/32_run_policy.sh:854,891–895` FIFO read 루프에서 EOF 시 partial-line 출력 추가.
- **결과**: 실패 — 16:53 재실행한 `…_165318.log` 도 자식 stdout/stderr 0줄. `[warn] policy 실행 종료 코드 != 0` 그대로.
- **교훈**: 자식 traceback 미보존 원인이 단순 line-buffering 이 아님. raise 지점이 첫 print 이전(또는 abort/SIGSEGV)이라 buffer 자체가 비어 있는 가능성 우세. PYTHONUNBUFFERED 자체는 향후 진단 시 유지.

### 시도 B — `dmesg` 으로 native abort 흔적 점검 (🔶 단서 — 부정 결과)
- **날짜**: 2026-05-07
- **변경 내용**: `sudo dmesg --since '10 min ago' | grep -iE 'segfault|trap|abort|killed|oom|python|rerun'`
- **결과**: 0줄 — segfault/SIGKILL/OOM 흔적 없음.
- **교훈**: native abort 가설(가) 약화. Python 레벨 예외이거나 silent sys.exit 가능성 상승. 다만 Rerun gRPC hang 후 SIGTERM은 dmesg에 흔적 없을 수도 있어 완전 배제 불가.

### 시도 H — LOG_PIPE 제거 + setsid + ESTOP polling 분리 (✅ 성공 — 영구 해결)
- **날짜**: 2026-05-07
- **변경 내용**: `scripts/lerobot/32_run_policy.sh`
  - line 845 `mkfifo + "${CMD[@]}" <&0 >"$LOG_PIPE" 2>&1 &` + read 루프(845-898) → `setsid -- "${CMD[@]}" <&0 &` + 별도 ESTOP polling 으로 교체.
  - 자식 stdout/stderr 는 line 795 `exec > >(tee -a "$RUN_LOG_FILE") 2>&1` 통해 RUN_LOG_FILE 자동 합류.
  - ESTOP/abort_now: `kill -- -"$CMD_PID"` (process group kill) 로 보강. 손자 생존 방지.
  - `wait_status == 127` 가드 (이미 reaped 시 0 으로 normalize).
  - `cleanup_logs()` 호출 제거 (LOG_PIPE 미사용). 함수 자체는 dead code 로 임시 유지 (후속 정리 commit).
  - episode_timer 트리거 단순화 — 자식 spawn 직후 기동 (이전 "Recording episode" 라인 매칭 제거).
- **결과**: ✅ 성공 — `EVAL_ENV=config/lerobot/eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5.env ./scripts/lerobot/32_run_policy.sh` 실행 시 record_with_safety.py 자식 stdout/stderr 정상 출력, lerobot record loop 진입, b64 정책 inference 동작 확인.
- **교훈**:
  - `mkfifo + "${CMD[@]}" >"$pipe" 2>&1 &` + bash `read -t 0.2 line` 루프 패턴은 silent fail 의 정확한 기여 메커니즘이 별건 분석 필요할 정도로 fragile. 이 프로젝트에서는 부모가 이미 `exec > >(tee ...) 2>&1` 으로 stdout/stderr 를 RUN_LOG_FILE 에 합류시키고 있으므로 자식의 별도 FIFO redirect 는 불필요.
  - ESTOP 같은 sidecar polling 은 자식과 동일한 IO 채널에 묶지 말고 별도 background 또는 단순 `while kill -0` polling 으로 분리하는 게 fragile case 적음.
  - process-group kill (`setsid` + `kill -- -PGID`) 는 lerobot 처럼 image_writer multiprocess 등 손자 프로세스 띄우는 자식에 필수. 단순 `kill PID` 는 손자 생존 위험.

### 시도 G — bash `&` background → child stdin = `/dev/null` 확정 + `<&0` 패치 (✅ 부분 해결 — 단독으론 불충분)
- **날짜**: 2026-05-07
- **변경 내용**:
  1. minimal repro `/tmp/check_stdin_pipe.{sh,py}`: `mkfifo` + `uv run python ... >$pipe 2>&1 &` 패턴으로 child fd0 검사.
  2. `scripts/lerobot/32_run_policy.sh:845` `"${CMD[@]}" >"$LOG_PIPE" 2>&1 &` → `"${CMD[@]}" <&0 >"$LOG_PIPE" 2>&1 &` (stdin 명시 inherit).
- **결과**:
  - 진단: `fd0=/dev/null`, `isatty(stdin/stdout/stderr)=False`, `child rc=17` — bash `&` background spawn 시 stdin 이 `/dev/null` 로 단절되는 것 확정.
  - lerobot/record_with_safety.py 어딘가의 stdin read (또는 fd 검사) 가 EOF 로 silent non-zero exit. PYTHONUNBUFFERED / FIFO 보강 무관.
- **교훈**:
  - bash `&` background spawn 시 자식 stdin 이 `/dev/null` 로 자동 매핑되는 것은 사실 (minimal repro 로 확정). 다만 lerobot record 가 정상 흐름에서 stdin read 안 하므로 silent fail 의 단독 원인은 아님 — `<&0` 패치만 적용 후 32 재실행 시 동일 silent fail 재현 (시도 H 이전).
  - 진짜 silent fail 원인은 LOG_PIPE/`mkfifo`+`read -t 0.2` 패턴 자체의 fragile 동작 (정확한 메커니즘은 시도 H 의 영구 해결안 적용으로 우회됨, 별건 deep dive 필요시 진행).
  - `<&0` 자체는 향후 background 자식이 stdin 읽기 시도 가능성 대비 안전망으로 남김.

### 시도 F — left.json → motor EEPROM 강제 push (✅ 성공 — mismatch 해소)
- **날짜**: 2026-05-07
- **변경 내용**: `/tmp/push_calibration.{sh,py}` 로 `r.bus.write_calibration(r.calibration)` 단독 실행. (HF_LEROBOT_CALIBRATION export, robot.id=left, motor torque 안 건드림.)
- **결과**:
  - `before write - motor is_calibrated: False` (mismatch 확인)
  - `after  write - motor is_calibrated: True` (motor EEPROM 갱신 성공)
- **교훈**:
  - 진짜 원인 = motor EEPROM ≠ left.json. 다음 record/eval 실행에서는 `if not self.is_calibrated` 분기를 안 타고 곧장 record loop 진입할 것.
  - 32_run_policy.sh 가 silent fail 했던 진짜 원인 — calibration mismatch 가 트리거한 input prompt 에서 LOG_PIPE 패턴이 stdin/stdout 처리에 실패했을 가능성. 지금 mismatch 해소했으니 다음 32 실행에서 stdout 가 RUN_LOG_FILE 에 정상 누적되는지 같이 검증 가능.

### 시도 E — SOFollower instantiate (모터 무관) 로 calibration 로드 검증 (✅ — file 정상, mismatch 진짜)
- **날짜**: 2026-05-07
- **변경 내용**: `HF_LEROBOT_CALIBRATION=$PWD/calibration/lerobot/shared` 로 `SO101Follower` 만 인스턴스. (`bus.connect()` 안 함)
- **결과**:
  - `class: SOFollower, name: so_follower`
  - `calibration_dir: .../calibration/lerobot/shared/robots/so_follower`
  - `calibration_fpath: .../so_follower/left.json` `is_file()=True`
  - `calibration` dict 6개 entry (`shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper`) 정상 로드, truthy=True.
- **교훈**:
  - 디렉터리 이름 `so_follower` ↔ `so101_follower` 가설 ❌ 기각. SOFollower.name="so_follower" 라 우리 파일 위치와 매치.
  - 또한 `_follower.py:97` 메시지는 `init_logging` custom_format 의 `pathname[-15:]` 슬라이스. `so_follower.py:9X` 의 끝 15자가 그렇게 보인 것.
  - `if self.calibration:` 분기는 truthy 라 들어가야 정상 — `Press ENTER to use provided calibration file ...` prompt 가 떴어야 함. 사용자 콘솔 출력에 그 prompt 가 안 보인 채 곧장 line 123 `Running calibration of ...` 진입한 것은 사용자가 첫 input 에 'c' 또는 동등한 입력으로 새 calibration mode 트리거했거나, prompt flush timing 으로 인지 못한 채 'c' 키 눌린 시나리오로 추정.
  - 진짜 mismatch는 motor EEPROM ≠ file. 직전(5/6) 정상 작동에서 5/7 사이에 어긋남 — USB 리피터 추가 시 power cycle, 이전 ^C partial write 등 가능성.

### 시도 D — LOG_PIPE 우회 + Rerun off 콘솔 직접 실행 (🔶 큰 단서)
- **날짜**: 2026-05-07
- **변경 내용**: `/tmp/run_b64_smoke.sh` (PYTHONUNBUFFERED=1, `--display_data=false`, BASE_CMD 직접). 단 `HF_LEROBOT_CALIBRATION` 누락.
- **결과**: stderr/stdout 정상 출력. `t_record.py:435` cfg dump 떴고, 그 직후 `_follower.py:97 Mismatch between calibration values in the motor and the calibration file or no calibration file found` → `follower.py:123 Running calibration of left SOFollower` → `Move ... press ENTER` 단계 진입. 사용자 ^C 로 중단.
- **교훈**:
  - **자식은 silent abort가 아니라 정상적으로 logging 함**. 32_run_policy.sh 의 LOG_PIPE 패턴이 자식 stdout/stderr 를 lose 하고 있다는 가설 강화 (영구 해결안 #1).
  - 32 가 즉시 `[warn] policy 실행 종료 코드 != 0` 로 끊기는 진짜 원인은 자식이 calibration mode 진입 후 LOG_PIPE 손실로 stdout 0줄이고, calibration 입력을 받지 못한 채 종료한 것으로 추정. 추가 검증 필요.
  - HF_LEROBOT_CALIBRATION 누락으로 default location(`~/.cache/huggingface/lerobot/calibration/robots/so_follower/`) 봤고 `left.json` 없어서 mismatch trigger됨. wrapper 보강 필요.
  - 32 통해 실행 시 calibration dir은 `embedded/calibration/lerobot/shared` 로 set. `robots/so_follower/left.json` 4/27자 존재. 그런데도 mismatch 면 motor EEPROM 자체가 file 과 어긋난 상태로 추정 (USB 리피터 추가 시 power cycle 등 영향 가능성).

### 시도 C — ACT b64 정책 단독 smoke test (✅ 통과 — 정책 호환성 기각)
- **날짜**: 2026-05-07
- **변경 내용**:
  ```python
  from lerobot.policies.act.modeling_act import ACTPolicy
  p = ACTPolicy.from_pretrained('ssafy-d101/buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5')
  ```
- **결과**: 성공 — `ACTPolicy` CUDA 로드, `chunk_size=80`, `n_action_steps=40`, `image_features` 3개(front + wrist_left + wrist_right) 정상.
- **교훈**: 가설 (다) "b64 체크포인트 호환성" ❌ 기각. config.json 키 구조도 b16(known good) 와 동일, 값 차이는 chunk_size/n_action_steps/repo_id 3개뿐(모두 합법 범위). `from_pretrained` 단독은 무관한 단계. fail 지점은 record main 의 cfg/robot/dataset/Rerun init 어딘가.

## 관련 파일/링크

- `scripts/lerobot/32_run_policy.sh` (특히 `BASE_CMD` 빌드와 `LOG_PIPE` 패턴 line 729, 824–912)
- `scripts/lerobot/runtime/record_with_safety.py` (`__main__` 530)
- `scripts/lerobot/23_record_task_session.sh`
- `config/lerobot/eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5.env`
- `config/lerobot/robot.env` (EVAL_WRIST_*_DEVICE 갱신본)
- 실패 로그: `outputs/policy_eval_logs/20260507_165323_eval_buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5_20260507_165318.log`, `20260507_164053_*.log`, `20260507_163843_*.log`
- 비교(성공): `outputs/policy_eval_logs/20260506_212056_eval_buds_left_o1_act_b16_case90_cs100_as25_lr5e5_step15000_20260506_212054.log`
- 정책: https://hf.co/ssafy-d101/buds_left_o1_act_b64_ep10_cs80_as_40_lr5e5 (private)
