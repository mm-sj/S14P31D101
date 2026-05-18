# Jetson Orin Nano — record + 추론 환경 셋업 매뉴얼

이 문서는 **Jetson Orin Nano 8GB** 에 LeRobot record (녹화) + ACT 추론 환경을 새로 셋업하는 단계별 가이드입니다. 학습은 별도 L40S GPU 서버를 사용하므로 본 매뉴얼 범위 밖.

> **목표**: 첫 날 "record 성공" 이 아닌 **"장치를 볼 수 있다"** 부터. 한 단계씩.

## 0. 사전 조건

- Jetson Orin Nano 8GB + JetPack 설치 완료
- 우리 repo (`S14P31D101`) git clone 완료
- 카메라 / 로봇 USB 연결 완료

## Phase 0 — Sanity check (30분, 첫 날 목표)

```bash
cd <repo>/embedded

# 1) 환경 확인
uname -m                                                  # → aarch64 이어야
python3 --version                                         # → 3.10+ 권장
apt show nvidia-jetpack 2>/dev/null | head -20            # JetPack 버전

# 2) 장치 인식 확인
ls -l /dev/v4l/by-path/ 2>/dev/null                       # 카메라 by-path
ls -l /dev/video* 2>/dev/null                             # 카메라 video N
ls -l /dev/so101_* 2>/dev/null                            # 로봇 udev symlink (아직 없으면 Phase 2 참조)
ls -l /dev/serial/by-id/ 2>/dev/null                      # USB serial 카드

# 3) Python import 확인
uv run python -c "import lerobot; print('lerobot ok')"
uv run python -c "import torch; print(torch.__version__, torch.version.cuda, torch.cuda.is_available())"
uv run python -c "import cv2, av; print('cv2/av ok')"
uv run python -c "import pyrealsense2 as rs; print([d.get_info(rs.camera_info.serial_number) for d in rs.context().devices])"

# 4) ffmpeg 인코더 확인
ffmpeg -hide_banner -encoders 2>/dev/null | egrep 'libx264|libaom|libsvtav1|h264'
```

**여기까지 통과** → Jetson 환경 기본 OK. Phase 1 진입 가능.
**막힌 곳 있음** → 그 한 줄 에러 메시지로 정확히 알 수 있음. 가장 흔한 함정은 Phase 8 참조.

## Phase 1 — host.local.env 셋업 (1-2시간)

기준 문서: [21_LeRobot_host_local_env.md](21_LeRobot_host_local_env.md)

```bash
cd <repo>/embedded

# 1) 정본 위치 + 워크트리 symlink
mkdir -p ~/.config/lerobot
cp config/lerobot/host.local.env.example ~/.config/lerobot/host.local.env

# 2) symlink 셋업 (워크트리에서)
./scripts/lerobot/setup/lerobot-env-link 2>/dev/null || \
    ln -sf ~/.config/lerobot/host.local.env config/lerobot/host.local.env

# 3) 하드웨어 진단 (host.local.env 채우는 데 도움)
./scripts/lerobot/00_check_hw.sh
```

**`host.local.env` 에서 host-specific 값만 수정**:
```bash
vim ~/.config/lerobot/host.local.env
```
주요 항목 (실제 키 이름은 example 파일 참조):
- `HOST_WRIST_LEFT_DEVICE=/dev/v4l/by-path/...` ← 03번 카메라 확인
- `HOST_WRIST_RIGHT_DEVICE=/dev/v4l/by-path/...`
- `HOST_FRONT_SERIAL=...` (RealSense 시리얼)
- `DATASET_ROOT=...` (선택)

> ⚠️ **`/dev/video0` 안 쓰는 게 안전**: USB 포트만 바꿔도 번호가 바뀝니다. `/dev/v4l/by-path/...` 사용 권장.

## Phase 2 — udev rules + USB 권한 (30분)

```bash
# 1) USB / video 그룹 가입 (한 번만)
sudo usermod -aG dialout,video $USER
newgrp dialout    # 또는 재로그인

# 2) 로봇 udev rules 설치 → /dev/so101_* symlink 생성
./scripts/lerobot/setup/install_udev_rules.sh

# 3) 확인
ls -l /dev/so101_*
```

