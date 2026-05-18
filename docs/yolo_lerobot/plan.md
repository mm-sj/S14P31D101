# YOLO front-camera 마스킹 → ACT 학습/추론 PoC

- **Jira**: [S14P31D101-368](https://ssafy.atlassian.net/browse/S14P31D101-368)
- **Branch**: `S14P31D101-368-feat-yolo_mask-001-em`
- **Worktree**: `/home/gunho/project/master_yolo` (origin/master 81ce70c 기반)
- **Status**: Phase 4 추론 wrapper 작성 완료 (apply_roi_patch.py + 33_run_policy_roi.sh). **추론 환경 = 노트북** (사용자 결정 2026-05-18, Jetson 이전은 다음 sprint backlog). L40S `lab1to4_roi` 학습 결과 기다리는 중.
- **Last update**: 2026-05-18 00:50 Asia/Seoul

## Goal
front_camera가 멀어 객체 디텍팅이 약한 문제를 완화하기 위해, **고정 ROI 영역을 crop 후 480x640으로 resize한 dataset** 으로 ACT 정책을 학습/추론한다. 1차 PoC는 단순·빠른 ROI crop+resize 단독으로 baseline을 확보하고, 정밀 instance segmentation은 (a) 결과가 부족할 때 (b) 우리 작업 객체+그리퍼로 fine-tune된 seg에 한해 후속 sprint에서 재평가한다. 성공 기준은 동일 split에서 (원본) vs (ROI crop+resize front + 원본 wrist) vs (원본 + color jitter aug) 세 조건의 eval rollout을 비교하여 어느 조건이 우월한지 또는 그렇지 않다면 그 이유를 문서화하는 것.

## ⚠️ 사고 예방 가이드라인 (2026-05-17 사고 후 추가)

### 1. ffmpeg av1/h264 인코딩 시 `-g <N>` 필수
- libaom-av1 default GOP = 10,000+ frame → random seek 비용 폭발 → ML 학습 4배 느림
- **반드시 `-g 30`** (30fps 기준 1초마다 keyframe) 또는 더 짧게
- 검증: `ffprobe -select_streams v -show_frames -of csv mp4 | grep -c ',I,'` 로 keyframe 개수 확인
- 14000 frame 기준 470개 이상 정상, 10개 미만 broken

### 2. dataset hub push 시 디렉토리 symlink 따라가지 않음
- `60_make_processed_dataset.py` 가 wrist/data/meta/episodes를 symlink로 만들지만 hub push가 따라가지 않음
- **반드시 cp로 변환 후 push**:
  - `rm $DST/videos/observation.images.wrist_left && cp -r $SRC/.../wrist_left $DST/videos/`
  - `rm $DST/data && cp -r $SRC/data $DST/`
  - `rm $DST/meta/episodes && cp -r $SRC/meta/episodes $DST/meta/`
- Task #22 후속: `60_make_processed_dataset.py` 에 `--copy-mode` 옵션 추가

### 3. validator 한계
- `validate_dataset_fast.py` 는 packed dataset (1 mp4 안에 여러 episode) 도 [OK] 반환하지만 frame 수만 검증
- **mp4 keyframe 검증은 별도 ffprobe 필요** (validator 미포함)
- 향후 validator에 keyframe interval 체크 추가 검토

### 4. Hub re-push 시 cache 충돌
- L40S 등 학습 머신의 LeRobot cache (`~/.cache/huggingface/lerobot/<repo>/`) 가 옛 버전이면 새 hub 변경분 안 받음
- dataset 수정 후 학습 머신에서 **반드시 `rm -rf ~/.cache/huggingface/lerobot/<repo>` 후 trigger**

### 5. 학습 wrapper 재실행 시 OUTPUT_DIR checkpoint 충돌
- `62_train_existing.sh` (또는 61)이 이전 학습의 checkpoint 발견 시 abort
- broken 학습 결과면 `rm -rf training/lerobot_gpu/outputs/<job_name>` 후 fresh start
- 정상 학습 결과면 env에 `TRAIN_RESUME=true` 로 재개

## Locked decisions (확정)
- **1차 PoC = ROI crop + resize 480x640** (사용자 결정 2026-05-17 + Codex 자문 합의):
  - 작업 영역만 crop → 원본 해상도(480x640)로 resize. 검정/단색 fill 영역 0, 정보 손실 0, latency 0.33ms.
  - YOLO·SAM 불필요. 학습-추론 픽셀 좌표 완전 동일.
  - LeRobot ACT는 ImageNet pretrained ResNet18 + `use_imagenet_stats=True` default. crop+resize는 자연 픽셀만 유지하므로 OOD 영역 0.
- **ROI = (80, 80, 480, 360) 4:3** (Codex 5.5 xhigh 자문 결과 2026-05-17):
  - 출력 640x480 (4:3) 비율 일치 → stretch 0.
  - 이전 5:4 (120,80,400,320) 대비 면적 1.35× 넓어져 그리퍼·작업물체 포함 가능성↑.
- **학습 경로 = offline + on-the-fly 둘 다 만들어 ablation** (사용자 결정 2026-05-17):
  - Codex 권장은 (나) on-the-fly 전환 (offline은 AV1 인코딩 2회 → 추가 lossy round-trip).
  - 사용자 선택: Phase 2e 분포 차이 측정 선행 + Phase 3 ablation에서 offline vs on-the-fly 둘 다 학습 비교.
- **seg fill 추가 비추** (Codex 1차 자문 결과): COCO yolov8n-seg는 그리퍼·우리 작업객체(buds/card)를 못 잡거나 오인식. seg jitter는 ACT 시퀀스 학습에 negative. CPU latency 58.8ms로 30Hz 초과. 우리 객체+그리퍼 fine-tune seg 가능해진 뒤 별도 sprint로 재평가.
- **실시간 추론에 AV1 round-trip 시뮬레이션 비추** (Codex 5.5 xhigh): frame 단위 AV1 encode/decode는 latency·jitter 폭발. h264 lossless로 AV1 artifact 재현 불가.
- **front만 처리, wrist는 원본 유지 (1차 안)**: ablation으로 검증. wrist에 COCO seg 적용은 noise source.
- **학습-추론 동일 마스킹 파이프라인 사용**: 같은 모델 가중치, 같은 conf threshold/NMS/resize/interpolation, 같은 fallback. 단 "byte-level 완전 동일"은 가설(아래 참조).
- **데이터셋 in-place 수정 금지**: 새 repo_id로 파생 생성, 원본 보존. 이유: 원본 손상 시 복구 비용 큼 + 비교 baseline 보존 필요.
- **워크트리는 master 기반**: 통합 브랜치(em) 아닌 master에서 직접 분기. upstream 해제됨.

## Working hypotheses (1차 가설 — Phase 1/2에서 검증)
- **마스킹 범위 = "배경만 단색, 로봇 팔/그리퍼 보존"**: 1차 보수안. Codex 1차 리뷰에서 "팔까지 지우면 self-position 단서 상실" 위험 지적. 단 "작업면(테이블)" 보존 여부는 미검증 — 작업면이 phase 단서일 수도, 노이즈일 수도. Phase 2 시제품에서 시각 확인 후 확정.
- **byte-level 마스킹 동일성 달성 가능**: train/eval 픽셀 분포 격차 최소화 목표. 실제로 video codec 압축/디코딩 round-trip, resize 보간 차이로 어디까지 좁힐 수 있는지는 측정 필요.
- **front 마스킹만으로 도메인 갭 충분히 줄임**: wrist 원본 유지 시 multi-camera fusion 도메인 격차가 학습을 wrist-편향으로 끌고 갈 위험 존재.

## Phase 1 실측 결과 (2026-05-17)
- **1a YOLO 산출물**: `2_em/embedded/yolov8n.pt`(det) + `yolov8n-seg.pt`(seg) 둘 다 **Ultralytics COCO 80 class 사전학습 그대로** (`is_COCO_standard=True`). 팀원이 우리 작업물체(buds/card/kboard)나 그리퍼로 fine-tune한 산출물은 없음. 사용 패턴은 `embedded/vision/vision_detector.py::YoloDetector` (NORMAL=det, JARVIS=seg, `get_masks()` 보유).
- **1b-1 info.json**: `codebase_version=v3.0`, fps=30, 480x640, codec=**av1**, pix_fmt=yuv420p, chunks_size=1000. 카메라 키 2개(`observation.images.front`, `observation.images.wrist_left`) — buds_left_la1은 dataset_notes에 `wrist_right` 기록 있어도 feature에는 없음.
- **1b-2 매핑**: `buds_left_la1` 10 episodes 기준, **file-NNN.parquet ↔ file-NNN.mp4 ↔ episode N** 1:1 매핑 확정. parquet rows = mp4 nb_frames (713/713, 696/696, ...). `frame_index`는 episode 내부 0..L-1, `index`는 dataset 전역 누적. front/wrist nb_frames 동일.
- **1b-3 round-trip**: file-002(689f, 23s, 10.1MB) av1→av1 재인코딩 26.5s (≈1× realtime, cpu-used=8 crf=30). nb_frames/duration/codec/pix_fmt 모두 보존. **단 출력 크기 10.1MB → 0.4MB (1/25)** — crf 30이 압축 과도. Phase 2에서 시각 품질 확인 후 crf 조정 필요. h264 옵션도 `60_make_processed_dataset.py`에 이미 존재.
- **도구 재사용 가능**: `60_make_processed_dataset.py`는 이미 (a) target key별 ffmpeg vf 적용 + (b) data/meta symlink + (c) info.json 갱신 + (d) av1/h264 codec 선택 패턴 구현 완료. **YOLO 마스킹은 vf 필터를 `drawbox` → YOLO seg mask overlay로 교체**하면 됨.

## Open questions
- **Phase 2 진입 시 ROI 좌표 결정 방법**: dataset별 front 카메라 첫 프레임을 추출해 시각 확인 후 (x, y, w, h) 손으로 잡을지, 자동 후보(예: gripper home 위치 주변 사각형) 생성할지. 1차는 수동. 현 후보 (120,80,400,320) = 5:4.
- **Aspect ratio 처리 (Codex 가설 #2)**: ROI 5:4 → 480x640(4:3) resize 시 stretch 발생. 옵션 (i) stretch 그대로, (ii) aspect-preserving + letterbox/pad, (iii) ROI를 4:3 (예: 80,40,480,360)로 잡아 stretch 0. 소규모 ablation 또는 ROI를 4:3로 재선택.
- **dataset별 ROI 다양성**: buds/card/kboard/wm 등 task마다 카메라 각도 비슷한지 확인. 비슷하면 공통 ROI, 아니면 dataset별 캘리브.
- **그리퍼가 ROI 안에 항상 있는지** (Codex 우려): episode 여러 프레임 검토 필요. ROI 밖으로 나가는 episode 있으면 ROI 확장 또는 dataset 제외.
- **End-to-end latency**: ROI crop+resize는 0.33ms로 사실상 무비용. 30Hz 유지 가능성 높음. ACT 단독 36ms 사례(007 버그)는 별개.
- **BGR/RGB 채널 순서 위험** (Codex 함정): LeRobot tensor 변환 경로 (opencv BGR → numpy → torch tensor) 에서 채널 순서가 어디서 바뀌는지 확인 필요. 마스킹된 dataset의 mp4도 BGR 기준으로 fill되어야 일관됨. 본 PoC는 crop+resize라 fill 없어서 이 위험 줄어들지만 후속 fill 작업에선 필수 점검.
- **train-inference preprocessing mismatch 위험** (Codex 함정): offline 마스킹 dataset 학습 vs 실시간 추론 wrapper의 crop+resize 구현이 픽셀 단위 동일한지. ffmpeg crop+scale과 cv2.resize 보간 차이 측정 필요 (Phase 4).
- 마스킹된 데이터셋 hub push 여부 (1.4GB+면 upload_large_folder 필요).
- 손목 카메라 색 분포 격차 줄이는 보조 처리 필요한지.
- **(후속, 별도 sprint) YOLO seg fine-tune 채택 시**: 우리 객체+그리퍼 라벨링, mask recall·temporal stability·e2e latency 통과 기준 정의.
- **마스크 누락 프레임 처리 정책**: (a) 직전 mask hold (b) 저신뢰도면 raw (c) 저신뢰도면 전체 단색. **연속 실패 시 age limit·episode 중단·telemetry 기록** 정책. train/eval 동일 필수.
- **Train-inference mask 분포 불일치 시나리오**: train은 offline batch YOLO(고품질), inference는 realtime YOLO(thread 분리·old mask)이라 분포 차 가능. 어디서 어떻게 측정·격차 모니터링할지.
- **End-to-end latency budget**: 30Hz 고집 vs 20/15Hz fallback. ACT 단독 36ms 사례(007 버그) 있어 30Hz는 이미 초과 가능성. camera adapter + YOLO + mask 합성 + ACT inference 합산 측정 기준 필요.
- 손목 카메라 색 분포 격차 줄이는 보조 처리 필요한지.
- 마스킹된 데이터셋 hub push 여부 (1.4GB+면 upload_large_folder 필요).

## Phases
1. **[DONE]** Phase 0 — 셋업: Jira 티켓·워크트리·브랜치·lerobot env symlink (완료 2026-05-17 02:48).
2. **[DONE]** Phase 1 — 사전 점검:
   - 1a) ✅ 팀원 YOLO 산출물 탐색 완료 (COCO 80 class 사전학습 yolov8n/yolov8n-seg, 별도 fine-tune 없음).
   - 1b) ✅ LeRobot v3 구조 실측 완료 (file-N.parquet ↔ file-N.mp4 ↔ episode N 1:1, av1, 30fps, 480x640).
   - 1c) ✅ 마스킹 전략 (A) ROI 역마스킹 선택 (2026-05-17).
