# S14P31D101-131 · Ollama 환경변수 최적화 가이드 (Jetson Orin Nano 2호기)

담당: 김현준 · 에픽: S14P31D101-129 LLM 추론 · 선행: S14P31D101-130

---

## 0. 작업 목적

130에서 확보한 baseline 대비 **환경변수 튜닝의 효과를 9지표로 정량 비교**한다. 코드 변경은 없고, `/etc/systemd/system/ollama.service.d/override.conf` 를 A/B 로 바꿔가며 측정한 수치가 산출물.

### 130 baseline (비교 기준)

| 항목 | 값 |
|---|---|
| Cold load / Cold total | 14.8s / 21.8s |
| Warm total | 6.6s |
| eval rate | 11.1 tok/s |
| prompt eval rate | 148 tok/s |
| 피크 RAM | 6255 MB |
| 피크 GR3D | 99% |
| 해제 후 RAM | 1287 MB |
| 해제 소요 | ~1s |

baseline 드롭인:
```
OLLAMA_KEEP_ALIVE=0
OLLAMA_MAX_LOADED_MODELS=1
OLLAMA_CONTEXT_LENGTH=2048
```

### 튜닝 순서 (효과 큰 순 → 리스크 낮은 순)

1. `OLLAMA_FLASH_ATTENTION=1`
2. `OLLAMA_KV_CACHE_TYPE=q8_0` → `q4_0`
3. `OLLAMA_CONTEXT_LENGTH` 스윕 (2048 → 3072 → 4096)
4. `OLLAMA_NUM_PARALLEL=1` 명시 고정
5. (참고) `OLLAMA_NUM_GPU` 는 8GB 에 전부 올리는 기본 유지, 문서화만

---

## 1. 공통 전제 (모든 측정 전 필수)

### 1.1 Headless 전환 (중요)

GUI 켠 상태에서는 GPU available 3.6GB로 떨어져 OOM. 매 측정 전 반드시:

```bash
sudo systemctl stop gdm3
systemctl is-active gdm3   # inactive 확인
```

> 공용 장비이므로 **disable 금지**. 측정 종료 후 `sudo systemctl start gdm3`.

### 1.2 Idle 상태 확인

```bash
free -m | head -2          # available ≥4.5GB 권장
ollama ps                  # 로드된 모델 없음 확인
timeout 2 sudo tegrastats --interval 500   # GR3D 0% 확인
```

### 1.3 드롭인 편집 템플릿

```bash
sudo tee /etc/systemd/system/ollama.service.d/override.conf > /dev/null <<'EOF'
[Service]
Environment="OLLAMA_KEEP_ALIVE=0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_CONTEXT_LENGTH=2048"
# ↓ 단계별로 여기 추가/변경
Environment="OLLAMA_FLASH_ATTENTION=1"
EOF

sudo systemctl daemon-reload
sudo systemctl restart ollama
sleep 3
systemctl show ollama -p Environment | tr ' ' '\n' | grep OLLAMA
systemctl is-active ollama
```

### 1.4 측정 프로토콜 (9지표)

각 단계마다 Cold → Warm → Unload 3회 호출, 로그 보존.

**tegrastats 로깅 시작 (별도 터미널):**
```bash
TS=$(date +%Y%m%d_%H%M%S)
sudo tegrastats --interval 500 --logfile ~/S14P31D101/embedded/llm/test/logs/tegrastats_131_${TAG}_${TS}.log
# 측정 종료 후 Ctrl+C
```
`${TAG}` 예: `fa1`, `fa1_kv_q8`, `fa1_kv_q4`, `fa1_kv_q8_ctx3072` 등.

**Cold 호출 (로드+응답):**
```bash
curl -s http://localhost:11434/api/generate -d '{
  "model":"qwen2.5:7b-instruct-q4_K_M",
  "prompt":"안녕하세요. 간단히 자기소개 해주세요.",
  "stream":false,
  "keep_alive":"5m"
}' | tee /tmp/cold.json | jq '{total_duration, load_duration, prompt_eval_count, prompt_eval_duration, eval_count, eval_duration}'
```

**Warm 호출 (직후 재호출):**
```bash
curl -s http://localhost:11434/api/generate -d '{
  "model":"qwen2.5:7b-instruct-q4_K_M",
  "prompt":"안녕하세요. 간단히 자기소개 해주세요.",
  "stream":false,
  "keep_alive":"5m"
}' | tee /tmp/warm.json | jq '{total_duration, load_duration, eval_count, eval_duration}'
```