## Phase 3 — 카메라 / RealSense / 로봇 단위 검증 (2-3시간)

각 장치를 **개별로** 동작 확인. 합쳐서 시도하지 말고 하나씩.

```bash
# 1) wrist camera 1대만 open (예: left)
uv run python -c "
import cv2
cap = cv2.VideoCapture('/dev/v4l/by-path/...left...')
ret, frame = cap.read()
print('left wrist:', ret, frame.shape if ret else None)
cap.release()
"

# 2) RealSense 1대만 open
uv run python -c "
import pyrealsense2 as rs
pipe = rs.pipeline()
cfg = rs.config()
cfg.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
pipe.start(cfg)
frame = pipe.wait_for_frames().get_color_frame()
print('realsense:', frame.get_width(), frame.get_height())
pipe.stop()
"

# 3) 팔 없이 LeRobot import (학습/추론 모듈만 확인)
uv run python -c "
from lerobot.policies.act import ACTPolicy
print('ACT import ok')
"
```

## Phase 4 — record smoke (1시간)

```bash
# 1) record.env 에 H.264 SW encoder 옵션 노출 필요
# (현재 record.env 에 없으면 작은 패치 필요 — Codex 권장)
grep RECORD_VCODEC ~/.config/lerobot/record.env || echo "RECORD_VCODEC=h264" >> ~/.config/lerobot/record.env

# 2) DISPLAY_DATA=false (Jetson headless)
grep DISPLAY_DATA ~/.config/lerobot/host.local.env || \
    echo "DISPLAY_DATA=false" >> ~/.config/lerobot/host.local.env

# 3) 5초 짧은 episode record (실제 명령은 record 스크립트 따름)
./scripts/lerobot/23_record_task_session.sh
# (실행 중 prompt 에 dataset repo id, task 이름, episode 수 = 1 입력)

# 4) 결과 확인
ls ~/.cache/huggingface/lerobot/<your_repo_id>/videos/observation.images.front/chunk-000/
uv run ./scripts/lerobot/diagnostics/validate_dataset_fast.py \
    --repo-id ssafy-d101/<your_repo_id> --expected-camera-keys "front wrist_left"
```

> **Orin Nano 인코딩 옵션**: `--dataset.vcodec=h264 --dataset.streaming_encoding=false --dataset.encoder_threads=2` (LeRobot CLI). NVENC 없어서 SW encode. `libsvtav1` 보다 H.264 가 더 빠르고 안정.

## Phase 5 — H.264 dataset L40S 학습 호환성 (1시간)

```bash
# 1) Jetson 에서 hub push (새 DATASET_REPO_ID, AV1 dataset과 codec 섞지 말 것)
DATASET_REPO_ID=ssafy-d101/<your_repo_id> \
    ./scripts/lerobot/27_push_dataset_to_hub.sh

# 2) L40S 에서 5-10 step smoke 학습
ssh l40s_server
cd <repo>/embedded
./scripts/lerobot/62_train_existing.sh ssafy-d101/<your_repo_id> 16 1 0
# (epoch 1 짧게 → loss 정상 떨어지는지)
```

## Phase 6 — ACT 추론 wrapper + 메모리 측정 (2-3시간)

본 PoC 의 핵심 검증 단계. 별도 본 sprint S14P31D101-368 Phase 4 에서 진행 중.

```bash
# 1) 학습된 ACT 모델 hub download (자동)
# 2) policy_daemon 실행
./scripts/lerobot/32_run_policy.sh

# 3) 메모리 측정 (별도 터미널)
sudo tegrastats --interval 1000 --logfile /tmp/tegrastats_policy.log
watch -n1 'free -h; ps -eo pid,rss,vsz,cmd --sort=-rss | head -20'

# 4) Python 내부 로깅 (policy 코드 안에)
import psutil, torch
print(f'RSS: {psutil.Process().memory_info().rss/1024/1024:.0f} MB')
print(f'CUDA allocated: {torch.cuda.memory_allocated()/1024/1024:.0f} MB')
print(f'CUDA reserved:  {torch.cuda.memory_reserved()/1024/1024:.0f} MB')
```

