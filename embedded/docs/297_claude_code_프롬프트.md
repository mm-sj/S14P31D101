# Claude Code 작업 지시 — S14P31D101-297

## 작업 컨텍스트

DeskMate 프로젝트 임베디드 트랙. Jetson Orin Nano 8GB에서 Qwen 2.5-7B Q4_K_M LLM의 운영 마진을 확보하는 작업이다. Gemma 4 E4B POC가 정확도 56.7% / manipulation 0%로 기각된 후속으로, LLM은 Jetson 로컬 유지를 전제로 5개 경로를 순차/병행 검증한다.

## Jira / 브랜치

- Jira: S14P31D101-297
- 브랜치: `S14P31D101-297-jetson-qwen-5`
- 작업 시작 전 브랜치 체크아웃 확인:

  ```bash
  git checkout S14P31D101-297-jetson-qwen-5
  ```

  미생성 시 `embedded/docs/Git_Branch_전략.md` 참조해서 생성.

## 첨부 / 참조 문서

다음 파일들을 Claude Code가 읽을 수 있도록 경로 확인:

1. `embedded/docs/297_OOM_마진확보_경로.md` — 본 작업 마스터 문서 (필수)
2. `embedded/docs/150_Gemma4_POC_결론.md` — 의사결정 맥락 (필수)
3. `embedded/docs/DeskMate_프로젝트_컨텍스트.md` — 시스템 전체 아키텍처 (필수)
4. (있다면) 138 워치독 구현 코드, 136 시분할 상태머신 구현 코드

## 작업 범위

마스터 문서(`297_OOM_마진확보_경로.md`)의 5개 경로 진행. 의사결정 흐름:

1. **경로 1 — KV 캐시 시나리오 검증** (최우선, 시연 전 필수)
2. **경로 4 — 데몬 슬림화** (무해 데몬 사전 진행)
3. 경로 1 결과에 따라 **경로 2 / 경로 3** 분기
4. **경로 5 — 시스템 거버넌스** (병행)

상세 작업 항목·합격 기준·산출물 위치는 모두 마스터 문서에 정의되어 있음. 본 프롬프트는 *경로 1 우선 작업 지시*만 포함.

## 경로 1 우선 작업 지시

### 목표

Qwen 2.5-7B Q4_K_M 운영 중 KV 캐시가 실제로 채워질 때의 피크 RAM, GR3D, KV 메모리를 측정. 시연 중 다단계 음성 명령 / 큰 perception JSON 입력 시 OOM 발생 가능성 사전 검증.

### 측정 시나리오

- (a) 짧은 프롬프트 반복 호출 100회 — KV 누적 패턴 확인
- (b) 긴 프롬프트 단일 호출 — CTX 4096 풀 채움 강제
- (c) prompt_v3 시스템 프롬프트 + perception JSON 객체 10개 이상 — 실사용 시나리오

### 측정 도구

- tegrastats 1초 간격 로깅 (백그라운드)
- Ollama API 응답의 `eval_count`, `prompt_eval_count` 기록
- 시나리오별 시작/종료 timestamp 기준 피크값 추출

### 합격 기준

- 피크 RAM < 6500MB
- KV 누적 시 베이스 대비 +500MB 이내
- 측정 중 OOM 0건

### 산출물 위치

- 측정 스크립트: `embedded/scripts/bench_kv_cache.py`
- 결과 보고서: `embedded/docs/297_경로1_KV캐시검증_결과.md`
- raw 측정 데이터: `embedded/results/kv_cache_bench_YYYYMMDD_HHMMSS.json`

### 결과 보고서 템플릿

`150_Gemma4_POC_결론.md`와 동일한 톤·구조 유지:

- Executive Summary
- 측정 방법
- 시나리오별 결과 (표)
- 통찰 (필드 복잡도 임계값 발견 같은 패턴 분석)
- 합격/경계/불합격 판정
- 다음 경로 진행 권고
- 재현성 (실험 환경, 코드 아티팩트, 실행 명령)

## 작업 원칙 (CLAUDE.md 준수)

- Plan mode로 시작. 측정 스크립트 설계를 `tasks/todo.md`에 먼저 작성
- 코드 작성 전 사용자에게 plan 검토 요청
- 측정값은 직접 검증. 합격 기준 충족 여부를 데이터로 증명
- "is_valid 통과"로 끝내지 말고 raw 측정값까지 들여다보는 2단계 검증 (POC §부록 B 교훈)
- 작업 완료 시 `tasks/lessons.md`에 패턴 기록

## 커밋 컨벤션

- 형식: `[S14P31D101-297] feat: 설명 #time Xh`
- 경로별 커밋 분리 권장 (예: `[S14P31D101-297] feat: 경로1 KV 캐시 측정 스크립트`)
- 커밋 메시지는 한국어 50자 이내
- 자세한 규칙: `embedded/docs/Git_Branch_전략.md`

## 컨텍스트 추가 정보

- 현재 baseline: SSH-only (VSCode Remote 미사용), KEEP_ALIVE=0, 시분할 상태머신 작동 중, 단계 ③ OOM 0건 검증 완료
- 138 워치독 임계값: 5900MB (현재 권장값, 본 측정 결과로 재조정 필요할 수 있음)
- 시연일: 2026-05-21, 본 작업 완료 목표: 5월 18일

## 첫 응답에서 해줘야 할 것

1. 첨부 문서 읽고 현재 상황 이해 확인 (1~2문장)
2. 브랜치 상태 확인 (`git branch --show-current`)
3. 경로 1 측정 스크립트 plan 제시 (`tasks/todo.md` 형식)
4. plan 승인 요청 후 대기

코드 작성은 plan 승인 후 시작.
