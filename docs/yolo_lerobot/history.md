# History — yolo_lerobot

## 2026-05-18 00:50 Asia/Seoul — Phase 4 추론 wrapper 작성 + 추론 환경 = 노트북으로 변경

- 사용자 결정: **Jetson 이전 포기, 추론도 노트북에서 진행**. Jetson 셋업 부담 + 메모리 8GB 빡빡 → 본 sprint 마무리 위해 단순화. Jetson 작업은 `docs/jetson_record_setup/` 다음 sprint backlog로 보존.
- Phase 4 노트북 추론 wrapper 작성 완료:
  - 4a) `docs/yolo_lerobot/lib/roi_preprocess.py` → `embedded/scripts/lerobot/lib/roi_preprocess.py` 위치 승격 (Codex 6차 권고).
  - 4b) `embedded/scripts/lerobot/runtime/apply_roi_patch.py` (monkey-patch):
    - env `LEROBOT_ROI_ENABLE=true` 면 `SOFollower.get_observation()` / `BiSoFollower.get_observation()` 에 hook 적용
    - obs dict 안의 front 카메라 (default: `front` / `left_front`) 만 crop+resize, wrist 원본 유지
    - sanity test 통과 (`apply_roi_patch.py` 단독 실행 시 patch 적용 확인)
  - 4c) `embedded/scripts/lerobot/33_run_policy_roi.sh` wrapper:
    - 32_run_policy.sh 위임 + PYTHONSTARTUP 으로 apply_roi_patch 자동 활성
    - 두 모델 비교 환경 (`32` = 원본 / `33` = ROI 적용) 일관된 패턴.
- 단순화된 영향: Jetson 메모리 검증·tegrastats·363 머지·NVENC 우려 모두 본 sprint 범위 밖. 다음 sprint backlog.
- 다음: L40S `lab1to4_roi` 학습 끝나면 노트북에서 33_run_policy_roi.sh 실행해 (A) 원본 vs (B) ROI 비교.

## 2026-05-17 22:00 Asia/Seoul — Codex 6차 (363 머지 + Jetson 메모리 평가)

- 팀원이 `origin/S14P31D101-363-act-multi-cashing` push (207 files, +3343 -8071). 핵심: `lerobot_camera_adapter.py` (NEW, ShmCameraAdapter 클래스 196 lines).
- `git merge --no-commit --no-ff` 시뮬레이션 결과 **충돌 없음 ✓** (자동 병합 잘 진행됨). merge abort 후 검토.
- Codex 6차 자문 (session `019e35ff-eddc-7ab1-8256-9c8122eef012`, job `task-...bj30ou75d`) 결과:
  - **Q1 메모리**: Jetson Orin Nano 8GB에서 2-4GB 추정 (1-2GB는 낙관적). Unified memory + CUDA reserved 포함.
  - **Q2 통합**: ROI는 ShmCameraAdapter 내부 X, `policy_daemon` (observation 경계)에서 적용.
  - **Q3 충돌**: 파일 충돌 위험 낮음. runtime smoke test (policy_daemon import/connect, AutoStop 처리) 필요.
  - **Q4 머지 전략**: (b) 363이 em 머지 후 우리에서 em pull 추천. (a) 지금 머지는 reviewer 부담 ↑.
  - **Q5 Phase 4 위치**: lib/roi_preprocess.py 위치 승격 (`embedded/scripts/lerobot/lib/`). policy_daemon.py에 env-gated hook.
  - **Q6 검증**: `tegrastats` (Jetson은 nvidia-smi 부적합), psutil + torch.cuda.memory_allocated/reserved, 10-30분 soak.
  - ⚠️ **함정 발견 (큰 위험)**: ShmCameraAdapter는 `config.color_mode=RGB`면 BGR→RGB 변환해서 반환. 그 출력에 우리 `bgr_uint8_to_act_input()` 쓰면 채널 두 번 뒤집힘 → train-infer 분포 완전 다름. raw BGR을 받는 위치에서만 우리 함수 호출.