**목표**: 메모리 ≤ 4 GB / ACT inference latency ≤ 33ms (30Hz). **soak test 10-30분** (OOM은 시작 직후가 아니라 몇 분 후 드러나기 때문).

## Phase 7 — 통합 데모 end-to-end

- Jetson record → hub push → L40S 학습 → 모델 hub push → Jetson 추론
- 결과 영상 / metric 정리 → MR (대상 em)

## Phase 8 — 흔한 함정

### A. `import torch` 후 `torch.cuda.is_available() == False`
- JetPack 버전과 PyTorch wheel 불일치
- 해결: NVIDIA Jetson PyTorch index 사용 (`pyproject.toml` 의 Jetson index 활용)
- 참고: https://docs.nvidia.com/deeplearning/frameworks/install-pytorch-jetson-platform/index.html

### B. `cv2.VideoCapture` 가 frame 못 받음
- USB3 포트 vs USB2 포트 (RealSense는 USB3 필수)
- `/dev/video0` 가 다른 장치 (가끔 IR streamer)
- 해결: `/dev/v4l/by-path/` 로 명시

### C. `rs-enumerate-devices` 가 device 못 찾음
- librealsense 런타임 누락 (apt install librealsense2-dev)
- udev rules 누락
- USB3 권한 (dialout/video 그룹)

### D. record 시 mp4 인코딩 매우 느림
- LeRobot default `libsvtav1` 사용 중 → H.264 SW로 변경
- `--dataset.vcodec=h264 --dataset.streaming_encoding=false`
- 참고: https://huggingface.co/docs/lerobot/streaming_video_encoding

### E. 메모리 OOM (몇 분 후)
- LeRobot video encoding queue 누적
- 해결: `streaming_encoding=false` + `encoder_threads=2` 제한
- `torch.cuda.empty_cache()` 주기적 호출 검토

### F. host.local.env 값이 무엇인지 헷갈림
- 표준 문서: [21_LeRobot_host_local_env.md](21_LeRobot_host_local_env.md)
- `host.local.env.example` 의 주석 따라가기
- `00_check_hw.sh` 결과 보고 채우기

## Claude memory 처리 정책

Jetson 새 환경에서 Claude Code 사용 시:
- **노트북 ~/.claude 메모리 그대로 옮기지 않음**. host-specific 값이 섞여있어 혼란.
- **Jetson 전용 5개 메모리**만 새로 작성:
  1. "학습=L40S, record/eval=Jetson Orin Nano 8GB"
  2. "host-local env: `~/.config/lerobot/`, 21_LeRobot_host_local_env.md 참조"
  3. "Jetson record codec: h264 SW encoder (NVENC 없음)"
  4. "device path: `/dev/v4l/by-path/`, `/dev/so101_*`"
  5. "본 문서 (`embedded/docs/Jetson_record_onboarding.md`) 먼저 읽기"

## References

- 본 PoC plan: `docs/jetson_record_setup/plan.md`
- 본 PoC history: `docs/jetson_record_setup/history.md`
- 상위 sprint: `docs/yolo_lerobot/plan.md` (ROI 마스킹 PoC)
- repo 표준 env 가이드: `embedded/docs/21_LeRobot_host_local_env.md`
- Codex 7차 자문: session `019e3629-c039-7151-99d0-ae9b6cd6c2e9`
- NVIDIA PyTorch Jetson: https://docs.nvidia.com/deeplearning/frameworks/install-pytorch-jetson-platform/index.html
- NVIDIA Orin Nano SW encode: https://docs.nvidia.com/jetson/archives/r38.4/DeveloperGuide/SD/Multimedia/SoftwareEncodeInOrinNano.html
- LeRobot streaming encoding: https://huggingface.co/docs/lerobot/streaming_video_encoding
- pyrealsense2 PyPI: https://pypi.org/project/pyrealsense2/2.57.7.10387/
