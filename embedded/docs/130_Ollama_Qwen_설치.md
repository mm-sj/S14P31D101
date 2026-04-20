# S14P31D101-130 · Ollama + Qwen2.5-7B Q4_K_M 설치 가이드 (Jetson Orin Nano 2호기)

담당: 김현준 · 에픽: S14P31D101-129 LLM 추론 · 브랜치: `S14P31D101-130-ollama-qwen2-5-7b-q4_k_m`

---

## 0. 작업 목적 (Why this ticket matters)

이 티켓은 **단순 설치 작업이 아님**. 후속 티켓들이 공유할 **baseline 벤치마크 데이터**를 확보하는 것이 핵심 산출물.

| 후속 티켓 | 본 티켓이 제공해야 할 baseline |
|---|---|
| **S14P31D101-131** 환경변수 최적화 | `OLLAMA_KEEP_ALIVE=0` 기준 Cold/Warm/Unload 수치 |
| **S14P31D101-138** tegrastats 워치독 | 정상 동작 시 피크 RAM/GR3D, 해제 후 RAM |
| **S14P31D101-140** IQ4_XS 비교 | Q4_K_M의 응답시간·eval rate·RAM 기준선 |
| **S14P31D101-136** GPU 시분할 | Cold start, Unload 소요 시간 |
| **S14P31D101-137** Cold start 흡수 | Cold total vs Warm total 차이 |
| **S14P31D101-132** 프롬프트 검증 | 한국어 응답 품질 기준선 |

> **산출물 = "코드"가 아니라 "벤치마크 기록"** (`docs/09_LLM_벤치마크.md` 업데이트 + `tegrastats.log` 보존)

---

## 1. 사전 준비 체크리스트

| 항목 | 기준값 | 측정값 (2026-04-14) | 상태 |
|---|---|---|---|
| JetPack | R36.x 이상 | **R36.5.0 (JetPack 6.2, aarch64, oot kernel, BOARD=generic)** | [x] |
| 네트워크 | registry.ollama.ai 도달 | **200~300ms (Cloudflare CDN)** | [x] |
| 디스크 여유 | >10GB (모델 4GB+여유) | **NVMe `/dev/nvme0n1p1` 209GB 여유 (13/233GB 사용)** | [x] |
| GPU 점유 | GR3D 0%, 코덱 off | **GR3D 0%, NVDEC/NVJPG/VIC off, tj 49°C** | [x] |
| Idle RAM | used ≤3GB | **used 2.5GB / total 7.4GB / available 4.7GB** | [x] |
| Swap | 여유 있음 | **0B / 3.7GB** | [x] |
| Idle 점유 Top | 참고용 | VSCode Remote 653MB, Claude CLI 423MB, GNOME 387MB, Xorg 151MB → 합 ~1.8GB | [x] |

**주의 1 — Step 5 실측 직전:** 모델 4GB + available 4.7GB로 빡빡함. **VSCode Remote 종료 권장.**
**주의 2 — tegrastats:** JetPack 6.2는 `--count` 미지원.
- 짧게 확인: `timeout 2 sudo tegrastats --interval 500`
- 로깅: `sudo tegrastats --interval 500 --logfile <path>` → Ctrl+C 로 종료

---

## 2. Step 1~6

### Step 1. Ollama 설치 (ARM64)

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

확인:
```bash
ollama --version
systemctl status ollama --no-pager
```

- [x] 설치 완료 (ollama 0.20.7, `>>> NVIDIA JetPack ready.`)
- [x] `ollama` CLI 동작
- [x] `ollama.service` active (running) — GPU 인식: CUDA0 Orin compute=8.7, 7.4GiB (avail 5.4GiB), libdirs=cuda_jetpack6

---

### Step 2. 환경변수 세팅 (systemd override)

> ⚠️ Claude Code 쉘(tty 아님)에서는 `sudo systemctl edit ollama` 가 열리지 않음 → 드롭인 파일 직접 생성 방식 사용.
> ⚠️ `OLLAMA_NUM_GPU_LAYERS` 는 Ollama 공식 env 아님(무시됨). GPU 레이어 수는 요청 body `options.num_gpu` 로 제어.

드롭인 디렉토리 + 파일 생성:
```bash
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf > /dev/null <<'EOF'
[Service]
Environment="OLLAMA_KEEP_ALIVE=0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_CONTEXT_LENGTH=2048"
EOF
```

적용:
```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
systemctl show ollama | tr ' ' '\n' | grep OLLAMA_
```

- [x] 3개 변수 (`KEEP_ALIVE=0`, `MAX_LOADED_MODELS=1`, `CONTEXT_LENGTH=2048`) 노출 확인
- [x] `ollama.service` restart 후 active

---

### Step 3. 모델 Pull

```bash
ollama pull qwen2.5:7b-instruct-q4_K_M
ollama list
```

- [x] 다운로드 완료 (약 4.4GB)
- [x] `ollama list`에 `qwen2.5:7b-instruct-q4_K_M` 표시

---