- 사용자 결정: **머지 보류** (메모리 검증 안 됐고 363 활용 결정 미정). 우리 push만 유지, 363 머지 X. Phase 4 진입 시 메모리 검증 후 통합 여부 결정.

## 2026-05-17 21:30 Asia/Seoul — Phase 3 학습 재개 + 사고 예방 가이드라인 추가

- dataset 재생성 (60_make_processed_dataset.py `-g 30` fix 적용) + hub re-push 완료.
  - front 5 mp4 keyframe = 227~499개 (이전 broken 2개 대비 100배+ 개선)
  - data/meta/episodes/wrist 모두 cp로 변환 (symlink → 실제 파일)
  - hub 15 files 정상 (data 1 + meta 4 + front 5 + wrist 3)
- 재생성 중 이상 현상: 60_make 가 5/5 처리 로그 출력했지만 실제 디스크에 file-003, 004만 남음. file-000~002 누락 (원인 불명, race condition 의심). 별도 ffmpeg 호출로 fix.
- L40S 학습 wrapper checkpoint conflict: broken 학습 결과 `outputs/.../buds_left_lab1to4_roi_masked_act_*` 발견 → 사용자가 `rm -rf` 후 fresh start.
- **사고 예방 가이드라인 5개 추가** (plan.md 새 섹션):
  1. ffmpeg 인코딩 시 -g 필수 (libaom-av1 default GOP 비효율)
  2. hub push 시 디렉토리 symlink 미동작 → cp 변환 필수
  3. validator는 keyframe 검증 미포함
  4. dataset 변경 후 학습 머신 cache 비우기 필수
  5. wrapper checkpoint conflict 시 broken은 rm, 정상은 RESUME

## 2026-05-17 18:55 Asia/Seoul — Phase 3 학습 사고 진단 (Codex 5차)

- (B) offline lab1to4_roi 학습 GPU 3 (L40S × 4 host, 우리 GPU 3 도둑질 중) 10h10m / 13% (26,601/199,200 step) — 정상의 4배 느림.
- data_s 1.0~1.3s, updt_s 0.137s → dataloader bottleneck.
- 사용자가 같은 host GPU 0의 lb1to4 학습과 비교 (정상 0.33s/step) → 4배 차이.
- **Codex 5차 자문 (session `019e3581-42e0-7183-aaf2-03cf44a7c4e0`, job `task-mp9n2pj2-lpwhm9`) 결정적 발견**:
  - **`lab1to4_roi/front/file-000.mp4`: 14,119 frames, 73 kbps, keyframe 2개 (333초 간격)**
  - 정상 `lb1to4/front/file-000.mp4`: 14,529 frames, 3.44 Mbps, **keyframe 7,269개 (2 frame마다)** → 3,600배 차이
  - 원인: `60_make_processed_dataset.py` 의 ffmpeg 인코딩에서 **`-g` (keyframe interval) 옵션 누락** → libaom-av1 default = 매우 긴 GOP
  - 영향: random sample 1장 디코딩 = keyframe부터 평균 수천 frame 순차 디코딩 → 매우 비쌈
- LeRobot video backend 추가 정보: torchcodec (CPU only, NVDEC AV1 미활용) 또는 pyav.
- ACT chunk_size=80은 image 80장 아닌 action chunk 길이 (observation delta=None). 즉 batch 16 × 2 cam = step당 32 image 디코딩. front 16장이 각각 수천 frame hidden decode.
- L40S × 4 host 환경: GPU 0/1 우리 팀, GPU 2/3 다른 팀 (우리 도둑질 중).
- **fix**: `encoder_args()` 에 `-g 30` 추가 (Codex 권장. 30 fps = 1초마다 keyframe).
- **사용자 의문 정리** (모두 맞음):
  - "AV1 인코더 문제?" → ✓ 인코딩 옵션이 디코딩 효율에 영향 (책 목차 비유)
  - "인코더 2번 안 하려고 해서?" → 횟수보다 두 번째 인코딩이 long-GOP 됨이 문제
  - "hub 데이터셋인데 왜 느림?" → hub 다운로드는 완료. local mp4 디코딩이 진짜 병목