3. **[DONE]** Phase 2 — ROI crop+resize + 분포 측정 + on-the-fly + 일관성 검증:
   - 2a) ✅ `60_make_processed_dataset.py --mode roi-crop-resize` 추가.
   - 2b) ✅ `buds_left_la1` 단일 episode + 전체 변환 + validator 통과.
   - 2c) ✅ 그리퍼 ROI 시각 점검 grid.
   - 2d) ✅ ROI 4:3 (80,80,480,360) 재선택.
   - 2e) ✅ 분포 차이 측정 (PSNR 42dB / SSIM 0.991 / ResNet18 feat ratio 0.735).
   - 2f) ✅ LeRobot `ImageTransforms` 조사 → callable image_transforms 파라미터 활용.
   - 2g) ✅ `buds_left_lab1to4_roi` (85 ep, 5 mp4 packed) 변환.
   - 2h) ✅ `on_the_fly_transform.py` wrapper (sanity test 통과).
   - 2i) ✅ `buds_left_lb1to4_roi` (45 ep, 3 mp4 packed) 변환.
   - 2j) ✅ **공통 preprocessing 모듈** (`lib/roi_preprocess.py`): numpy/torch 양쪽 + inference single entrypoint.
   - 2k) ✅ **JPEG aug** (`v2.functional.jpeg`, quality 75-95, p=0.3, train-only, uint8/float 자동 변환).
   - 2l) ✅ **Golden frame test**: train wrap ↔ infer wrap PSNR 60dB / max abs 0.0028 / ResNet18 cosine 0.9995 ✓.
   - 2m) ✅ **Pipeline consistency 검증** 8/8 항목 (채널·ROI·interpolation·shape·dtype·range·aug·byte-level).
   - 2n) ✅ **Validator packed dataset 지원 fix** (data parquet의 episode_index counter 기반).
