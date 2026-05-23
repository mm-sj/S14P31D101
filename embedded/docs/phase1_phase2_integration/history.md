# History — phase1_phase2_integration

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