- **Codex 최종 권장**: B 즉시 중단, C on-the-fly fresh start (또는 B front 재인코딩 후 재 학습).
- 다음 sprint: `60_make_processed_dataset.py --unpack` 옵션 + dataset record 시 short GOP 정책.

## 2026-05-17 08:00 Asia/Seoul
- Phase 2 전체 완료. Codex 5.5 xhigh 3차 자문(`task-mp8wi8vc-0vacvj`, session `019e32d8...`) 권고 충실 반영:
  - **Phase 2j 공통 preprocessing 모듈** (`docs/yolo_lerobot/lib/roi_preprocess.py`):
    - `crop_resize_bgr_hwc_uint8(numpy)` + `crop_resize_chw_tensor(torch)` + `bgr_uint8_to_act_input` (inference single entrypoint)
    - 단일 cv2.INTER_LINEAR backend → train/infer byte-identical 보장
  - **Phase 2k JPEG aug** (`on_the_fly_transform.py::TrainROITransform`):
    - `v2.functional.jpeg`, quality 75-95, p=0.3, train-only
    - uint8/float 자동 변환 (Codex 함정 1번 회피)
  - **Phase 2l Golden frame test**: train wrap ↔ infer wrap
    - PSNR mean 60.57 dB, max abs diff 0.0028, ResNet18 cosine sim 0.9995, L2 mean 0.67
    - 결론: 두 경로 사실상 byte-identical, Codex 가장 우려한 RGB/BGR mismatch 차단 ✓
  - **Phase 2m Pipeline consistency** 8/8 항목 ✓ (채널·ROI·interpolation·shape·dtype·range·aug·byte-level)
  - **Phase 2n Validator packed dataset 지원 fix**:
    - 기존: episode당 1 parquet 가정 → packed dataset에서 false-FAIL
    - 수정: `episode_index` counter 캐시 + `data_files > total_episodes` 만 fail
    - lab1to4_roi/lb1to4_roi/la1_roi 모두 [OK] regression
- 추가 측정: av1 round-trip latency = 200ms/frame (h264 7.4ms 대비) — Jetson Orin Nano에 av1 HW 인코더 없어서 추론 시 simulation 불가 확정.
- 시각 자료 16장+ 누적 (`samples/`): explain_codec_basics.png / explain_pipeline_and_ratio.png / distribution_gap_plots.png / golden_frame_test.png / verify_pipeline_consistency.png 등.
- Phase 3 학습 ablation 진입 가능. 4 조건 = (A) 원본 / (B) offline / (C) on-the-fly / (D) on-the-fly+JPEG aug.

## 2026-05-17 06:30 Asia/Seoul
- Phase 2a~2d 1차 실행 완료: roi-crop-resize 모드 추가, `buds_left_la1` (10 ep) 변환, validator 통과. **단 결과 사이즈 102MB→2.0MB (1/50)** av1 압축이 강함.
- 사용자 우려 제기: 학습 dataset av1 2회 인코딩 vs 실시간 추론 raw 카메라 → 분포 차이 가능성.
- **Codex 5.5 xhigh follow-up consultation** (session `019e32aa-d878-73b2-9ab5-83ac087a0069`, job `task-mp8uqds3-2x91co`) 최종 권고: **(나) on-the-fly transform 으로 전환**. 핵심:
  - offline = AV1 2회 (record + processed) → 추가 lossy round-trip. 25-50× 압축은 무시 가능 영역 아님.
  - on-the-fly = AV1 1회 (record) + decode → crop+resize transform → ACT.
  - 실시간 추론에 AV1 round-trip 시뮬레이션 추가는 latency·jitter 폭발로 비추. h264 lossless도 AV1 artifact 재현 불가.
  - Phase 3 전 필수 측정 3종: (1) offline vs on-the-fly의 PSNR/SSIM, (2) ImageNet normalize 직후 channel mean/std/abs diff, (3) frozen ResNet18 feature L2/cosine distance. 가능하면 ACT policy action mean delta.
  - 추가 함정: (i) ROI 5:4→4:3 stretch는 4:3 ROI로 다시 잡으라, (ii) ffmpeg scale bilinear vs cv2.resize INTER_LINEAR byte-identical 아닐 수 있음, (iii) RGB/BGR 순서 점검.
