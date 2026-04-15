# 09. LLM 프롬프트 튜닝 벤치마크

## 2026-04-13 (맥 로컬, qwen2.5:7b Q4)

### 프롬프트 최적화 과정

| 단계 | 변경사항 | 응답시간 | 테스트 명령 | 결과 | 정확 |
|------|---------|---------|------------|------|------|
| v1 | action 이름만 나열 (4개) | 0.8초 | "물 줘" | tap_desk | X |
| v2 | action 10개 + 설명 + 예시 추가 | 0.9초 | "물 줘" | push | O |
| v3 | 응답 필드 6개 (여러줄 JSON) | 3.3초 | "컵 치워줘" | pick_and_place | O |
| v4 | 한줄 JSON 압축 | 2.7초 | "컵 치워줘" | pick_and_place | O |
| v5 | temperature:0.1, num_predict:100 | 1.8초 | "컵 치워줘" | pick_and_place | O |

### 개선 요약

- v1 → v2: action 설명 추가로 **정확도 개선** (오답 → 정답)
- v3 → v5: 응답 형식 압축 + 파라미터 최적화로 **응답시간 45% 단축** (3.3초 → 1.8초)

### 프롬프트 규칙 추가 과정

| 단계 | 추가 규칙 | 테스트 명령 | 변경 전 | 변경 후 | 정확 |
|------|----------|------------|--------|--------|------|
| v6 | 불명확 대상 되묻기 규칙 + 예시 | "그거 치워" | pick_and_place (추측) | speak_only "어떤 물체를 말씀하시는 건가요?" | O |
| v7 | tap_desk 사용 제한 + speak_only 확대 | "다리가 저려" | tap_desk (오답) | speak_only "스트레칭 해보시는 건 어떨까요?" | O |
| v7 | 자리비움 시 idle/speak_only 규칙 | "나 잠깐 나갔다 올게" | tap_desk (오답) | speak_only 응답으로 개선 예정 | - |
| v7 | tts_text 말투 예시 추가 | "다리가 저려" | "로봇은 물체를 처리하는 중이므로..." | "스트레칭 해보시는 건 어떨까요?" | O |

### 다양한 명령 테스트 (v7 기준)

| 명령 | 기대 action | 실제 응답 | 응답시간 | 정확 |
|------|------------|----------|---------|------|
| "키보드 수건 덮어줘" | towel_cover | towel_cover | 0.5초 | O |
| "물 줘" | push | push | 0.9초 | O |
| "핸드폰 충전해줘" | phone_mount | phone_mount | 0.6초 | O |
| "컵 치워줘" | pick_and_place | pick_and_place | 1.8초 | O |
| "오늘 날씨 어때?" | speak_only | speak_only | 1.3초 | O |
| "집중 좀 하고 싶은데" | mode_switch | mode_switch (집중 모드) | 2.8초 | O |
| "책상 위에 뭐 있어?" | speak_only | speak_only "컵과 펜이 있습니다" | 1.3초 | O |
| "손 흔들어봐" | wave | wave | 1.0초 | O |
| "그거 치워" | speak_only (되묻기) | speak_only "어떤 물체를 말씀하시는 건가요?" | 2.2초 | O |
| "배고파" | speak_only | speak_only | 1.0초 | O |
| "다리가 저려" | speak_only | speak_only "스트레칭 해보시는 건 어떨까요?" | 2.6초 | O |
| "펜 좀 이쪽으로 가져다줘" | pick_and_place | pick_and_place (obj_003, 펜) | 2.5초 | O |
| "야 자고 있었어?" | speak_only | speak_only "안녕히 주무셨나요?" | 2.1초 | O |
| "이따 회의인데 정리 좀 해줘" | mode_switch | mode_switch (정리 모드) | 1.6초 | O |

### 발견한 문제점 및 해결

| 문제 | 원인 | 해결 |
|------|------|------|
| action 설명 없으면 오답 (v1) | LLM이 action 의미를 모름 | 각 action에 설명 + 예시 추가 |
| 불명확 대상을 임의 선택 | 물체 1개일 때 자동 추론 | 되묻기 규칙 + 예시 추가 |
| tap_desk 남용 | 행동해야 한다고 과잉 판단 | tap_desk 사용 조건 제한 |
| tts_text 어색한 말투 | 7B 한국어 생성 한계 | 말투 예시를 프롬프트에 직접 포함 |
| 실시간 정보 할루시네이션 | LLM이 모르는 정보를 지어냄 | "확인할 수 없어요" 솔직 응답 규칙 |
| 일상 대화에 행동 시도 | "자고 있었어?"에 tap_desk | 대화는 speak_only로 응답하라는 규칙 추가 |