4. **[TODO]** Phase 3 — Ablation 학습: 동일 split·동일 step·동일 lr로 비교:
   - (A) 원본 / (B) **offline** ROI processed front+원본 wrist / (C) **on-the-fly** ROI transform front+원본 wrist / (D) 원본 + color jitter aug
   - ACT 기준. step·batch·lr 고정. 학습 wrapper에 fixed crop+resize transform 등록 (on-the-fly용).
5. **[IN PROGRESS]** Phase 4 — **노트북** 실시간 추론 wrapper (사용자 결정 2026-05-18: Jetson 이전 포기, 다음 sprint backlog):
   - 4a) ✅ `lib/roi_preprocess.py` 위치 승격: `docs/yolo_lerobot/lib/` → `embedded/scripts/lerobot/lib/` (Codex 6차 권고).
   - 4b) ✅ `apply_roi_patch.py` (monkey-patch SOFollower/BiSoFollower.get_observation, env LEROBOT_ROI_ENABLE 활성화).
   - 4c) ✅ `33_run_policy_roi.sh` wrapper (32_run_policy.sh + LEROBOT_ROI_ENABLE=true).
   - 4d) ⏳ 학습 (B) lab1to4_roi 끝나기 기다림 → 모델 hub push 자동.
   - 4e) ⏳ 노트북에서 두 모델 비교:
     - [A 원본]  `./scripts/lerobot/32_run_policy.sh <buds_left_la1to4_act_*>`  (ROI 안 함)
     - [B ROI ]  `./scripts/lerobot/33_run_policy_roi.sh <buds_left_lab1to4_roi_*>`  (ROI 적용)
   - 4f) ⏳ MR (대상 em).

   ~~(Jetson 이전 작업은 docs/jetson_record_setup/ 다음 sprint backlog)~~