- 사용자 결정: (4) 분포 차이 측정 선행 + (3) offline + on-the-fly 둘 다 학습하여 ablation 비교. ROI = (80,80,480,360) 4:3 채택.
- Phase 2 재정의. `buds_left_lab1to4` (1.4GB, 85 ep, 5 mp4 packing) 변환은 분포 차이 측정 결과 보고 결정.
- v3 dataset 구조 추가 발견: `buds_left_lab1to4` 는 multi-episode-per-mp4 packing (18-20 episodes/file). episode meta의 `videos/<key>/{from,to}_timestamp` 로 mp4 내부 위치 추적. ffmpeg vf는 mp4 단위라 변환은 정상 작동.

## 2026-05-17 05:30 Asia/Seoul
- Phase 2 마스킹 방식 사용자 검토 진행 — 추가 옵션·시각 자료 생성:
  - `samples/compare_fills.png` (2560x1170): 4가지 fill 색(검정/회색/초록/ImageNet mean) + crop+resize + COCO seg fill 비교.
  - `samples/compare_fills_summary.json`: ImageNet 정규화 후 z-score, latency 측정.
  - 핵심 측정: LeRobot ACT는 ResNet18 ImageNet pretrained + `IMAGENET_STATS` 정규화 default (factory.py:32, configuration_act.py:100). `DatasetConfig.use_imagenet_stats: bool = True` 확인 (configs/default.py:35).
  - 검정 fill z-score (-2.12, -2.04, -1.80) ‖z‖=3.45 strongly OOD vs ImageNet mean fill (0, 0, 0) ‖z‖=0 neutral.
  - latency: crop+resize 0.33ms (가장 빠름) > ROI fill 1.11ms > yolov8n-seg 58.8ms (30Hz=33.3ms 초과).
- 사용자 결정: ROI crop+resize 채택. seg fill 추가 여부 Codex 자문.
- **Codex 자문 결과** (session `019e329b-d1ad-7652-a316-defff2055213`, job `task-mp8u59ps-4gzz50`): **crop+resize 단독 권장, seg fill 추가 비추**. 핵심 근거:
  - COCO seg는 그리퍼·우리 작업객체 못 잡거나 오인식 → mask 외부 fill = 작업 핵심을 지우는 전처리.
  - seg jitter는 ACT 시퀀스 학습에 negative (mask artifact 학습 위험).
  - latency 30Hz 초과.
  - ImageNet mean fill의 학습 친화성은 mask가 맞을 때만 의미.
  - `observation.state` proprioception은 그리퍼 pose 일부만 보완. 객체 pose는 시각 의존.
  - 추가 함정 지적: (i) wrist에 COCO seg 적용은 noise source, (ii) BGR/RGB 채널 순서 mismatch 위험, (iii) train-inference preprocessing mismatch.
- 사용자 컨펌: crop+resize 단독 채택. plan/history 반영, Phase 2a (60_make_processed_dataset.py 확장) 진입.

## 2026-05-17 04:45 Asia/Seoul
- Phase 1c 컨펌: 사용자 (A) **ROI 역마스킹** 선택. 본 PoC 범위는 고정 사각형 ROI 외부 단색 fill로 단순화. YOLO 기반 정밀 마스킹(C fine-tune / D 하이브리드)은 별도 sprint backlog로 이동.
- Goal·Locked decisions·Phases·Next action 모두 ROI 역마스킹 기준으로 재작성.
- Phase 1 종료. 다음은 Phase 2 (첫 프레임 시각 확인 + ROI 좌표 확정 + 30프레임 clip prototype).