**피크 확인 (호출 직후, 모델 아직 올라가 있는 동안):**
```bash
ollama ps
free -m | head -2
```

**Unload 트리거:**
```bash
T0=$(date +%s.%N)
curl -s http://localhost:11434/api/generate -d '{
  "model":"qwen2.5:7b-instruct-q4_K_M",
  "prompt":"x","stream":false,"keep_alive":0
}' > /dev/null
# 초당 관찰
for i in 1 2 3 4 5; do
  echo "--- t+${i}s ---"
  ollama ps
  free -m | head -2
  sleep 1
done
```

**9지표 산출:**
- Cold load = `load_duration / 1e9` (s)
- Cold total = `total_duration / 1e9`
- Warm total = Warm `total_duration / 1e9`
- eval rate = `eval_count / (eval_duration / 1e9)`
- prompt eval rate = `prompt_eval_count / (prompt_eval_duration / 1e9)`
- 피크 RAM = tegrastats 로그의 `RAM used/total` 최댓값
- 피크 GR3D = tegrastats 로그의 `GR3D_FREQ` 최댓값
- 해제 후 RAM = Unload 안정화 후 `free -m` used
- 해제 소요 = `ollama ps` 가 비는 시점까지 걸린 초

---

## 2. Step 1. FLASH_ATTENTION=1

### 2.1 적용

1.3 템플릿에서 `OLLAMA_FLASH_ATTENTION=1` 만 추가.

### 2.2 측정

1.4 프로토콜 수행, `TAG=fa1`.

### 2.3 결과 기록

| 지표 | baseline | FA=1 | Δ |
|---|---|---|---|
| Cold load (s) | 14.8 | | |
| Cold total (s) | 21.8 | | |
| Warm total (s) | 6.6 | | |
| eval rate (tok/s) | 11.1 | | |
| prompt eval rate (tok/s) | 148 | | |
| 피크 RAM (MB) | 6255 | | |
| 피크 GR3D (%) | 99 | | |
| 해제 후 RAM (MB) | 1287 | | |
| 해제 소요 (s) | 1 | | |

### 2.4 판정 기준

- 피크 RAM 감소 또는 eval rate 유지·향상 → **채택**, Step 2 로.
- 악화 또는 에러 (`flash attention not supported` 류) → FA 제거하고 Step 2 로 (KV 단독 시도).

> 참고: Ollama 로그는 `journalctl -u ollama -n 200 --no-pager`. FA 관련 warning 있으면 기록.

---

## 3. Step 2. KV_CACHE_TYPE (q8_0 → q4_0)

> **중요**: KV 양자화는 FA=1 과 함께 써야 안정. FA=0 상태에서는 건너뛸 것.

### 3.1 q8_0 적용

```
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
```

`TAG=fa1_kv_q8` 로 측정.

### 3.2 q4_0 적용

`q8_0` → `q4_0` 교체, `TAG=fa1_kv_q4` 로 측정.

### 3.3 결과 기록

| 지표 | baseline | FA=1 | FA+q8_0 | FA+q4_0 |
|---|---|---|---|---|
| Cold load (s) | 14.8 | | | |
| Cold total (s) | 21.8 | | | |
| Warm total (s) | 6.6 | | | |
| eval rate (tok/s) | 11.1 | | | |
| 피크 RAM (MB) | 6255 | | | |
| 피크 GR3D (%) | 99 | | | |
| 해제 후 RAM (MB) | 1287 | | | |

### 3.4 판정

- 응답 품질은 이 티켓에서 평가하지 않는다 (132 프롬프트 검증에서 본다). 여기선 수치만.
- RAM 감소폭이 큰 쪽을 best KV 로 채택. 대체로 `q8_0` 이 품질·메모리 균형.

---

## 4. Step 3. CONTEXT_LENGTH 스윕

FA + best KV 고정 후 CONTEXT 만 변경.

### 4.1 값 스윕

2048 → 3072 → 4096 순.

```
Environment="OLLAMA_CONTEXT_LENGTH=3072"
```

각 값마다 `TAG=..._ctx3072` 형태로 측정.

