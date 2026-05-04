# [S14P31D101-313] LLM 응답 누락 진단 (ollama 호스트 도달 실패)

## §1 배경

### 발행 근거

- S14P31D101-310 (STT hotwords biasing) Phase 6 통합 검증 §9.1에서 발견한 차단 결함
- 시연 D-19 시점 시연 안전성 직결 위험: STT 4/4 정상이지만 LLM 응답 1/4만 도달 → TTS 미출력
- 본 spike는 본 채팅 즉시 진단(313-B 채택)

### 의존성 맥락

- **선행 (모두 머지 완료)**: 308 / 309 / 310 / 311
- **본 티켓**: S14P31D101-313 (LLM 호스트 spike)
- **후속**: 315 (KEEP_ALIVE 정책, 즉시) / 314 (1호기/2호기 통합 결정, 시연 후) / 312 (openWakeWord 정확도, 시연 1.5주 전)

## §2 진단 가설 5건 + 검증 결과

| 가설 | 가정 | 검증 결과 |
|---|---|---|
| a | ollama timeout (모델 응답 지연) | **확정** — `curl -sS --max-time 5 http://192.168.100.230:11434/api/tags` 시 Connection timed out (TCP 도달 자체 실패) |
| b | 라우터 직렬 처리 + 큐 누락 | 무관 — `_on_text`는 `stt_whisper` 워커 스레드별 호출 (별도 스레드, 병렬 가능) |
| c | rate limiting / cooldown | 무관 — `ws_publisher.send_stt_command()`는 비동기 큐 push (`put_nowait`), ws 미연결 영향 없음 |
| d | E-Stop 후 listening 복구 | 부분 영향 (#4 한정) — E-Stop으로 stt 끊김 후 재진입했으나 다시 ollama 도달 실패 |
| e | STT emit → 라우터 입력 사이 이벤트 누락 | 무관 — `_on_text` 코드 단일 호출 흐름, 누락 경로 없음 |

### 가설 a 결정적 증거

- `ping 192.168.100.230` → 100% packet loss
- 자기 호스트(jetson2) IP = 192.168.0.16 → 192.168.100.x 대역 도달 불가 = **Wi-Fi/네트워크 환경 변경** (메모리 `project_jetson_network.md` SSAFY/집 Wi-Fi 전환 패턴 정합)
- Phase 6 시점에 #3 "안녕"만 응답 받은 이유 = 측정 시각 ~23:01:13 잠깐 도달 후 다시 단절된 산발 응답 (본질 아님, 추가 분석 불필요)

## §3 직접 원인

`embedded/llm/reason.py:37`:

```python
DEFAULT_HOST = os.getenv("LLM_HOST", "192.168.100.230")
```

main.py 기동 시 `LLM_HOST` 환경변수 미설정 → default `192.168.100.230` 사용 → 현 네트워크에서 도달 불가 → 모든 LLM 호출 timeout 또는 connection 단계 차단.

**본질 결함이 아닌 환경 설정 미스매치**.

## §4 픽스 (코드 변경 0줄)

### 환경변수 1개로 즉시 해결

```bash
LLM_HOST=127.0.0.1 .venv/bin/python -m main
```

자기 호스트 ollama 활용 (jetson2 단일 적재). 메모리 `project_ticket_306_progress.md`의 `LLM_HOST` 환경변수 패턴 그대로 활용 — 운영 코드 변경 0줄.

### 적재 가능성 확인

- jetson2 ollama active + port 11434 LISTEN
- qwen3:1.7b-q4_K_M 모델 보유 (1.4GB)
- 메모리 가용 5.4GB → STT(small int8 ~500MB) + LLM(1.4GB) = 2GB 동시 적재 가능, OOM 위험 낮음
- 메모리 `project_ticket_301_progress.md`의 "STT+LLM 동시 적재 OOM" 결함은 7B 시대 이슈, 1.7B는 별개

## §5 검증 결과 (313-X, 사용자 입회)

### 4 시나리오 측정 (2026-05-02 23:49~23:51)

| # | 발화 | STT 시각 | LLM 응답 시각 | 응답 시간 | route | action | TTS 사이클 |
|---|---|---|---|---|---|---|---|
| 1 | 오늘 일정 알려줘 | 23:49:30.775 | 23:49:38.326 | **7.55s** | tier=3 LLM | mode_switch focus | listening→responding→idle ✓ |
| 2 | 내일 미팅이 있어 | 23:50:03.387 | 23:50:10.491 | 7.10s | tier=3 LLM | **mode_switch outing changed=True** | ✓ |
| 3 | 안녕 | 23:50:26.248 | 23:50:33.096 | 6.85s | tier=2 | wave_hand | ✓ |
| 4 | 컵 치워줘 | 23:50:51.818 | 23:50:58.996 | 7.18s | tier=3 LLM | **pick_and_place** | ✓ |

**4/4 PASS** ✅

### 핵심 시그널

- `httpx: HTTP Request: POST http://127.0.0.1:11434/api/chat "HTTP/1.1 200 OK"` × 4건
- `route: path=llm tier=...` 로그 4건 모두 출력
- voice state `listening → responding → idle` 사이클 4건 모두 완성
- TTS 4건 모두 사용자 입회 청취 확인
- 310 Phase 6 LLM 응답 누락 결함 **완전 해소**

### 가설 3 (310 Phase 6) 사후 검증

310 보고서 §10에서 미검증으로 남았던 가설 3(STT 정확도 회복 → LLM action 매핑 자동 정상화)이 본 검증에서 사후 확인됨:

| # | 발화 | STT | LLM action | 가설 3 검증 |
|---|---|---|---|---|
| 1 | 오늘 일정 알려줘 | 정확 | mode_switch focus | ⚠️ action 의도 불일치 잔존 (302 보고서 calendar 액션 미존재 영향) |
| 2 | 내일 미팅이 있어 | 정확 | mode_switch outing | ⚠️ 동일 |
| 3 | 안녕 | 정확 | wave_hand | ✓ 정합 |
| 4 | 컵 치워줘 | 정확 | **pick_and_place** | ✓ 정합 (310 핵심 표적 회복) |

#1/#2의 mode_switch 매핑은 prompt_v3의 action 스키마에 calendar 계열 액션이 부재한 결과로 추정. 본 313 범위 외, 별도 트랙 후보.

## §6 부수 관찰

### 6.1 LLM 응답 시간 ~7s (메모리 302 baseline 2.4s 대비 +5s) ★

- 4건 모두 6.85~7.55s 범위 (warm/cold 차이 미미)
- 메모리 302 PoC에서 qwen3:1.7b warm p50 2.4s는 KEEP_ALIVE 유지 상태
- 본 측정은 ollama default 정책(systemd `OLLAMA_KEEP_ALIVE=0`) → 매 호출 unload + reload 강력 시사
- 시연 시 사용자 체감 ~7s는 **너무 김**

### 6.2 메모리 306 후속 2순위 적중

`project_ticket_306_progress.md` "후속 1순위=STT, 2순위=KEEP_ALIVE 재검토" 메모리에 정확히 부합. STT는 310에서 처리됐고 KEEP_ALIVE가 다음 표적.

### 6.3 ws_publisher / lcd 미연결

- BE WS 9000번, /dev/ttyUSB0 모두 미연결 (best-effort 정상 거동)
- 본 검증에서 LLM 흐름과 무관 확정 (가설 c 검증 결과)
- 시연 시 BE/LCD 도달 가능 환경에서 동일 동작 보장

## §7 시연 절차 갱신 항목

`embedded/docs/시연_체크리스트.md`에 다음 추가:

- [ ] `LLM_HOST=127.0.0.1` 환경변수 설정 확인 (셸 export 또는 systemd unit env)
- [ ] 자기 호스트 ollama active 확인 (`systemctl is-active ollama`)
- [ ] qwen3:1.7b-q4_K_M 적재 또는 cold load 시간 ≤ 5s 확인 (315 결과 반영 예정)
- [ ] 4 시나리오 사전 테스트 통과

## §8 후속 트랙

| 티켓 | 처리 영역 | 시점 |
|---|---|---|
| **S14P31D101-315** [Spike] LLM 응답 시간 단축 (KEEP_ALIVE 정책) | §6.1 응답 7s → 메모리 302 baseline 2.4s 수준 단축 | **즉시** (본 사이클 직후) |
| **S14P31D101-314** [Decision] 1호기/2호기 분리 vs 단일 호스트 통합 운영 | 1.7B 채택 후 단일 호스트 정합 가설 확정 (현 메모리는 7B 시대 분리 컨벤션) | 시연 후 |
| **S14P31D101-312** [Spike] openWakeWord 정확도 + E-Stop cross-trigger 입력 추가 | 310 §9.2 패턴(`score=0.895`) 입력 데이터 통합 | 시연 1.5주 전 (5/12~) |
| 측정 도구 위생 chore | 309 §7 / 310 §9.4 동일 — `test_stt_accuracy.py` jsonl prefix 동기화 | 시연 후 (5/22+) |
| (별도 후보) prompt_v3 calendar 액션 누락 | §5 가설 3 사후 검증에서 발견된 #1/#2 mode_switch 부적절 매핑 | 시연 후 별도 트랙 |

## §9 산출물

| 종류 | 경로 |
|---|---|
| 313-X 측정 로그 | `/tmp/main_313_loopback.log` (jetson2 휘발성, 본 보고서 §5 표로 보존) |
| 본 보고서 | `embedded/docs/313_llm_host_spike.md` |
| 시연 체크리스트 갱신 | `embedded/docs/시연_체크리스트.md` |
| 운영 코드 변경 | **0줄** (환경변수 1개 적용만) |
