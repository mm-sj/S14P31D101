# History — jetson_record_setup

## 2026-05-17 22:30 Asia/Seoul — 계획 수립 + Codex 7차 자문

- 사용자 우려: "Jetson 이전 무섭다. host.local.env 같은 host-specific config 어떻게 처리할지 모르겠음."
- Scope 확정: **record + 추론만 Jetson, 학습은 L40S 유지** (옵션 1 선택). Jetson 한 대로 모든 것은 메모리 한계 (8GB) 로 부적합.
- 기존 repo 자산 발견 (사용자 메모리에 적힌 것 + repo 문서):
  - `embedded/docs/21_LeRobot_host_local_env.md` — 표준 host-local env 가이드
  - `embedded/config/lerobot/host.local.env.example` — template
  - `embedded/scripts/lerobot/setup/install_udev_rules.sh` — 로봇 USB symlink
  - `99-so101.rules` — udev rules
  - `lerobot-env-link` 도구 (워크트리 env symlink)
- Codex 7차 자문 (session `019e3629-c039-7151-99d0-ae9b6cd6c2e9`, job `task-...bkzscgq1n`):
  - **Orin Nano NVENC 없음 confirmed** — H.264 도 SW encoder. LeRobot default `libsvtav1` 보다 H.264 SW 권장.
  - LeRobot 옵션: `--dataset.vcodec=h264 --dataset.streaming_encoding=false --dataset.encoder_threads=2`
  - 학습 호환성: H.264 dataset도 LeRobot 학습 OK. 단 codec 섞지 말고 새 `DATASET_REPO_ID`.
  - `pyrealsense2 2.57.7.10387` aarch64 wheel PyPI 에 있음 (좋은 소식).
  - PyTorch Jetson용 wheel JetPack 버전 매치 필수. repo `pyproject.toml` Jetson index 이미 설정됨.
  - 카메라 device: `/dev/video0` 안 씀, `/dev/v4l/by-path/...` 사용 (USB 포트 변경에 안정).
  - 로봇 device: `/dev/so101_*` udev symlink 사용.
  - 첫 30분 sanity check 권장 (record 성공 아닌 "장치 보기" 목표).
  - 9 단계 micro-step 제시 (sanity → host.local.env → wrist 식별 → /dev/so101_* → 카메라 1대 → RealSense → import/ffmpeg → smoke record → L40S decode/train smoke).
  - Claude memory: 노트북 거 안 옮김. Jetson에는 3-5개만 또는 ONBOARDING.md 참조 패턴.
- 사용자 결정: 본 PoC 작업 문서화 후, 본 sprint S14P31D101-368 Phase 4 끝나면 시작.
- plan.md / history.md 본 문서 생성. `embedded/docs/Jetson_record_onboarding.md` 매뉴얼 별도 작성.