5b. **[TODO, 본 sprint 무관]** Jetson 이전 PoC: `docs/jetson_record_setup/plan.md` — 메모리 검증·363 통합·tegrastats 등. 본 sprint 완료 후 별도 Jira 티켓.

~~기존 Jetson 메모리 검증 단계 (4c-4h)는 다음 sprint로~~:
     - `sudo tegrastats --interval 1000 --logfile /tmp/tegrastats_policy.log` (`nvidia-smi` 는 Jetson 부적합)
     - 10-30분 soak test (queue/leak 으로 OOM 몇 분 뒤 드러날 수 있음)
     - Python 내부: `psutil.Process().memory_info().rss`, `torch.cuda.memory_allocated()`, `torch.cuda.memory_reserved()` 1초마다 로깅
     - 예상 사용량: **2-4 GB** (1-2GB는 낙관적). Orin Nano unified memory + CUDA reserved 포함.
   - 4d) **메모리 OK 확인 후** S14P31D101-363 통합 결정 (em pull 또는 ShmCameraAdapter cherry-pick).
   - 4e) **메모리 부족하면 fix**: ACT batch 1 강제, LeRobot video encoding queue 끄기 (AV1 SW encoder 위험), cv2 in-place 처리.
   - 4f) ⚠️ **ShmCameraAdapter RGB/BGR 함정 점검** (Codex 6차): adapter가 config.color_mode=RGB면 BGR→RGB 변환해서 반환 → 우리 `bgr_uint8_to_act_input()` 호출 직전 채널 명시 확인 필수.
   - 4g) `policy_daemon.py` 에 env-gated hook 추가 (예: `LEROBOT_ROI_ENABLE=true`).
   - 4h) ACT inference latency 측정 (Jetson 환경 실측).
6. **[TODO]** Phase 5 — eval rollout 결과 정리, MR. seg fine-tune 후속 작업 backlog (별도 Jira 티켓).

## Next action
Phase 3 진입: L40S 46GB GPU 서버에서 4 조건 ablation 학습 (A 원본 / B offline ROI / C on-the-fly ROI / D on-the-fly + JPEG aug). dataset 시작 후보 = `buds_left_la1` (10 ep, 빠른 sanity check 후 lab1to4 로 확장). 학습 wrapper = `61_mask_and_train.sh` 패턴 확장 또는 새 script.

## References
- [history.md](./history.md) — 시간순 진행 기록 및 Codex 리뷰 요약
- Jira: [S14P31D101-368](https://ssafy.atlassian.net/browse/S14P31D101-368) (Epic: 모방학습 S14P31D101-151)
- 관련 기존 도구: `scripts/lerobot/60_make_processed_dataset.py`, `scripts/lerobot/61_mask_and_train.sh`, `embedded/vision/lerobot_camera_adapter.py`
- 관련 이슈: `embedded/docs/bug/lerobot/007_three_camera_30fps_instability.md` (30Hz ACT 단독 36ms 사례)
