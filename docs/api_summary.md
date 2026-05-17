# Jabis API 구현 현황 요약

> **최종 수정**: 2026.04.29 (코드 일치성 재검증: 2026.05.14)
> **작성자**: 박소연 (통신/통합 담당)
> **원본 계약 문서**: [api_contract.md](./api_contract.md)

---

## 1. API 구현 현황 (코드 검증 후 갱신)

> 표시: ✅ 구현됨 / ⚠️ 미구현 (계약 잔재) / 🔧 stub / 📁 신규 추가

| 엔드포인트 | 흐름 (방향) | 상태 | 파일 | 용도 |
|---|---|---|---|---|
| `GET /api/robot/health` | FE → BE | ✅ | `robot.py:24` | jetson_bridge WS 연결 상태 |
| `GET /api/robot/state` | FE → BE | ✅ | `robot.py:36` | state_manager 인메모리 스냅샷 |
| `POST /api/robot/command` | FE/음성 → BE (→ 2호기 WS) | ✅ | `robot.py:62` | 액션 명령 (mode_switch, e_stop, save_mode, pick_and_place 등) |
| `POST /api/robot/action-confirm` | FE → BE | ✅ | `robot.py:174` | 자율 액션 승인/취소 |
| `POST /api/robot/e-stop` | FE → BE (→ 2호기/1호기/FE 동시) | ✅ | `robot.py:223` + `e_stop.py` | 긴급 정지 |
| `POST /api/robot/e-stop/resume` | FE → BE | ✅ | `robot.py:245` + `e_stop.py` | 긴급 정지 해제 |
| `GET /api/robot/mode` | FE → BE | ✅ | `robot.py:292` | `_current_mode` 캐시 반환 |
| `POST /api/robot/mode` | FE/LCD → BE (→ 2호기) | ✅ | `robot.py:301` | 모드 전환 (focus session reset, e_stop 차단 포함) |
| `POST /api/robot/task/control` | FE → BE | ⚠️ 미구현 | — | 계약 잔재 |
| `GET /api/vision/stream/{camera_id}` | BE → FE | ✅ | `vision.py:70` | MJPEG 스트림 (top/front/arm-left/arm-right) |
| `POST /api/vision/upload/{camera_id}` | 1호기/2호기 → BE | ✅ | `vision.py:84` | JPEG 업로드 (vision_to_server, top_yolo_runner, wrist_to_server) |
| `GET /api/vision/perception` | FE/1호기 → BE | ✅ | `vision.py:110` | 1호기 YOLO 최신 결과 (LATEST_PERCEPTION 메모리 캐시) |
| `GET /api/vision/grasp-hint/{id}` | — | ⚠️ 미구현 | — | ACT 가 학습 시점에 처리 |
| `GET /api/objects` | FE → BE | ✅ | `objects.py:9` | 등록 물체 목록 |
| `POST /api/objects` | FE → BE | ✅ | `objects.py:15` | 물체 수동 등록 (ObjectRegisterPopup) |
| `PUT /api/objects/{id}` | FE → BE | ✅ | `objects.py:24` | 물체 플래그 수정 |
| `DELETE /api/objects/{id}` | FE → BE | ✅ | `objects.py:38` | 물체 삭제 |
| `POST /api/objects/capture/{mode}` | FE/음성 → BE | ✅ | `objects.py:92` | 비전 교시: 현재 perception 의 모든 물체를 mode 별 home 으로 저장 |
| `POST /api/objects/register/*` | — | ⚠️ 미구현 | — | 별도 등록 세션 없음. `POST /api/objects` 단일 호출로 처리 |
| `GET /api/posture/current` | FE → BE | ✅ | `posture.py:111` | 최신 자세 스냅샷 |
| `POST /api/posture/update` | 1호기 → BE | ✅ | `posture.py:41` | 1호기 vision_to_server 가 push (focus 모드만) |
| `GET /api/history` | FE → BE | ✅ | `history.py:14` | 동작 이력 조회 |
| `GET /api/history/summary` | FE → BE | ✅ | `history.py:28` | 동작 성공/실패 요약 |
| `GET /api/history/export` | FE → BE | ✅ | `history.py:58` | CSV 내보내기 |
| `GET /api/history/posture` | FE → BE | ✅ | `history.py:84` | 시간대별 자세 이력 |
| `GET /api/history/posture/summary` | FE → BE | ✅ | `history.py:132` | 일별 자세 요약 |
| `GET /api/brain/status` | FE → BE | ✅ | `brain.py:10` | 현재 활성 LLM 두뇌 |
| `POST /api/brain/switch` | FE → BE | ✅ | `brain.py:15` | LLM 엔진 전환 |
| `POST /api/system/event` | 1호기 → BE | ✅ | `system.py:51` | 1호기 일회성 이벤트 (wake/STT/E-Stop 등) |
| `POST /api/system/heartbeat/{device_id}` | 1호기 → BE | ✅ | `system.py:70` | LCD/Audio liveness ping (2초 주기) |
| `POST /api/reason` | (FE 미호출, dead?) | ⚠️ 잔재 | `reason.py:8` | LLM 추론 proxy. 1호기 가 직접 `2호기:11434/api/chat` 호출하므로 BE 경유 안 함 |
| `WS /ws` | BE ↔ FE | ✅ | `ws.py:98` | 실시간 상태 broadcast 채널 |
| `WS /ws/device` | BE ↔ 1호기 | ✅ | `ws.py:137` | E-Stop / 디바이스 이벤트 (BeWsClient) |
| `POST /api/no-go-zones` | — | ⚠️ 미구현 | — | 계약 잔재 |
| `GET/POST/PUT /api/settings/*` | — | ⚠️ 미구현 | — | 파일 기반 운영 (host.local.env, posture_thresholds.yaml 등) |

