# Jabis API 구현 현황 요약

> **최종 수정**: 2026.04.29  
> **작성자**: 박소연 (통신/통합 담당)  
> **원본 계약 문서**: [api_contract.md](./api_contract.md)

---

## 1. API 구현 현황

> **본인 파트가 포함된 항목에서 필요없는 부분, 빠진 부분, 의문이 생기는 부분 있으면 공유 부탁드립니다. 이상 없으면 ✅ 체크 표시 부탁드립니다.**

| 엔드포인트 | 흐름 (방향) | 상태 | 파일 | 용도 |
|---|---|---|---|---|
| `GET /health` | FE → BE | ✅ 완료 | `main.py` | 백엔드 서버 구동 확인 |
| `POST /api/reason` | 2호기 → BE | ✅ 완료 | `reason.py` | LLM 추론 (상황+음성 → 로봇 행동 판단) |
| `POST /api/robot/e-stop` | FE → BE (→ 2호기) | ✅ 완료 | `e_stop.py` | 긴급 정지 트리거 |
| `POST /api/robot/e-stop/resume` | FE → BE (→ 2호기) | ✅ 완료 | `e_stop.py` | 긴급 정지 해제 |
| `GET/POST/PUT/DELETE /api/objects` | FE → BE | ✅ 완료 | `objects.py` | 물체 목록 관리 (조회/수동등록/수정/삭제) |
| `POST /api/objects/register/start` | FE/2호기 → BE (→ 1호기) | 🚧 미구현 | `objects.py` | 로봇 카메라를 통한 신규 물체 학습(촬영) 시작 |
| `GET /api/objects/register/{id}/status` | FE → BE | 🚧 미구현 | `objects.py` | 물체 캡처 진행 상황 폴링 |
| `POST /api/objects/register/{id}/confirm` | FE → BE | 🚧 미구현 | `objects.py` | 캡처 완료 후 이름 확정 및 DB 저장 |
| `GET /api/objects/{id}/positions` | FE → BE | 🚧 미구현 | `objects.py` | 물체의 모드별 원위치(홈) 전체 조회 |
| `PUT /api/objects/{id}/positions/{mode}` | FE → BE | 🚧 미구현 | `objects.py` | 특정 모드일 때 해당 물체가 정리되어야 할 위치 지정 |
| `GET /api/robot/health` | FE → BE | ✅ 완료 (stub) | `robot.py` | 로봇(2호기) 연결 상태 확인 |
| `GET /api/robot/state` | FE → BE | ✅ 완료 | `robot.py` | 로봇의 현재 상태 (관절/동작/모드/brain) 전체 스냅샷 |
| `POST /api/robot/command` | FE → BE (→ 2호기) | ✅ 완료 (stub) | `robot.py` | 수동으로 로봇에게 직접 행동 명령 하달 |
| `POST /api/robot/action-confirm` | FE → BE (→ 2호기) | ✅ 완료 (stub) | `robot.py` | 로봇 자율 행동 전 승인/취소 선택 |
| `GET/POST /api/robot/mode` | FE → BE (→ 2호기) | ✅ 완료 | `robot.py` | 로봇의 현재 모드(idle, focus 등) 조회 및 변경 |
| `GET /api/history` | FE → BE | 🔧 파라미터 필요 | `history.py` | 로봇의 과거 행동/자세 이력 목록 조회 |
| `GET /api/history/summary` | FE → BE | ✅ 완료 | `history.py` | 동작 성공/실패 통계 요약 |
| `GET /api/history/export` | FE → BE | ✅ 완료 | `history.py` | 동작 이력을 CSV 파일로 내보내기 |
| `GET /api/brain/status` | FE → BE | ✅ 완료 | `brain.py` (신규) | 현재 활성화된 AI 두뇌 상태 (local/cloud) 조회 |
| `POST /api/brain/switch` | FE → BE | ✅ 완료 | `brain.py` (신규) | 로컬 ↔ 클라우드 AI 엔진 전환 |
| `GET /api/vision/grasp-hint/{id}` | 2호기 → BE | 🚧 미구현 | `vision.py` (신규) | 물체를 잡기 위한 로봇팔의 접근 방향 및 그리퍼 너비 제공 |
| `GET/POST /api/objects/{id}/positions` | FE → BE | ✅ 완료 | `objects.py` | 물체별/모드별 목표 위치(Home) 수동 등록 및 조회 |
| `POST /api/objects/capture/{mode}` | FE/음성 → BE | ✅ 완료 | `objects.py` (신규) | 비전 기반 교시: 현재 인식된 모든 물체의 위치를 해당 모드로 자동 저장 |
| `GET /api/vision/stream/{id}` | 1호기/2호기 → BE → FE | ✅ 완료 | `vision.py` | MJPEG 4채널 실시간 스트리밍 (top/front/arm-left/arm-right) |
| `POST /api/posture/update` | 1호기 → BE | 🚧 미구현 | `posture.py` (신규) | 1호기가 매 프레임별 자세 판단 데이터 푸시 |
| `GET /api/posture/current` | FE → BE | 🚧 미구현 | `posture.py` (신규) | 현재 사용자의 최신 자세 스냅샷 조회 |
| `GET /api/history/posture` | FE → BE | 🚧 미구현 | `history.py` (수정) | 시간대별 자세 이력 조회 (N분 단위 집계) |
| `GET /api/history/posture/summary` | FE → BE | 🚧 미구현 | `history.py` (수정) | 일별 자세 요약 조회 (비율, 감지 횟수 등) |
| `WS /ws` | BE → FE | ✅ 완료 | `ws.py` | 실시간 인식 결과(비전, 관절 등)를 FE로 뿌려주는 파이프라인 |

