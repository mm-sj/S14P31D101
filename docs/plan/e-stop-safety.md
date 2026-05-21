---
type: plan
status: 대기
owner: "—"
created: 2026-05-10
updated: 2026-05-10
verified: 2026-05-10
parent: ROADMAP
---

# E-STOP polling 정확도

## 목표

E-STOP file watch + process kill 만으론 모터 즉시 정지가 보장 안 됨. 제어 루프 내부 안전장치를 추가해 모터 hold/torque-disable이 즉시 발동되도록.

## 배경 — codex 진단 (2026-05-10)

- `32_run_policy.sh:892-906`: ESTOP file polling `sleep 0.2` + `wait $CMD_PID`
- 200ms 폴링 + 스케줄링 지연 동안 policy가 모터 action 계속 보낼 수 있음
- `kill`은 프로세스 종료 요청 — 모터 hold/stop 명령이 아님
- `record_with_safety.py`는 disconnect 시 torque 유지 패치 적용 → kill 이후에도 마지막 goal로 이동 또는 torque 유지 가능
- **shell polling은 보조 안전장치에 불과. 하드웨어 E-STOP이 최종 안전장치여야 함**

## 작업 step (TBD — 합의 후 상세화)

- [ ] 제어 루프 내부에서 매 step 직전 ESTOP 파일 확인
- [ ] ESTOP 감지 시 즉시 hold / torque-disable / stop 명령
- [ ] 하드웨어 E-STOP 버튼 추가 검토 (현재는 ESP32 터치패널만)
- [ ] 시연 환경에서 latency 측정 (ESTOP 신호 → 모터 정지)

## 합의 필요 사항

- 담당자
- 하드웨어 E-STOP 버튼 추가 여부 / 위치
- 시연 일정 대비 우선순위

## 관련 코드

- `32_run_policy.sh:892-906` (현재 polling)
- `embedded/scripts/lerobot/runtime/record_with_safety.py` (disconnect 시 torque 유지 패치)
- `embedded/lcd/serial_bridge.py` (ESP32 터치패널 인터페이스)

## 리뷰 이력

- 2026-05-10 codex review (docs 구조): act-startup-x에서 분리 권고로 신규 plan 생성. "안전 작업이므로 별도 plan에서 다뤄야 함."