추가:
- 1호기 → 2호기 WS `ws://J2:9000/ws` 직접 통신 (BE 미경유). 페이로드 type: `perception`, `stt_command`, `e_stop`, `e_stop_resume`, `heartbeat`. 코드: `embedded/network/ws_publisher.py`, `embedded/network/client.py`.
- 1호기 → 2호기 HTTP `:9000/gpu/acquire`, `/gpu/release` — LLM 호출 전후 GPU 시분할. 코드: `embedded/gpu/client.py`.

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

| `type` | 데이터 출처 | 용도 | 상태 |
|---|---|---|---|
| `joint_state` | 2호기 policy_daemon | 양팔 관절 각도 20Hz | ✅ |
| `task_status` | 2호기 server.py | executing/complete/failed 진행 상태 | ✅ |
| `action_pending` | BE `/api/robot/command` | 자율 액션 3초 유예 알림 | ✅ |
| `perception` | 1호기 → 2호기 → BE | YOLO 감지 + 3D 좌표 (5fps), posture 포함 | ✅ |
| `e_stop` / `e_stop_resume` | FE 버튼 / 음성 / LCD 어느 경로든 | 긴급 정지 전파 | ✅ |
| `mode_change` | BE `/api/robot/mode` | 모드 전환 알림 | ✅ |
| `notification` | BE outbound/dashboard | 토스트/모달 메시지 | ✅ |
| `log` | BE outbound/dashboard, system_heartbeat | 시스템 로그 | ✅ |
| `posture` | 1호기 → BE `/api/posture/update` → FE | 자세 판정 결과 (focus 모드만) | ✅ |
| `drowsiness` | 1호기 → BE | 졸음 감지 결과 | ✅ |
| `session_stats` | BE (focus 모드 진입 시) | 거북목/졸음 카운트 reset 알림 | ✅ |
| `heartbeat` | BE ↔ 2호기 | 5초 주기 watchdog 회피 (BE → 2호기 방향, FE 노출 X) | ✅ |
| `task_queue_update` | (계획) | ⚠️ 미구현 — 단일 task_status 로 대체 |
| `proximity_alert` | (계획) | ⚠️ 미구현 — perception 안에 안 들어감 |
| `trigger` | (계획) | ⚠️ 미구현 — posture 안에 통합 |
| `scan_result` | (계획) | ⚠️ 미구현 |

---

### 1호기 → 2호기 (직접 통신, BE 미경유)

> `ws://J2:9000/ws` 에 1호기 (vision_to_server, top_yolo_runner, ws_publisher) 가 각각 WS client 로 접속.

| `type` | 출처 (1호기 측 코드) | 용도 | 상태 |
|---|---|---|---|
| `perception` | vision_to_server (posture 포함), top_yolo_runner (YOLO) | YOLO 감지 + posture 통합 메시지 | ✅ |
| `stt_command` | ws_publisher.send_stt_command | STT 텍스트 전달 | ✅ |
| `e_stop` | ws_publisher.send_estop (음성/LCD 터치) | 긴급 정지 | ✅ |
| `e_stop_resume` | ws_publisher.send_estop_resume | 복귀 | ✅ |
| `heartbeat` | (BE jetson_bridge 가 보냄 — 1호기 아님) | 5초 watchdog | ✅ |
| `proximity_alert` | — | ⚠️ 미구현 |
| `trigger` | — | ⚠️ 미구현 — perception.posture 로 통합 |
| `scan_result` | — | ⚠️ 미구현 |

### 1호기 → 2호기 (HTTP — GPU 시분할)

| 엔드포인트 | 출처 | 용도 |
|------------|------|------|
| `POST :9000/gpu/acquire` | `embedded/gpu/client.py` (OllamaReasoner) | LLM 추론 전 ACT pause |
| `POST :9000/gpu/release` | 동일 | LLM 추론 후 ACT resume |
| `POST :11434/api/chat` | `embedded/llm/reason.py` | Ollama LLM 추론 (2호기 호스팅) |