### Step 4. 기본 추론 테스트 (한국어 확인)

```bash
ollama run qwen2.5:7b-instruct-q4_K_M "안녕하세요. 한국어로 간단히 자기소개 해주세요."
```

- [x] 한국어 응답 정상 출력 (깨짐 없음) — "안녕하세요! 저는 알리바바 클라우드에서 만든 언어 모델인 Qwen입니다..."
- [x] 20초 이내 응답 완료 (Cold 기준, headless 상태)

`/bye` 또는 Ctrl+D 로 종료 → **KEEP_ALIVE=0 이므로 즉시 언로드됨**.

> ⚠️ **Headless 필수**: GUI(GDM) 켠 상태에서는 GPU available 3.6GB로 `cudaMalloc failed: out of memory`. `sudo systemctl stop gdm3` 이후에만 모델 로드 성공. 벤치마크·운영 시 GDM 비활성화 전제.

---

### Step 5. 벤치마크 (3시나리오)

**사전 조치**: VSCode Remote 등 불필요한 프로세스 종료. `ollama stop qwen2.5:7b-instruct-q4_K_M` 로 콜드 상태 확보.

#### 5-1. tegrastats 백그라운드 로깅 시작

```bash
mkdir -p ~/S14P31D101/embedded/llm/test/logs
LOG=~/S14P31D101/embedded/llm/test/logs/tegrastats_$(date +%Y%m%d_%H%M%S).log
sudo tegrastats --interval 500 --logfile "$LOG" &
TEGRA_PID=$!
echo "tegrastats PID=$TEGRA_PID, LOG=$LOG"
```

#### 5-2. Cold start 측정 (모델 언로드 상태에서 첫 호출)

```bash
ollama stop qwen2.5:7b-instruct-q4_K_M 2>/dev/null; sleep 2
curl -s http://localhost:11434/api/generate -d '{
  "model":"qwen2.5:7b-instruct-q4_K_M",
  "prompt":"컵 치워줘",
  "stream":false,
  "options":{"temperature":0.1,"num_predict":100}
}' | tee /tmp/cold.json | jq '{total:.total_duration, load:.load_duration, prompt_eval:.prompt_eval_duration, eval:.eval_duration, eval_count:.eval_count, prompt_eval_count:.prompt_eval_count}'
```

#### 5-3. Warm 측정 (연속 호출)

```bash
curl -s http://localhost:11434/api/generate -d '{
  "model":"qwen2.5:7b-instruct-q4_K_M",
  "prompt":"손 흔들어봐",
  "stream":false,
  "options":{"temperature":0.1,"num_predict":100}
}' | tee /tmp/warm.json | jq '{total:.total_duration, eval:.eval_duration, eval_count:.eval_count}'
```

#### 5-4. Unload 측정 (KEEP_ALIVE=0 동작 확인)

```bash
# 응답 직후 ps RSS와 ollama ps 확인
for i in 1 2 3 4 5; do
  echo "--- t+${i}s ---"
  ollama ps
  free -m | grep Mem
  sleep 1
done
```

#### 5-5. tegrastats 종료

```bash
sudo kill $TEGRA_PID
echo "Log saved: $LOG"
```

**수집해야 할 9개 값**:

| # | 지표 | 출처 |
|---|---|---|
| 1 | Cold start (load_duration ns → s) | `/tmp/cold.json` |
| 2 | Cold total (total_duration ns → s) | `/tmp/cold.json` |
| 3 | Warm total | `/tmp/warm.json` |
| 4 | eval rate (tokens/s) = eval_count / (eval_duration/1e9) | warm 기준 |
| 5 | prompt eval rate | cold 기준 |
| 6 | 피크 RAM (MB) | tegrastats `RAM xxx/7620MB` 최대 |
| 7 | 피크 GR3D (%) | tegrastats `GR3D_FREQ xx%` 최대 |
| 8 | 해제 후 RAM (MB) | Unload 직후 tegrastats |
| 9 | 해제 소요 시간 (s) | 응답 직후 ~ ollama ps 빈 목록 사이 |

- [x] 5-1 로깅 시작 — `tegrastats_20260415_155129.log`
- [x] 5-2 Cold 응답 JSON 저장 — `/tmp/cold.json`
- [x] 5-3 Warm 응답 JSON 저장 — `/tmp/warm.json` (KEEP_ALIVE=0 회피 위해 요청 body에 `"keep_alive":"5m"` 임시 override 후 2차 호출 기준)
- [x] 5-4 해제 과정 관찰 로그 — `"keep_alive":0` 으로 트리거, `ollama ps` 1초 간격 10회
- [x] 5-5 tegrastats 종료 및 로그 보존 (1.3MB)
- [x] 9개 값 산출 완료

---

### Step 6. 결과 기록 → `docs/09_LLM_벤치마크.md`

"Jetson 배포 후 (예정)" 섹션을 아래 템플릿으로 채움:

```markdown
## 2026-04-14 (Jetson Orin Nano 8GB, qwen2.5:7b Q4_K_M)

### 환경
- JetPack 6.2 (R36.5.0), Ollama <version>, KEEP_ALIVE=0, NUM_GPU_LAYERS=-1
- Idle baseline: RAM used 2.5GB / available 4.7GB, GR3D 0%, tj 49°C

### 측정 결과

| 지표 | 값 | 비고 |
|---|---|---|
| Cold start (load) | ?.? s | 첫 호출 모델 로드 시간 |
| Cold total | ?.? s | Cold 전체 응답 |
| Warm total | ?.? s | 연속 호출 |
| eval rate | ?? tok/s | warm 기준 |
| prompt eval rate | ?? tok/s | cold 기준 |
| 피크 RAM | ???? MB | tegrastats |
| 피크 GR3D | ?? % | tegrastats |
| 해제 후 RAM | ???? MB | KEEP_ALIVE=0 동작 후 |
| 해제 소요 시간 | ?.? s | 응답 후 ollama ps 빈 목록까지 |

### 맥 로컬 대비 차이
- 응답시간: 맥 (컵 치워줘) 1.8s vs Jetson Cold ?.?s / Warm ?.?s
- 한국어 품질: 동일 / 열화 (기록)

### tegrastats 로그
`embedded/llm/test/logs/tegrastats_YYYYMMDD_HHMMSS.log`
```

- [x] 표 수치 채움 (`embedded/docs/09_LLM_벤치마크.md` 2026-04-15 섹션)
- [x] 로그 파일 경로 기록

---

## 3. 완료 조건 (Definition of Done)

1. [x] 9개 측정값 모두 기록
2. [ ] `embedded/docs/09_LLM_벤치마크.md` 2026-04-15 섹션 업데이트 커밋 (문서 업데이트 완료, 커밋 대기)
3. [x] `embedded/llm/test/logs/tegrastats_20260415_155129.log` 저장
4. [x] Step 4 한국어 응답 텍스트 로그 보존
5. [x] `ollama ps` 가 응답 후 1초 내 비는 것 관찰 완료 (KEEP_ALIVE=0 동작 증명)

---

## 4. 이슈 대응 (Troubleshooting)

| 증상 | 원인 후보 | 대응 |
|---|---|---|
| 설치 스크립트 네트워크 타임아웃 | Cloudflare 불안정 | `wget https://ollama.com/install.sh` → 파일 분리 실행, 재시도 / APT 프록시 확인 |
| `ollama pull` 중단/느림 | registry CDN | `ollama pull` 재시도 (resume 지원), 다른 시간대 재시도 |
| GPU 미활용 (GR3D 0% 유지) | `OLLAMA_NUM_GPU_LAYERS` 미적용 | `systemctl show ollama \| grep NUM_GPU_LAYERS`, daemon-reload 후 restart |
| OOM (swap 사용 급증, 응답 안옴) | 동시 프로세스 과다 | VSCode Remote 등 종료 → 재시작, 최악 시 IQ4_XS(S14P31D101-140) 선전환 |
| 응답 후 RAM 안 줄어듦 | KEEP_ALIVE=0 미동작 | `ollama ps` 확인, `systemctl show ollama \| grep KEEP_ALIVE` → 재설정 |
| Cold start 10초+ | NVMe I/O 경합 or 최초 mmap | 2회차에도 지속 시 로그 확보 → 131 티켓 이슈로 승격 |
| 한국어 응답 깨짐/영어 섞임 | 프롬프트/모델 문제 | `ollama run` 직접 재현, 동일하면 132 프롬프트 티켓에서 대응 |
| tegrastats 권한 오류 | sudo 누락 | `sudo -n tegrastats ...` 또는 `sudo visudo` 로 NOPASSWD |

---

## 5. 커밋 & 다음 작업

### 커밋
브랜치: `S14P31D101-130-ollama-qwen2-5-7b-q4_k_m` (현재 브랜치)

```
[S14P31D101-130] feat(llm): Ollama + Qwen2.5-7B Q4_K_M Jetson baseline 벤치마크
- 설치 가이드 및 Step 1~6 체크리스트
- docs/09 Jetson 측정 9개 지표 기록
- tegrastats.log 보존 (embedded/llm/test/logs/)
```

### 다음 티켓
1. **S14P31D101-131** Ollama 환경변수 튜닝 (이 baseline과 비교)
2. **S14P31D101-138** tegrastats 워치독 (피크 RAM/GR3D 임계값 확정)
3. **S14P31D101-140** IQ4_XS 비교 벤치마크
4. **S14P31D101-132** 프롬프트 검증 하네스 이식 (맥 v7 → Jetson)

---

## 진행 체크리스트 (요약)

- [x] 0. 사전 준비 (환경 수집 완료)
- [x] Step 1. Ollama 설치
- [x] Step 2. 환경변수 세팅
- [x] Step 3. 모델 Pull
- [x] Step 4. 한국어 응답 확인
- [x] Step 5. 벤치마크 3시나리오
- [x] Step 6. `docs/09` 업데이트
- [ ] 커밋 & 다음 티켓 분기