---

## 2. WebSocket 메시지 타입 정리

> **📢 업데이트 (26.04.27)**: 아래 WebSocket 타입 명세 및 상세 필드(`target_object`, `tts_text` 등)는 이제 모두 [api_contract.md](./api_contract.md)의 **부록 섹션**으로 공식 통합되었습니다. 개발 시 `api_contract.md`를 최우선으로 참고해주세요.

### BE → FE (`WS /ws` 단일 엔드포인트)

> FE는 `ws://BE_HOST:8000/ws` 하나에 연결 후, `type` 필드로 메시지를 구분한다.

```json
{
  "type": "메시지_타입",
  "timestamp": "2026-04-24T10:30:01.123Z",
  "data": { ... }
}
```

| `type` | 데이터 출처 | 용도 |
|---|---|---|
| `joint_state` | 2호기 | 관절 각도 실시간 전송 (20Hz, 디지털 트윈) |
| `task_status` | 2호기 | 태스크 진행률 업데이트 |
| `task_queue_update` | 2호기 | 전체 태스크 큐 상태 |
| `action_pending` | 2호기 | 자율 행동 3초 유예 알림 (FE 승인/취소 버튼 표시용) |
| `perception` | 1호기 → 2호기 → BE | YOLO 감지 물체 목록 + 3D 좌표 (5fps) |
| `e_stop` | 1호기 KWS → 2호기 → BE | 긴급 정지 이벤트 (FE 화면 빨간 알림용) |
| `heartbeat` | BE | 연결 생존 확인 (FE 연결 상태 표시용) |
| `posture` | 1호기 → BE | 자세 판정 결과 실시간 전송 (거북목 경고 표시용) |

---

### 1호기 → 2호기 (직접 통신, BE 미경유)

> `ws://2호기_HOST:포트`에 1호기가 클라이언트로 접속하여 전송.

| `type` | 용도 |
|---|---|
| `stt_command` | 음성 → 텍스트 변환 결과 |
| `perception` | YOLO 감지 물체 목록 + 3D 좌표 스냅샷 |
| `proximity_alert` | 사람 접근 거리별 알림 |
| `trigger` | 거북목 / 졸음 / 자리비움 감지 |
| `e_stop` | "멈춰" 키워드 감지 시 즉달 |
| `e_stop_resume` | "복귀해" 키워드 감지 시 전송 |
| `scan_result` | 2호기 탐색 요청에 대한 스캔 응답 |
