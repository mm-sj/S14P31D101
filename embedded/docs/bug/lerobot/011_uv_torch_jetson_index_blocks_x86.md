# 011 — Jetson 전용 torch 인덱스가 x86 record/teleop 흐름을 차단 (RealSense 오진 + dataset 손상 cascade)

작성시간: 2026-05-12T10:30:00+09:00
상태: ✅ 해결 (root cause 제거 + 진단 분기 분리), 후속 가드는 별도 티켓

## 증상

x86_64 워크트리 (`1_em`/`2_em`) 에서 record 스크립트 실행 시 RUN 입력 직후 두 줄 에러 출력 후 진행 정지:

```text
[session] record.env defaults updated: .../config/lerobot/record.env
error: Distribution `torch==2.10.0 @ registry+https://pypi.jetson-ai-lab.io/jp6/cu126/+simple/`
  can't be installed because it doesn't have a source distribution or wheel for the current platform
hint: You're on Linux (`manylinux_2_35_x86_64`), but `torch` (v2.10.0) only has wheels for
  the following platform: `linux_aarch64`; consider adding "sys_platform == 'linux' and
  platform_machine == 'x86_64'" to `tool.uv.required-environments`
[error] RealSense serial을 확인하지 못했습니다. RECORD_FRONT_SERIAL 값을 직접 지정하세요.
[session] notes appended: .../outputs/record_sessions/<dataset>.md
```

표면적으로는 "RealSense serial 확인 실패" 로 보이지만 실제 root cause 는 uv error.

이어진 cascade 증상:
- record 가 일단 통과해도 카메라 fps 가 한 박자 늦음 — 두 카메라 모두 (front RealSense, wrist OpenCV V4L2).
- record 중 강제 종료(예: `modprobe` freeze 로 인한 시스템 reboot) 후 dataset 부분 손상:
  - `meta/episodes/` 디렉토리 자체 부재
  - `data/chunk-000/file-000.parquet` 손상 (`Parquet magic bytes not found in footer`)
  - `videos/*.mp4` 는 정상 인코딩 상태
  - 다음 record 시 `--resume=true` 가 hub fetch 시도 → `404 RepositoryNotFoundError` (해당 dataset 이 HF Hub 에 없음)

## 재현 조건

1. 호스트: x86_64 (Ubuntu 22.04 HWE 또는 24.04, manylinux_2_35_x86_64).
2. `pyproject.toml` 의 `[[tool.uv.index]] pytorch-cu126` 이 `https://pypi.jetson-ai-lab.io/jp6/cu126/+simple/` 로 박혀있고 `[tool.uv.sources]` 가 platform marker 없이 그 인덱스로 매핑된 상태 (직전 커밋 `808ae29` 이후 ~ 본 fix 이전 모든 commit).
3. `scripts/lerobot/20_record_pen.sh` / `23_record_task_session.sh` / `26_record_left_no_wrist_right.sh` 중 하나 실행 → RUN 입력.
4. 내부의 `lib/common_env.sh::resolve_realsense_serial` 가 `uv run python - <<PY ... pyrealsense2 ...` 호출 → uv 가 lock 정합성 검증 → torch wheel platform 미일치로 reject.
5. 카메라 fps 저하의 추가 조건: NVIDIA 커널 모듈이 현재 커널에 빌드/로드되지 않은 상태 (dkms 미설치 또는 커널 업데이트 후 모듈 미빌드).
6. dataset 손상의 추가 조건: record 진행 중 SIGKILL / OOM / 전원 강제 종료 / freeze 후 reboot 등으로 `lerobot_dataset.finalize()` 가 호출되지 않음.

## 근본 원인

1. **torch source platform marker 부재** (1차 root cause):
   - 커밋 `7d96ac6 [S14P31D101-328]` 에서 `[[tool.uv.index]] pytorch-cu126` 으로 `download.pytorch.org/whl/cu126` (SBSA + x86_64 manylinux wheel 둘 다 제공) 영구 등록.
   - 커밋 `808ae29` 에서 Orin SM_87 호환 위해 인덱스 URL 만 `jetson-ai-lab.io/jp6/cu126` (aarch64 wheel only) 로 교체. `[tool.uv.sources]` 매핑은 platform marker 없이 그대로.
   - 결과: x86_64 환경에서는 torch wheel 자체가 lock 에 없음 → `uv sync` / `uv run` 거부.
2. **`resolve_realsense_serial` 에러 분기 부재** (오진 증폭):
   - `uv run python` 자체 실패와 `len(serials) != 1` 의 두 케이스가 같은 exit code 2 + 동일 메시지 ("RealSense serial 을 확인하지 못했습니다") 로 출력.
   - 표면 에러가 RealSense 만 가리켜서 사용자가 USB/udev 부터 의심 → 오진.
3. **NVIDIA 커널 모듈 미로드 → torch CUDA 폴백** (카메라 fps 저하의 cascade):
   - `nvidia-driver-580` apt 패키지만 설치, `nvidia-dkms-580` 미설치 → 커널 업데이트 시 자동 재빌드 X.
   - `/lib/modules/$(uname -r)/updates/dkms/nvidia*.ko` 미존재 → `lsmod | grep nvidia` 비어있음.
   - `torch.cuda.is_available() == False`, lerobot record 내부 텐서 연산이 CPU 폴백 + numpy 1.x 다운그레이드 조합으로 frame 처리량 저하.
4. **dataset finalize 미실행** (dataset 손상의 root cause):
   - LeRobot v0.4.4 / codebase_version v3.0 schema: `data/chunk-XXX/file-YYY.parquet` (frame data) + `meta/episodes/chunk-XXX/file-YYY.parquet` (episode index) 가 짝.
   - write 순서: data parquet writer open → video encode/move → `meta.save_episode()` → `finalize()` 시점에서 parquet footer 와 `meta/episodes/*.parquet` flush.
   - finalize 전에 강제 종료되면 videos 만 완결, parquet footer 누락 + `meta/episodes/` 자체 미생성.
   - `--resume=true` 가 `meta/episodes/` 부재 → hub fetch fallback → 404.

## 영향 범위

- **호스트 / 워크트리**: 노트북 (`gunho-960XFH`, x86_64) 의 모든 워크트리 (`1_em`/`2_em`/`3_em` — 모두 같은 노트북 로컬, 병렬 agent 작업용 분리). Jetson aarch64 머신은 별도 호스트라 본 버그 영향 없음 (jetson-ai-lab.io 미러가 거기서는 정상 wheel 제공).
- **스크립트**:
  - `scripts/lerobot/20_record_pen.sh` (resolve_record_realsense_serial)
  - `scripts/lerobot/23_record_task_session.sh` (record 진입점)
  - `scripts/lerobot/26_record_left_no_wrist_right.sh`
  - `scripts/lerobot/32_run_policy.sh` (자체 카피 resolve_realsense_serial, fast path 로 `$PYTHON_BIN` 직접 호출이라 uv 흐름과 분리됨 — uv error 영향 X, 다만 오진 메시지 동일 패턴)
  - `scripts/lerobot/lib/common_env.sh::resolve_realsense_serial` / `build_robot_cameras_direct`
- **flow**: record/teleop 진입 시 RealSense serial 자동 검출 단계.
- **dataset**: 한 번이라도 비정상 종료된 dataset 경로는 `meta/episodes` 부재로 후속 resume 차단.

## 임시 회피

- `CUDA_VISIBLE_DEVICES=""` 로 torch CUDA init 자체 막아 폴백 비용 회피:
  ```bash
  CUDA_VISIBLE_DEVICES="" ./scripts/lerobot/26_record_left_no_wrist_right.sh
  ```
- 손상 dataset 격리 (Codex 권장 — rm 보다 mv):
  ```bash
  mv ~/.cache/huggingface/lerobot/<repo_id> \
     ~/.cache/huggingface/lerobot/<repo_id>.corrupt-$(date +%Y%m%d-%H%M%S)
  ```
- `HOST_FRONT_SERIAL=<serial>` 을 `host.local.env` 에 명시 (auto 검출 우회).

## 영구 해결안

S14P31D101-332 브랜치 `S14P31D101-332-chore-env_setup-001-em` 에서 다음 변경 적용:

1. **`pyproject.toml`** — torch source 를 platform marker 로 분기:
   - `[[tool.uv.index]] pytorch-cu126-jetson` (jetson-ai-lab.io aarch64)
   - `[[tool.uv.index]] pytorch-cu126` (download.pytorch.org/whl/cu126 x86_64)
   - `[tool.uv.sources] torch/torchvision/torchaudio` list 에 `sys_platform == 'linux' and platform_machine == '<arch>'` marker 분기
   - `[tool.uv] required-environments` 양 플랫폼 (Python 버전 포함: Jetson 은 cp310 only)
   - uv 최소 버전 주석 (`0.11.6+`)
2. **`scripts/lerobot/lib/common_env.sh::resolve_realsense_serial`** — 에러 분기 분리:
   - rc=11: pyrealsense2 import 실패 → uv 환경/lock 손상 안내
   - rc=12: RealSense 0대 → USB/udev/librealsense 안내
   - rc=13: RealSense 여러 대 → serial 직접 지정 안내
   - 그 외 rc: uv run 자체 실패 → `uv sync` / `uv lock --check` 안내
3. **`scripts/lerobot/20_record_pen.sh`** — 자체 카피 `resolve_record_realsense_serial` 제거하고 common_env.sh 의 함수 사용 (single source).
4. **`scripts/lerobot/32_run_policy.sh`** — fast path (`$PYTHON_BIN` 직접) 유지하면서 동일 분기 패턴만 자체 정의에 적용.
5. **`config/lerobot/record.env`** — `RECORD_FRONT_SERIAL="${HOST_FRONT_SERIAL:-auto}"` 패턴으로 host.local.env override 허용.
6. **`config/lerobot/host.local.env.example`** — `HOST_FRONT_SERIAL` 변수 + 가이드 추가.
7. **`config/lerobot/record.env.example`** — minimum 동기화 (RECORD_FRONT_SERIAL host fallback 표기).

별도 후속 (이번 티켓 스코프 외, 별도 작업 권장):
- `override-dependencies` (`numpy<2`, `protobuf<4`) platform marker 정밀 분리.
- `[tool.uv] environments` 명시로 lock 해상 범위 좁히기.
- 23/26 스크립트의 `--resume=true` 자동 부여 로직을 **integrity check 통과 시만** 허용하도록 보강 (parquet footer 검사, `meta/episodes/` 존재, `info.total_*` 와 행 수 일치).
- record 종료 직후 footer 자동 검증 hook.
- batch mode 강제 종료 피해 큼 → pilot 단계는 loop mode default 검토 (Codex 권장).
- `resolve_realsense_serial` 3 카피 (common_env.sh / 20 / 32) DRY 통합.

## 시도 로그

### 시도 A — Codex 1차 리뷰로 계획 수립 (🔶 부분 — 진단 정확도 향상)
- **날짜**: 2026-05-12
- **변경 내용**: 사용자 가설(plain platform marker 분기) 기반 1차 계획서 작성 후 Codex 리뷰 요청.
- **결과**: Codex 가 다음 핵심 맹점 지적 — (a) `required-environments` 는 "제한" 아니라 "보장 요구", (b) `override-dependencies` 의 marker 무시 문제는 좁게 본 진단, (c) lock 검증을 `import torch` 만으론 부족, (d) Python 버전 marker 미명시 위험.
- **교훈**: marker 분기는 옳지만 Python 버전(`python_full_version < '3.11'` for aarch64)까지 묶어야 lock 안정. lock 검증은 `--python-platform <arch>-unknown-linux-gnu` dry-run + import smoke (torchvision.ops, ultralytics, lerobot) 까지 필요.

### 시도 B — Codex 2차 리뷰 반영 + pyproject + common_env.sh 분기 + uv lock 재생성 (✅ 성공)
- **날짜**: 2026-05-12
- **변경 내용**:
  - pyproject `[tool.uv.sources]` list + marker, `required-environments` (Python 버전 포함).
  - `lib/common_env.sh::resolve_realsense_serial` rc 11/12/13/* 분기.
  - `20_record_pen.sh` 함수 통합, `32_run_policy.sh` fast path 분기.
  - `record.env` / `host.local.env.example` HOST_FRONT_SERIAL fallback.
  - `uv lock` 재생성.
- **결과**:
  - `uv lock --check` 통과.
  - 새 lock 에서 **Jetson torch wheel URL/hash 그대로 보존** (`torch-2.10.0-cp310-cp310-linux_aarch64.whl`, hash `37d7e156cfb4a646...`).
  - x86_64 stanza `torch 2.10.0+cu126` (`download.pytorch.org/whl/cu126`) 추가.
  - 2_em `uv sync` 통과, import smoke (`torch 2.10.0+cu126` / `torchvision.ops` / `ultralytics 8.4.34` / `lerobot 0.4.4` / `pyrealsense2`) 모두 OK.
  - `resolve_realsense_serial auto` 실 호출 → serial `248622302354` 정상 반환.
- **교훈**: marker 분기 + Python 버전 명시 조합이면 lock 재생성 시 기존 aarch64 wheel hash 가 깨지지 않음. dry-run `--python-platform <arch>` 의 conservative manylinux 가정으로 인한 false-positive (open3d / tflite-runtime) 는 실제 호스트 manylinux 가 더 새 glibc 이면 무해.

### 시도 C — record 재시도 → 카메라 fps 저하 발견 + Codex 3차 리뷰 → dataset corrupt 격리 + nvidia 모듈 복구 (✅ 성공)
- **날짜**: 2026-05-12
- **관찰**: uv error 는 사라지고 record 진입 성공. 다만 두 카메라 모두 "한 박자 늦게 움직이는" fps 저하.
- **진단**: `nvidia-smi` 통신 실패, `/dev/nvidia*` 디바이스 노드 부재, `lsmod | grep nvidia` 비어있음. `torch.cuda.is_available() == False`. dkms 미설치 상태.
- **조치 1 — nvidia 모듈 복구**:
  ```bash
  sudo apt install --no-install-recommends nvidia-dkms-580
  # modprobe 시도 중 freeze → 강제 리부트
  # reboot 후 systemd 가 dkms 모듈 자동 로드 → nvidia-smi 정상, RTX 4050 인식 (driver 580.142)
  ```
- **조치 2 — dataset corrupt 격리** (Codex 3차 권장):
  - `meta/episodes/` 부재 + `data/file-000.parquet` footer 손상. videos 는 정상 (1 episode/627 frames @ 30fps ≈ 21초).
  - 원인 추정: modprobe freeze 로 강제 리부트 → lerobot `finalize()` 미실행.
  - 폐기 대신 격리:
    ```bash
    mv ~/.cache/huggingface/lerobot/ssafy-d101/card_left_lotation_o1 \
       ~/.cache/huggingface/lerobot/ssafy-d101/card_left_lotation_o1.corrupt-20260512-XXXXXX
    ```
- **결과**: 같은 repo_id 로 record 재시도 → 카메라 fps 정상 회복 (사용자 확인) + dataset 정상 생성 흐름 진입.
- **교훈**:
  - record 시 카메라 fps 저하의 1차 의심은 **CUDA 가용성 + driver kernel module 로드 상태**. torch import 단계만 OK 여도 cuda.is_available()=False 면 record 흐름 비용 증가.
  - dataset 강제 종료 후 복구는 **rm 보다 mv 격리** 가 안전 (root cause 분석/legal 보존 필요 시 유리).
  - LeRobot v0.4.4 의 `meta/episodes/` 는 `save_episode()` 직후가 아닌 `finalize()` 시점에 처음 생성됨 (`metadata_buffer_size=10` default). 1 episode 만 찍힌 dataset 의 `meta/episodes/` 부재 = `finalize` 미실행 강한 신호.
  - write 순서: data parquet writer → video encode → `meta.save_episode` → `finalize()` footer/meta flush.
  - SIGKILL/OOM/freeze reboot 같은 비정상 종료에는 wrapper 의 `try/finally` 도 무력. `nvidia-dkms` 같은 시스템 셋업 안정성이 root 보호선.

## 관련 파일/링크

- 본 fix 브랜치: `S14P31D101-332-chore-env_setup-001-em`
- 관련 커밋 (히스토리):
  - `7d96ac6 [S14P31D101-328] feat(deps): uv cu126 sources 영구 등록 + torch 직접 deps 명시`
  - `808ae29 fix(embedded): torch wheel 인덱스를 dustynv 미러로 교체 (Orin SM_87 호환)`
- 본 fix 영향 파일:
  - `embedded/pyproject.toml`
  - `embedded/uv.lock`
  - `embedded/scripts/lerobot/lib/common_env.sh`
  - `embedded/scripts/lerobot/20_record_pen.sh`
  - `embedded/scripts/lerobot/32_run_policy.sh`
  - `embedded/config/lerobot/record.env`
  - `embedded/config/lerobot/record.env.example`
  - `embedded/config/lerobot/host.local.env.example`
- Codex session ID (참고):
  - 1차 plan review: `019e197e-f0b2-7ea1-b4eb-255b4fa37be2`
  - 2차 plan review (Python 버전 포함 강화): `019e1990-0eda-7933-8c82-8bae6da89a9e`
  - 3차 dataset recovery review: `019e19c2-c346-7342-ba42-0fe6c7828d4a`
