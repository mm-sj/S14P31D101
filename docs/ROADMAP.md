---
type: roadmap
status: active
created: 2026-05-10
updated: 2026-05-10
verified: 2026-05-10
owner: KGH
---

# Jabis 작업 로드맵

> AI/팀원이 이 문서 하나만 읽어도 현재 결정·진행·이력을 파악할 수 있어야 함.

---

## 1. 단일 진입점 + 권위 순서

이 ROADMAP가 작업 의사결정의 SSOT (Single Source of Truth). 다른 docs와 충돌하면 이 문서가 우선.

**권위 순서** (충돌 시 위가 이김):
1. **코드 자체** — `git grep`/`git log` 결과
2. **이 ROADMAP** — 결정 이력 표 (§9)
3. **`architecture.md`** — 시스템 구성 (정정 후)
4. **그 외 docs** — stale 가능성 항상 의심

**AI 인용 룰**: docs를 인용하기 전에 §9 결정 이력의 가장 최근 날짜 확인. 그 후 코드 변경이 있으면 docs 신뢰도 ↓ → 코드/git 직접 확인.

**메타데이터 규약**: 모든 plan 문서 헤더는 YAML frontmatter (`type`, `status`, `owner`, `created`, `updated`, `verified`, `parent`, 옵션: `next`/`prev`). ROADMAP는 최상위라 `parent` 면제. 변경자(`owner`)는 git log/blame이 권위 — 문서엔 이니셜(`KGH`) 또는 미정 시 `"—"`.

---

## 2. 큰 방향 (2026-05-10 KGH)

| 영역 | 결정 |
|------|------|
| ACT 발동 단축 | X→Y staged. 보수적(X) → daemon(Y) |
| docs 정리 | architecture.md 정정 + "미구현/로드맵" 분리 + outdated 표기 정정 |
| 운영 규칙 | 큰 변경 PR마다 코덱스 리뷰 |

---

## 3. 진행 단계

상태: `진행중` / `대기` / `완료` / `보류` / `취소`. 🔴 = `verified` 30일 초과 (stale 의심 → 검증 후 갱신).

| # | 작업 | 상태 | 담당 | verified | 상세 |
|---|------|------|------|----------|------|
| 1 | docs 구조 + 정정 | 진행중 | KGH | 2026-05-10 | [`plan/docs-cleanup.md`](./plan/docs-cleanup.md) |
| 2 | 32번 timestamp 로그 + 실측 | 대기 | KGH | 2026-05-10 | [`plan/act-startup-x.md`](./plan/act-startup-x.md) |
| 3 | X 보수적 단축 본 작업 | 대기 | KGH + sender owner | 2026-05-10 | [`plan/act-startup-x.md`](./plan/act-startup-x.md) |
| 4 | E-STOP polling 정확도 | 대기 | TBD | 2026-05-10 | [`plan/e-stop-safety.md`](./plan/e-stop-safety.md) |
| 5 | Y policy_daemon (mode sequence 한정 구현) | 구현완료(부분) | parksoyeon | 2026-05-10 | [`plan/policy-daemon-y.md`](./plan/policy-daemon-y.md) |

---

## 4. 운영 규칙

- 변경 시 해당 plan의 `updated:` 갱신. 큰 변경엔 `verified:`도.
- 큰 결정 변경은 §9 결정 이력에 새 row 추가. **기존 row 삭제 X (append-only)**.
- 큰 코드 변경(PR 단위)은 코덱스 리뷰 후 commit. 결과는 plan의 "리뷰 이력" 절에.
- `verified` 30일 초과 plan은 stale 의심 → 다음 작업 시 코드 검증 후 갱신.
- 대화 자체는 코덱스에 보내지 않음 — 정제된 plan/docs만 리뷰.

---

## 5. 토폴로지 한 줄 요약

자세한 건 [`architecture.md`](./architecture.md).

- **1호기** (`192.168.10.1`): D405 전면, ESP32 터치패널, Jabra 스피커/마이크
- **2호기** (`192.168.10.2`): D456 상단, SO-ARM101 L/R + 손목캠 2대, Ollama, BE, FE
- LAN 직결, 외부 IP `192.168.100.230`
- 포트: BE 8000, Robot WS 9000, FE 5173, Ollama 11434

---

## 6. 알려진 docs 불일치

세부 체크리스트는 [`plan/docs-cleanup.md`](./plan/docs-cleanup.md) (canonical). 이 절은 요약·진입점.

`README.md`, `architecture.md`, `scenario_flow.md`, `DeskMate_*.md`, `api_contract.md`, `api_summary.md`에 outdated 항목 있음.

---

## 7. 핵심 미해결 이슈

| 이슈 | 영향 | 해결 위치 |
|------|------|----------|
| ACT 발동 ~30s | 시연 UX | X (act-startup-x) |
| sender ↔ lerobot IPC 부재 | race condition | X Step 3 |
| ACT 시작 시 카메라 startup gap | FE 화면 끊김 | Y `commit 749027c`로 mode sequence는 idle 5fps 송출 — top/wrist_left만. **arm-right gap 잔존** (`run_master.py:56`). 일반 action path는 X 적용 |
| ACT 실행 중 mid-stream | frame mirror patch (`record_with_safety.py:524-594`)로 이미 완화 | (정상) |
| GpuArbiter ActRuntime 미주입 | YOLO + policy 동시 GPU 점유 가능 | `server.py:175-177` TODO. policy-daemon-y.md 잔여 |
| E-STOP polling 200ms 지연 | 모터 즉시 정지 보장 X | [`plan/e-stop-safety.md`](./plan/e-stop-safety.md) |

---

## 8. 협업 메모

- AI에게 작업 위임할 때 ROADMAP + 해당 plan을 컨텍스트로 주면 헷갈림 방지.
- 결정이 바뀌면: §9 결정 이력 → 영향 받는 plan의 frontmatter `updated` → 본문 순으로 동기화.

---

## 9. 결정 이력 (append-only)

| 날짜 | 변경자 | 결정 | 근거 |
|------|------|------|------|
| 2026-05-10 | KGH | ACT 발동 단축은 X→Y staged | codex fact-check: `policy_daemon.py` 미구현 → Y는 신규 설계 작업 |
| 2026-05-10 | KGH | architecture.md "미구현/로드맵" 섹션 분리 | 현재 구현 ↔ 미래 설계 혼재로 AI 헷갈림 |
| 2026-05-10 | KGH | ROADMAP + plan/ 단일 진입점 도입 | docs entropy 대응 |
| 2026-05-10 | KGH | 권위 순서 + last-verified + stale 30일 룰 | 진입점 신뢰성 강화 |
| 2026-05-10 | KGH | YAML frontmatter 메타 표준 | 토큰 효율 + 도구 친화적. git blame이 권위 |
| 2026-05-10 | KGH | 큰 변경 PR마다 코덱스 리뷰 (대화 자체는 X) | 사용자 합의 |
| 2026-05-10 | KGH | Y policy_daemon은 outing mode 기본 경로로 구현 완료(부분). X는 32번 보조 경로 안정화로 축소 | daemon socket 경로는 server.py mode sequence에서 사용됨. 일반 action 및 daemon-off는 32_run_policy.sh 유지. ActRuntime 미주입·arm-right stream gap은 후속 과제 |