## 2026-05-17 04:35 Asia/Seoul
- Phase 1a/1b 실측 완료. 주요 결과:
  - **1a YOLO 산출물**: `/home/gunho/project/2_em/embedded/yolov8n.pt`(det), `yolov8n-seg.pt`(seg). 둘 다 Ultralytics **COCO 80 class 사전학습본 그대로** (`is_COCO_standard=True`로 확인). 사용 코드 `embedded/vision/vision_detector.py::YoloDetector` (NORMAL=det, JARVIS=seg, `get_masks()` 메서드). 별도 fine-tune 산출물 없음.
  - **1b-1 info.json**: codebase_version=v3.0, fps=30, 480x640, codec=av1, yuv420p, chunks_size=1000. 카메라 키 2개(front + wrist_left).
  - **1b-2 매핑**: buds_left_la1에서 file-NNN.parquet rows ↔ file-NNN.mp4 nb_frames 완전 일치 (10/10 episode). frame_idx episode-local, index global. front/wrist 동기.
  - **1b-3 round-trip**: file-002 av1→av1 26.5s (≈1× realtime, cpu-used=8 crf=30). 모든 메타(nb_frames/codec/fps/pix) 보존. 사이즈 10.1MB→0.4MB (crf=30 압축 과도, Phase 2에서 시각 품질로 조정 필요).
  - **도구**: `60_make_processed_dataset.py`가 이미 vf 필터 교체 + symlink + info 갱신 패턴 구현 완료. YOLO 마스킹 = vf 필터만 교체로 충분.
- **Phase 1c blocker**: COCO 80 class만으로는 그리퍼/작업물체(buds/card/kboard) 인식 불가 → "팔/그리퍼/작업물체 보존, 배경만 단색화" 가설 직접 달성 불가. 옵션 (A) ROI 역마스킹 / (B) SAM 자동 / (C) YOLO-seg fine-tune / (D) 하이브리드. 사용자 컨펌 필요.

## 2026-05-17 03:48 Asia/Seoul
- Codex Round 3 최종 합의 도달 (session `019e323c-a31e-7413-a249-d12c45a3ee94`, fresh — 이전 resume hang으로 재시작).
- 5개 영역 모두 "충분" 판정:
  - YOLO 마스킹 가능성 (YOLO-seg 또는 bbox+SAM, Phase 1c 선택)
  - LeRobot v3 dataset 구조 (parquet↔mp4 매핑, 동기, round-trip validator)
  - 실시간 latency (ACT 36ms 사례, 30/20/15Hz fallback, YOLO thread 측정)
  - 학습-추론 정합성 (동일 가중치/conf/NMS/resize/fallback, 분포 격차 측정)
  - multi-camera 도메인 갭 (front만 마스킹 + 원본 wrist 가설, ablation)
- 추가 이견 없음. 계획 확정.
- 다음: Phase 1 본 작업 시작 (팀원 YOLO 산출물 탐색 + dataset round-trip 검증).

## 2026-05-17 03:18 Asia/Seoul
- Codex Round 2 결과: Round 1 이견 8개 모두 반영 확인 (Y). 남은 모호함 2개:
  - Goal과 Phase 1c의 "segmentation" 표현 일관성 → Goal을 "YOLO 기반 instance segmentation (YOLO-seg 또는 YOLO bbox + SAM, Phase 1c에서 선택)"로 명확화.
  - Next action에 round-trip 검증 강도 부족 → Next action(b)에 "단일 episode mp4 round-trip 테스트(원본 → 추출 → 재인코딩 → validator 통과)" 명시 추가.
- 다음: Codex Round 3 — 최종 합의 확인.

