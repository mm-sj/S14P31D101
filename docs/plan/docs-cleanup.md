---
type: plan
status: 진행중
owner: KGH
created: 2026-05-10
updated: 2026-05-10
verified: 2026-05-10
parent: ROADMAP
---

# docs 정리

## 목표

docs를 현재 코드 상태와 일치시키기. AI/팀원이 docs를 읽고 헷갈리지 않게.

## 배경 — codex fact-check (2026-05-10)

- `architecture.md`의 D405/D456 매핑·포트·엔드포인트는 대체로 일치
- **그러나** `policy_daemon.py` / `/tmp/policy_daemon.sock` / `POLICY_DAEMON` env는 **코드 0건** (미구현)
- `architecture.md:74` `vision/` 설명이 "D456 처리"만 적혀 D405 posture 코드와 안 맞음
- `README.md`/`scenario_flow.md`/`DeskMate_*.md`: D456 1호기 표기 (outdated)
- `api_contract.md:563-567` legacy `/api/camera/*` 조항 (코드 라우터 없음 — 공개 API 혼란 가능)
- `api_summary.md:39-42` posture를 "미구현"으로 표기 (실제 `posture.py:28-74` + `history.py`에 구현됨)
- `BACKEND_HOST` 기본값 혼재: LCD `192.168.10.2` (`embedded/main.py:174`), coordinator/WS/vision `192.168.100.230` (`coordinator.py:223`, `ws_publisher.py:40`, `vision_to_server.py:28`)
- `GpuArbiter`는 현재 `ActRuntime` 주입 없이 생성됨 (`embedded/network/server.py:134-137`) — architecture.md에 명시할지 검토

## 작업 step

### 우선

- [ ] `architecture.md`에 **"## 9. 미구현 / 로드맵"** 섹션 추가
  - `policy_daemon.py` (계획)
  - `/tmp/policy_daemon.sock` (계획)
  - `POLICY_DAEMON` env (계획)
  - `GpuArbiter`에 `ActRuntime` 주입 (계획)
- [ ] `architecture.md` 4·5·7절 본문에서 위 항목 제거 또는 "9절 참조"
- [ ] `architecture.md:74` `vision/` 설명에 D405 posture 추가
- [ ] `architecture.md` 7절 `BACKEND_HOST` 기본값 혼재 명시 (LCD vs 그 외)
- [ ] `architecture.md` 6절 `/api/vision/upload/{camera_id}` (path param) 형식으로 정정
- [ ] `README.md` D456 표기 정정 (D456 = 2호기 top, D405 = 1호기 front)
- [ ] codex로 정정 결과 리뷰

### 후속

- [ ] `scenario_flow.md` D456 표기 정정
- [ ] `DeskMate_로컬_개발_및_SSH_가이드.md` D456 + IP 표기 정정
- [ ] `api_contract.md` legacy `/api/camera/*` 조항 정리 (우선순위: 중간 — 공개 API 혼란)
- [ ] `api_summary.md` posture 상태 정정

## 리뷰 이력

- 2026-05-10 codex fact-check (architecture.md): 추천 = "(c) 일부 수정 + README 정정". 미구현 항목은 제거가 아니라 "미구현/로드맵" 섹션 분리.
- 2026-05-10 codex review (docs 구조): `architecture.md:74` D405 누락 발견, GpuArbiter ActRuntime 미주입 사실 추가, legacy `/api/camera/*` 우선순위 중간으로 상향.
