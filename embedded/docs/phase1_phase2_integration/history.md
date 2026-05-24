# History — phase1_phase2_integration

## 2026-05-24 19:05 Asia/Seoul

- **HOLD 결정**: 전시회 대응을 위해 jetson2_master로 복귀. 데이터 재수집 후 전시회 완벽 시연 목표.
- 현재 브랜치(376) 커밋+push 보존 후 jetson2_master 체크아웃 예정.
- ACT inference FPS 5~6Hz 원인 분석: GPU 추론 + 카메라 파이프라인 매 스텝 실행이 병목. fastpath(n_action_steps=40)는 구현돼 있으나 카메라 read가 스킵 안 됨. 재개 시 큐 팝 스텝 카메라 스킵이 핵심.
- gdm 종료 시 jitter 감소 확인 (GPU 경합). 전시회 운영 시 `sudo systemctl stop gdm` 필수.
- early_stable 89.1s 정상 트리거 (TASK_STABLE_THRESHOLD=8°, TASK_MAX_TIME_S=90).
- host.local.env 변경: TASK_STABLE_THRESHOLD=8.0, TASK_MAX_TIME_S=90, LEROBOT_RECORD_TIMING=true.
- 복귀 브랜치: jetson2_master (로컬+원격 모두 존재, e3a92b5가 시연 002 마지막 머지).

## 2026-05-24 17:03 Asia/Seoul

- POLICY_PROFILES_PRELOAD 6개 → 2개로 축소 (wm_remove, kboard_create_bimanual)
  - 이유: RAM 7300/7607MB (96%) → 5571MB (73%)로 1.7GB 확보
  - 제거된 4개: kboard_creat, bm_remove, buds_remove, card_remove
  - 나중에 다른 태스크 쓸 때 host.local.env에서 복원 필요
  - 변경 위치: embedded/config/lerobot/host.local.env L28
- phase1_auto conf 임계값 0.45→0.10, stable_min_count 3→2 (YOLO 업데이트 드문 환경 대응)
- policy_daemon 재시작 시 kill은 `pkill -f policy_daemon.py` 또는 `-9` 필수
  - `kill <uv-run-PID>`만 하면 실제 python child가 시리얼 포트 점유한 채 좀비로 남음

## 2026-05-24 16:55 Asia/Seoul

- Phase 1 실이동 검증 PASS
  - `{"action":"phase1","side":"both","dry_run":false}` → 우팔이 마우스 위치로 접근 성공
  - 정확도: "얼추 비슷" — Phase 1 목표(거친 접근) 달성 수준
  - 발견: `side="left"` 직접 지정 시 그리드 범위 벗어남 (left grid cam_x: 0.098~0.612, 물체 cam_x=-0.071)
    → `side="both"` 사용 시 cam_x 부호로 자동 우팔 라우팅됨 ✅
  - perception 캐시 체크: class_id=0 (사람/손)이 잡힐 때 not_found. 마우스 위치 확인 필요
- Bug 017 fix(SHM resource_tracker) 실전 검증 — policy_daemon 재시작 후에도 color SHM 생존 ✅

## 2026-05-24 16:32 Asia/Seoul

- Bug 017 해결: camera_daemon color SHM이 reader 프로세스 종료 시 Python resource_tracker에 의해 unlink되는 문제
  - 근본 원인: `SharedMemory(create=False)`도 resource_tracker에 등록 → reader 프로세스 exit 시 shm_unlink() 호출
  - depth SHM은 camera_daemon 내부에서만 reader 생성 → 외부 프로세스 exit 영향 없어 살아남음
  - 수정: `vision/shm_transport.py` SharedMemoryReader.__init__ 끝에 `resource_tracker.unregister()` 추가
  - 검증: `python3 -c "from vision.shm_transport import SharedMemoryReader; r=SharedMemoryReader('top'); r.close()"`  
    exit 후 `/dev/shm/camera_top` 생존 확인 ✅
  - 버그 문서: `embedded/docs/bug/lerobot/017_shm_color_deleted_by_resource_tracker.md`
- camera_daemon 재시작 (host.local.env 소싱): camera_top/arm-left/arm-right/camera_top_depth 전부 정상 생성
- policy_daemon 재시작: 소켓 up, perception stream connected — 팔 전원이 없어 runtime 미초기화 (motor id=2 no status packet)

## 2026-05-24 16:17 Asia/Seoul

- policy_daemon 6모듈 분리 완료 및 커밋 (d9e9b42): daemon_config/state/policy_runtime/phase1_runner/stream_loops
- phase1_runner.py 버그 3개 수정:
  - Bug1: class_id 필드 없음 → object_id("unknown_64_0")에서 파싱하는 _parse_class_id() 추가
  - Bug2: position_3d 항상 null → bbox center + 고정 깊이(0.55m)로 cam_xy 추정 (Branch B 추가)
  - Bug3: pixel 필드 없음 → bbox=[x1,y1,x2,y2]에서 center 직접 계산
- camera_daemon SHM 삭제 현상 확인 (wrist USB 뽑힘 → SHM deleted) → camera_daemon 재시작으로 해소
- inference 조기 종료 버그 발견: EPISODE_TIME_S=300이라 early_stable 안 트리거 시 5분 대기
  - TASK_DEBUG_POSE_DIAG=1 + TASK_MAX_TIME_S=60 환경변수로 진단 시작
- policy_daemon 재시작 (TASK_DEBUG_POSE_DIAG=1 포함), 소켓 대기 중

## 2026-05-24 06:25 Asia/Seoul

- 계획 생성. Goal: YOLO 접근(Phase 1) + ACT 정밀(Phase 2) 통합 파이프라인 구현
- Branch: challenge
- 기존 계획서(embedded/docs/phase1_phase2_integration_plan.md) 기반으로 보강

### 완료 항목

- apply_roi_patch() → policy_daemon._install_safety_patches() 끝에 추가 (policy_daemon.py:456-457)
  - LEROBOT_ROI_ENABLE=true 시 robot.get_observation() monkey-patch 활성
  - no-op gated, 기존 동작 무변경
- step1_verify_yolo_roi.py 작성 및 실행 PASS
  - 탑캠 원본 640×480 프레임 취득 OK
  - YOLO(yolov8n.pt) 원본에서 실행: mouse 2개 감지 (conf 0.68, 0.52)
  - roi_center (80,80,480,360→640×480) PASS
  - roi_half-right (x=80,w=240, 90°CCW, letterbox→640×480) PASS
  - roi_half-left  (x=320,w=240, 90°CW,  letterbox→640×480) PASS

### 핵심 발견 (메모리)

- YOLO 별도 프로세스 실행 시 RSS +624MB
  - PyTorch 런타임: +357MB (주범)
  - ultralytics: +39MB
  - yolov8n.pt 가중치: +6MB
- policy_daemon 프로세스 내부에서 YOLO 로드 시 증분: +45MB (PyTorch 이미 로드됨)
- 결정: YOLO를 policy_daemon 내부로 통합 (별도 프로세스 X)

### 다음 세션 시작점

policy_daemon.py에 "action": "phase1" 소켓 핸들러 구현 (Codex에 위임 예정)