> 긴 컨텍스트를 실제로 채우지 않으면 실사용 메모리는 크게 안 오름. 필요하면 프롬프트에 긴 더미 텍스트를 넣어 prompt_eval_count 가 설정값 근처까지 가도록 해서 최악 케이스를 본다.

### 4.2 결과 기록

| CTX | 피크 RAM | eval rate | Cold total | 비고 (OOM 여부 등) |
|---|---|---|---|---|
| 2048 | | | | |
| 3072 | | | | |
| 4096 | | | | |

### 4.3 판정

- OOM 없이 안정적이면 가장 큰 값 채택.
- 실제 프롬프트·응답 합산 토큰이 2048 이내라면 굳이 올리지 않는다 (여유 메모리 보존).

---

## 5. Step 4. NUM_PARALLEL=1 고정

### 5.1 적용

```
Environment="OLLAMA_NUM_PARALLEL=1"
```

### 5.2 의도

- 단일 사용자 시나리오 (데스크메이트 로봇). 동적(1~4)으로 두면 KV 캐시 배수가 커져 RAM 변동성 증가.
- 1 고정으로 피크 RAM 예측성 확보.

### 5.3 측정

9지표 재측정, `TAG=final`.

---

## 6. Step 5. 최종 설정 확정 & 문서화

### 6.1 최종 override.conf (예시)

```ini
[Service]
Environment="OLLAMA_KEEP_ALIVE=0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_CONTEXT_LENGTH=2048"
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
```

실제 값은 Step 1~4 판정에 따라 결정.

### 6.2 문서 반영

- `embedded/docs/09_LLM_벤치마크.md` 에 **2026-04-xx S14P31D101-131** 섹션 추가.
  - baseline vs final 9지표 비교표
  - 각 환경변수 선택 근거 1~2줄씩
- 본 파일 체크박스 `[x]` 업데이트.
- `logs/tegrastats_131_*.log` 보존.

### 6.3 커밋

```bash
git checkout -b S14P31D101-131-ollama-env-tuning
git add embedded/docs/131_*.md embedded/llm/test/logs/tegrastats_131_*.log embedded/docs/09_LLM_벤치마크.md
git commit -m "[S14P31D101-131] feat: Ollama 환경변수 최적화 (FA/KV/CTX/NUM_PARALLEL 튜닝)"
```

Husky hook 미활성 시 prefix 수동. Push 는 인증된 사용자 터미널에서.

### 6.4 운영 복귀

```bash
sudo systemctl start gdm3
```

---

## 7. 체크리스트 (2026-04-16 완료)

- [x] headless 확인 (`gdm3 inactive`)
- [x] Step 1 FLASH_ATTENTION 측정·기록 — 채택
- [x] Step 2 KV q8_0 측정 — 기각 (Cold 페널티 + RAM 절감 미미)
- [x] Step 2 KV q4_0 측정 — 채택 (피크 RAM −125MB, CTX 스윕 여유 확보)
- [x] Step 3 CONTEXT 2048 측정·기록
- [x] Step 3 CONTEXT 3072 측정·기록
- [x] Step 3 CONTEXT 4096 측정·기록 — 채택 (피크 RAM 불변)
- [x] Step 4 NUM_PARALLEL=1 final 측정 — 채택 (예측성)
- [x] 9지표 비교표 `09_LLM_벤치마크.md` 반영 (2026-04-16 섹션)
- [x] tegrastats 로그 보존 (유효분 5개)
- [ ] 커밋 prefix `[S14P31D101-131]`
- [ ] `sudo systemctl start gdm3` 복귀 (사용자 직접)

### 주의사항 기록
- 드롭인 `[Service]` 헤더 누락 시 모든 `Environment=` 라인 무시됨. 적용 후 반드시 `systemctl show ollama -p Environment | grep OLLAMA` 로 검증.
- 첫 q8_0 / q4_0 초기 측정은 헤더 누락 상태였음 → 무효 판정 후 재측정 완료.

---

## 8. 실패·롤백 시

문제 생기면 즉시 드롭인을 baseline 3줄로 되돌리고 restart:

```bash
sudo tee /etc/systemd/system/ollama.service.d/override.conf > /dev/null <<'EOF'
[Service]
Environment="OLLAMA_KEEP_ALIVE=0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_CONTEXT_LENGTH=2048"
EOF
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

`journalctl -u ollama -n 200 --no-pager` 로그 첨부해서 이슈 공유.