## 2026-05-17 03:05 Asia/Seoul
- Codex Round 1 리뷰 완료 (session `019e31e9-f82f-7693-a5bd-6d571ef5fbdc`). 주요 이견 반영해 plan.md 1차 수정:
  - "Locked decisions"에서 과신성 항목 2개를 별도 "Working hypotheses" 섹션으로 강등:
    - "마스킹 범위 = 배경만, 팔/그리퍼/작업면 보존" → 작업면 보존은 미검증. Phase 2 시제품에서 확인.
    - "byte-level 학습-추론 동일성" → "같은 모델 가중치/conf/NMS/resize/fallback 사용"으로 표현 완화, "byte-level" 자체는 가설로.
  - Phase 1 확장: 1a) YOLO 산출물 탐색 + 1b) **LeRobot v3 구조 실측** (parquet↔mp4 frame index 매핑, front/wrist 동기, 단일 episode round-trip 검증) + 1c) 마스킹 전략 확정.
  - Phase 2 보강: 전체 dataset 변환 전에 **짧은 clip temporal mask jitter smoke test** 선행.
  - Phase 3에 "학습 시 mask 적용 방식(offline pre-masked vs on-the-fly transform) 사전 확정" 명시.
  - Phase 4에 "train-inference 마스크 분포 격차 측정" 명시.
  - Open questions에 다음 4개 추가/구체화: v3 frame index 매핑, mask 누락 age limit·episode 중단·telemetry, train/inference mask 분포 불일치 측정 방법, end-to-end latency budget(ACT 36ms 사례 근거).
  - Next action 확장: YOLO 탐색 + dataset round-trip 검증 병행.
- Codex Round 1 동의 포인트: Phase 0→1 순서, Phase 2의 `60_make_processed_dataset.py` 패턴 사용, Phase 4의 YOLO thread/fallback 구조, 분리된 plan/history 구조, 분량 적절.
- 다음: Codex Round 2 — 수정된 plan.md 재검증.

## 2026-05-17 02:48 Asia/Seoul
- Plan 문서 생성. Goal: YOLO segmentation 후처리 데이터셋으로 ACT 학습/추론 PoC.
- 환경 셋업 완료:
  - Jira 스토리 S14P31D101-368 생성 (epic: 모방학습 S14P31D101-151, SP=3, 활성 스프린트 자동 추가, 상태 진행 중)
  - 워크트리 `/home/gunho/project/master_yolo` 생성 (origin/master 81ce70c 기반)
  - 브랜치 `S14P31D101-368-feat-yolo_mask-001-em` 생성, upstream 해제 (실수로 master에 push 방지)
  - lerobot env symlink 완료 (teleop.env/record.env/host.local.env → ~/.config/lerobot/ 정본)
- Codex 1차 리뷰 (session `019e31d3-8539-7d62-aba8-f1d7b083708e`) 결과 요약:
  - (1) 마스킹: detection bbox 부적합, segmentation 필수. 배경만 단색이 1차 보수안. 빨강 fill의 경계 jitter가 정책에 노이즈로 작용 가능. 대안으로 mask를 별도 channel로 넣거나 color jitter augmentation으로 대체 검토 권장.
  - (2) 데이터셋 교체: `60_make_processed_dataset.py`에 이미 비슷한 패턴 존재. info.json codec/width/height/shape 갱신 + `validate_dataset_fast.py` 통과 필요. v3는 episode 단위 mp4가 아닐 수 있어 frame offset 보존 중요.
  - (3) 실시간 추론: `ShmCameraAdapter`로 카메라 점유 충돌 회피. 30Hz=33.3ms 빡빡 (ACT 단독 36ms 사례 있음). YOLO를 별도 thread + mask hold/age 정책 권장. 30Hz보다 20/15Hz fallback 현실적.
- Sub-question 결정: "front만 마스킹, wrist는 원본"은 안일하지 않으나 multi-camera 도메인 격차·phase 단서 손실 위험 있어 ablation 필수.
- 다음 단계: 팀원 YOLO 산출물 위치 확인 (Phase 1 시작).
- Source: Claude 세션 (사용자 zrlarjsghz@gmail.com, 2026-05-17 오전).
