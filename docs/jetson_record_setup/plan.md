# Jetson Orin Nano record + 추론 환경 이전 PoC

- **Jira**: 미할당 (별도 sprint, S14P31D101-XXX 후속)
- **Scope**: record + 추론 환경을 노트북에서 Jetson Orin Nano 8GB 로 이전. 학습은 L40S 유지.
- **Last update**: 2026-05-17 22:30 Asia/Seoul
- **Status**: 사용자 의도 확정 + Codex 7차 자문 완료. 실제 작업은 S14P31D101-368 (현 sprint, ROI 마스킹 PoC) Phase 4 끝난 뒤 시작.

## Goal
노트북에서 진행하던 LeRobot record(녹화)와 ACT 추론을 Jetson Orin Nano 1대로 통합. 학습은 별도 L40S GPU 서버 유지. 본 PoC 성공 기준은 (a) Jetson에서 1 episode record 성공 (h264 SW encoder), (b) L40S에서 그 dataset 학습 가능 확인, (c) 학습 모델로 Jetson 추론 성공 + 메모리 ≤ 4GB.

## Locked decisions (확정)
- **scope = record + 추론만 Jetson, 학습은 L40S 유지** (사용자 결정 2026-05-17)
- **Jetson record codec = H.264 SW encode** (Codex 7차):
  - Orin Nano는 NVENC 없음 (H.264도 SW). LeRobot default `libsvtav1` 보다 H.264 SW가 더 빠르고 안정.
  - LeRobot CLI: `--dataset.vcodec=h264 --dataset.streaming_encoding=false --dataset.encoder_threads=2`
  - 새 record dataset은 새 `DATASET_REPO_ID` 로 시작 (AV1 dataset과 codec 섞지 말 것)
- **host-portable env 패턴 활용** (기존 repo 자산):
  - `~/.config/lerobot/host.local.env` 가 정본 (gitignored, host마다 다름)
  - 워크트리 `embedded/config/lerobot/host.local.env` 는 symlink
  - 기준 문서: [`embedded/docs/21_LeRobot_host_local_env.md`](../../embedded/docs/21_LeRobot_host_local_env.md)
  - 도구: `lerobot-env-link`, `install_udev_rules.sh`
- **device path 패턴**:
  - 카메라: `/dev/v4l/by-path/...` (USB 포트 따라 변하는 `/dev/video0` 안 씀)
  - 로봇: `/dev/so101_*` udev symlink (`install_udev_rules.sh` 한 번 실행)
- **Claude memory 처리 정책**: Jetson용은 노트북 메모리 그대로 옮기지 않음. 3-5개만 새로 작성하거나 onboarding.md 참조하는 패턴.
- **PyTorch**: JetPack 버전에 맞는 NVIDIA Jetson aarch64 wheel (repo `pyproject.toml` Jetson index 이미 설정됨).
- **RealSense**: `pyrealsense2 2.57.7.10387` PyPI aarch64 wheel 사용 가능.

## Working hypotheses (검증 필요)
- Jetson H.264 SW encode 가 30 fps real-time 가능 — Codex 추정. 실측 필요.
- ACT 추론 + cv2 ROI + ShmCameraAdapter 메모리 ≤ 4 GB — Codex 6차 추정 (1-2GB 낙관적, 2-4GB 안전권).
- `pyrealsense2 2.57.7.10387` 이 Orin Nano JetPack 환경에서 정상 동작.

## Open questions
- Jetson JetPack 버전? (Codex 진단은 `apt show nvidia-jetpack` 한 줄 실행으로 확인)
- 팀원이 셋업한 Jetson의 LeRobot 설치 상태 (uv venv 있는지, PyTorch CUDA 동작하는지)?
- record 시 wrist 카메라 2대 (left/right) 인식 + udev rules 설치 여부?
- 학습 모델 hub push → Jetson download 권한?

## Phases

1. **[TODO]** Phase 0 — Sanity check (30분, Codex 권장 첫 단계):
   - `uname -m / python3 --version / apt show nvidia-jetpack`
   - `/dev/v4l/by-path/`, `/dev/video*`, `/dev/so101_*` 확인
   - `uv run python -c 'import lerobot, torch, cv2, av, pyrealsense2'` 통과
   - `torch.cuda.is_available()` True 확인
   - **목표 = "장치를 볼 수 있다", "record 성공" 아님**