### 모델 비교 (동일 프롬프트)

| 모델 | 한국어 이해 | 비고 |
|------|-----------|------|
| qwen2.5:0.5b | X (어깨 재활을 철도공사로 이해) | 테스트 전용 |
| qwen2.5:7b | O | 프로젝트 채택 |

### 적용한 최적화 파라미터

| 파라미터 | 값 | 효과 |
|---------|-----|------|
| temperature | 0.1 | 일관된 JSON 출력, 창의성 불필요 |
| num_predict | 100 | 최대 출력 토큰 제한, 불필요한 생성 방지 |
| stream | false | 응답 한번에 수신 |

---

## 2026-04-15 (Jetson Orin Nano 8GB, qwen2.5:7b-instruct-q4_K_M)

### 환경
- JetPack 6.2 (R36.5.0), Ollama 0.20.7
- `OLLAMA_KEEP_ALIVE=0`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_CONTEXT_LENGTH=2048`
- **Headless 필수** (GDM stop): GUI 켠 상태에선 CUDA OOM으로 모델 로드 실패
- Idle baseline (tegrastats 기준): RAM 1287/7607 MB, GR3D 0%
- Swap: 16GB swapfile (`/swapfile`), `vm.swappiness=10`

### 측정 결과 (9개 baseline 지표)

| 지표 | 값 | 비고 |
|---|---|---|
| Cold start (load) | **14.8s** | 첫 호출 모델 로드 시간 |
| Cold total | **21.8s** | Cold 전체 응답 ("컵 치워줘", 74 tok) |
| Warm total | **6.6s** | 연속 호출 ("손 흔들어봐", 64 tok, `keep_alive:5m` 임시 override) |
| eval rate | **11.1 tok/s** | warm 기준 |
| prompt eval rate | **148 tok/s** | cold 기준 (34 tok / 0.23s) |
| 피크 RAM | **6255 MB** | tegrastats, 모델 로드 시 |
| 피크 GR3D | **99%** | tegrastats, eval 구간 |
| 해제 후 RAM | **1287 MB** | idle baseline으로 복귀 |
| 해제 소요 시간 | **~1s** | `keep_alive:0` 호출 직후 ollama ps 빈 목록까지 |

### 로컬 대비 차이
- "컵 치워줘" 응답시간: 맥 로컬 **1.8s** vs Jetson Cold **21.8s** / Warm **6.6s**
- 한국어 품질: 동일 (자연스러운 존댓말, 깨짐 없음)
- Cold 오버헤드 15.2s → 후속 티켓 S14P31D101-137(Cold start 흡수)에서 다룸

### 후속 티켓 baseline 연결
- **131** 환경변수 튜닝: 위 9개 수치와 비교
- **138** tegrastats 워치독: 피크 RAM 6255 MB, 피크 GR3D 99%를 임계값 기준
- **140** IQ4_XS 비교: Q4_K_M baseline 대비 응답시간·eval rate·RAM 비교
- **136** GPU 시분할: Cold 14.8s / Unload 1s 가 팔 제어 전환 예산 기준
- **137** Cold start 흡수: Cold 21.8s vs Warm 6.6s 차이 15.2s 흡수 필요
- **132** 프롬프트 검증: Jetson 환경 한국어 품질 기준선

### 운영 주의사항
- **Headless 필수**: `sudo systemctl stop gdm3` 이후에만 로드 성공. 로봇 배포 시 GDM 비활성화 전제
- **GUI 동시 사용 금지**: Chromium/VSCode GUI 켜면 GPU available 3.6GB로 떨어져 `cudaMalloc failed: out of memory`
- **gdm3 복구**: 벤치마크 후 `sudo systemctl start gdm3`
- **Swap 효과 없음**: `cudaMalloc`은 pinned memory라 swap 회피. 메모리 확보는 GUI/브라우저 종료로만 가능

### tegrastats 로그
`embedded/llm/test/logs/tegrastats_20260415_155129.log` (1.3MB, interval=500ms)