2. **[TODO]** Phase 1 — host.local.env 셋업 (1-2h):
   - `mkdir -p ~/.config/lerobot && cp embedded/config/lerobot/host.local.env.example ~/.config/lerobot/host.local.env`
   - `lerobot-env-link` 실행 → 워크트리 symlink
   - `00_check_hw.sh` 실행 → 결과 보고 `host.local.env` 수정
   - host-specific 값 (HOST_WRIST_LEFT_DEVICE / HOST_WRIST_RIGHT_DEVICE / HOST_FRONT_SERIAL / DATASET_ROOT 등) 채움
   - 노트북 파일은 **그대로 복사 X**, 참고용만

3. **[TODO]** Phase 2 — udev rules + 권한 (30분):
   - `sudo usermod -aG dialout,video $USER && newgrp dialout` (재로그인)
   - `./scripts/lerobot/setup/install_udev_rules.sh` 실행 → `/dev/so101_*` 생성 확인
   - V4L2 device 인식 안정성 검증

4. **[TODO]** Phase 3 — 카메라 / RealSense / 로봇 단위 검증 (2-3h):
   - 카메라 1대만 open (`cv2.VideoCapture('/dev/v4l/by-path/...')`)
   - RealSense 1대만 open (`rs-enumerate-devices`, `pyrealsense2`)
   - 팔 없이 import + ffmpeg 만 — `import lerobot.robots`, `ffmpeg -encoders | grep h264`

5. **[TODO]** Phase 4 — record smoke (1h):
   - `record.env` 에 `RECORD_VCODEC=h264` 옵션 노출 (작은 패치)
   - `DISPLAY_DATA=false` (headless)
   - 5초 짧은 episode 1개 record → mp4 + parquet 정상 생성 확인
   - `validate_dataset_fast.py` 통과

6. **[TODO]** Phase 5 — H.264 dataset L40S 학습 호환성 (1h):
   - Jetson record dataset → hub push (새 DATASET_REPO_ID)
   - L40S 에서 5-10 step smoke 학습 (디코딩 정상 / loss 계산 정상)
   - **본격 학습은 본 sprint 결과 보고 시작 가능 (별도 sprint 가능)**

7. **[TODO]** Phase 6 — ACT 추론 wrapper + 메모리 측정 (2-3h):
   - 학습된 ACT 모델 hub download
   - `policy_daemon.py` (363의 변경분 통합 + 우리 `lib.roi_preprocess`) 실행
   - `tegrastats --interval 1000 --logfile` 로 10-30분 soak test
   - 메모리 ≤ 4 GB / latency ≤ 33ms (30Hz) 검증

8. **[TODO]** Phase 7 — 통합 데모 end-to-end:
   - Jetson record → L40S 학습 → Jetson 추론 → 결과 정리
   - MR (대상 em)

## Next action
사용자가 학습 (L40S) 진행 중. **본 sprint S14P31D101-368 Phase 4 (Jetson smoke + 메모리 측정) 가 사실상 본 PoC Phase 0/Phase 6 의 시작**. 학습 끝나면 Jetson에 Phase 0 sanity check 부터 진행.

## References
- [history.md](./history.md) — 시간순 결정 기록
- [Jetson_record_onboarding.md](../../embedded/docs/Jetson_record_onboarding.md) — 매뉴얼 (단계별 명령)
- [21_LeRobot_host_local_env.md](../../embedded/docs/21_LeRobot_host_local_env.md) — repo 표준 host-local env 가이드
- `host.local.env.example` — 환경 변수 template
- `install_udev_rules.sh` — 로봇 USB symlink
- `lerobot-env-link` — 워크트리 env symlink 도구
- 본 sprint plan: [docs/yolo_lerobot/plan.md](../yolo_lerobot/plan.md) Phase 4
- Codex 7차 자문: session `019e3629-c039-7151-99d0-ae9b6cd6c2e9` (job `bkzscgq1n`)
- NVIDIA: [PyTorch for Jetson](https://docs.nvidia.com/deeplearning/frameworks/install-pytorch-jetson-platform/index.html), [Orin Nano SW encode](https://docs.nvidia.com/jetson/archives/r38.4/DeveloperGuide/SD/Multimedia/SoftwareEncodeInOrinNano.html)
- LeRobot: [video encoding](https://huggingface.co/docs/lerobot/streaming_video_encoding)
