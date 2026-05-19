# Jetson Orin Nano 8GB — 멀티 캐시 VRAM 검증 런북

**목표**: 6개 정책 (영화 2 + 게임 2 + 외출 2) 동시 캐시가 Jetson Orin Nano 8GB 안에 fit 하는지 한 번에 검증.

**대상 모드** (집중모드는 스크립트 — ML 모델 X):

| 모드 | 작업 1 | 작업 2 |
|------|--------|--------|
| 영화 | 코딩키보드 밀기 | 흰색마우스 치우기 |
| 게임 | 게이밍키보드 가져오기 | 검은마우스 가져오기 |
| 외출 | 버즈→트레이 | 카드키→트레이 |

**적용된 패치**: `policy_daemon.py` 에 VRAM 로그 3곳 추가 (`_load_to_cache` 전후 + preload 종료 후 총합). 사전에 master 머지/배포 필요.

---

## STEP 0 — Jetson 도착 전: profile 6개 결정

`embedded/config/lerobot/eval_*.env` 중에서 6개 선택. 예시 (실제 본인 선택으로 교체):

```
영화_코딩키보드   →  key_left_o1_act_b64_ep20_cs80_as40_lr5e5
영화_흰색마우스   →  pick_left_a1_act_b96_ep20_cs80_as40_lr75e6
게임_게이밍키보드 →  key_left_o1_act_b64_ep15_cs80_as40_lr5e5
게임_검은마우스   →  pick_left_a1_act_b96_ep25_cs80_as40_lr75e6
외출_버즈         →  buds_left_o1_plus_fix_act_b64_ep10_cs80_as40_lr5e5
외출_카드키       →  card_left_o1_act_b64_ep30_cs80_as40_lr5e5
```

이 6개 이름을 모아둔 한 줄을 본문에서 `$PROFILES` 로 부르겠음:

```
PROFILES="key_left_o1_act_b64_ep20_cs80_as40_lr5e5,pick_left_a1_act_b96_ep20_cs80_as40_lr75e6,key_left_o1_act_b64_ep15_cs80_as40_lr5e5,pick_left_a1_act_b96_ep25_cs80_as40_lr75e6,buds_left_o1_plus_fix_act_b64_ep10_cs80_as40_lr5e5,card_left_o1_act_b64_ep30_cs80_as40_lr5e5"
```

---

## STEP 1 — Jetson 부팅 직후 baseline (모든 daemon 떠있기 전)

### 실행

```bash
ssh <Jetson 계정>@<Jetson IP>     # 또는 직접 콘솔
cd ~/<프로젝트 경로>/0414
free -h
```

### 기대 결과

```
              total        used        free      shared  buff/cache   available
Mem:          7.4Gi       1.2Gi       5.0Gi       ...     ...         6.0Gi
Swap:         ...
```

### 판정

- `available ≥ 6.0Gi` → ✅ 진행
- `available < 5.0Gi` → ⚠️ 다른 프로세스 남아있음, `ps aux | grep -E "python|node"` 로 확인 후 정리

---

## STEP 2 — `host.local.env` 설정

### 실행

```bash
# 편집
nano embedded/config/lerobot/host.local.env
```

아래 두 줄을 추가/수정 (이미 있으면 덮어쓰기). `$PROFILES` 자리에 STEP 0 의 6개 이름:

```bash
POLICY_PROFILES_PRELOAD="key_left_o1_act_b64_ep20_cs80_as40_lr5e5,pick_left_a1_act_b96_ep20_cs80_as40_lr75e6,key_left_o1_act_b64_ep15_cs80_as40_lr5e5,pick_left_a1_act_b96_ep25_cs80_as40_lr75e6,buds_left_o1_plus_fix_act_b64_ep10_cs80_as40_lr5e5,card_left_o1_act_b64_ep30_cs80_as40_lr5e5"
POLICY_DAEMON_PROFILE="key_left_o1_act_b64_ep20_cs80_as40_lr5e5"
```

### 확인

```bash
# 6개 .env 파일 다 존재하는지 검증
for p in $(grep POLICY_PROFILES_PRELOAD embedded/config/lerobot/host.local.env | cut -d'"' -f2 | tr ',' ' '); do
    ls embedded/config/lerobot/eval_${p}.env 2>/dev/null || echo "❌ MISSING: eval_${p}.env"
done
```

### 기대 결과

6개 모두 `embedded/config/lerobot/eval_<name>.env` 라인이 출력되고 `❌ MISSING` 한 줄도 없어야 함.

### 판정

- 6개 다 있음 → ✅ STEP 3
- ❌ MISSING 1개라도 → 해당 profile 만들거나 다른 profile 로 교체. 기존 정책 새로 빌드해야 하면 `scaffold_eval_env.py` (`docs/363_policy_cache_operations.md:11` 참조)

---

## STEP 3 — j1 / j2 / tegrastats 동시 기동 (3개 터미널)

### 터미널 A — 1호기

```bash
cd ~/<프로젝트>/0414
sh j1.sh 2>&1 | tee /tmp/j1.log
```

### 터미널 B — 2호기 (policy_daemon 포함, **VRAM 로그 여기**)

```bash
cd ~/<프로젝트>/0414
sh j2.sh 2>&1 | tee /tmp/j2.log
```

### 터미널 C — tegrastats 캡처

```bash
sudo tegrastats --interval 1000 > /tmp/tegrastats_preload.log &
echo $! > /tmp/tegra.pid
# 60초 대기 (preload 6개 = 약 6~18초, 여유 잡아 60초)
sleep 60
kill $(cat /tmp/tegra.pid)
```

### 기대 결과 (터미널 B — policy_daemon stdout)

```
[Policy-Daemon] Phase 7 preload 시작: 6 개 — ['key_left_...', 'pick_left_...', ...]
[Policy-Daemon] VRAM[key_left_...] +180 MB (total 1850 MB)
[Policy-Daemon] Preloaded policy: key_left_... (1842ms)
[Policy-Daemon] VRAM[pick_left_...] +175 MB (total 2025 MB)
[Policy-Daemon] Preloaded policy: pick_left_... (1788ms)
... (6개 다 반복) ...
[Policy-Daemon] Cached profiles: ['buds_left_...', 'card_left_...', 'key_left_...', ...]
[Policy-Daemon] VRAM total after preload: allocated 2740 MB, reserved 3100 MB (6 profiles)
```

### 판정

- 6줄 다 보이고 마지막 `Cached profiles` 가 6개 → ✅ STEP 4
- 중간에 daemon 죽음 → `dmesg | tail -30` 확인, `Out of memory` 있으면 OOM → STEP 7 fallback

---

## STEP 4 — 핵심 검증: VRAM 로그

### 실행

```bash
grep "VRAM" /tmp/j2.log
```

### 기대 결과 (예시 수치)

```
VRAM[key_left_o1_act_b64_ep20_cs80_as40_lr5e5] +180 MB (total 1850 MB)
VRAM[pick_left_a1_act_b96_ep20_cs80_as40_lr75e6] +175 MB (total 2025 MB)
VRAM[key_left_o1_act_b64_ep15_cs80_as40_lr5e5] +178 MB (total 2203 MB)
VRAM[pick_left_a1_act_b96_ep25_cs80_as40_lr75e6] +182 MB (total 2385 MB)
VRAM[buds_left_o1_plus_fix_act_b64_ep10_cs80_as40_lr5e5] +176 MB (total 2561 MB)
VRAM[card_left_o1_act_b64_ep30_cs80_as40_lr5e5] +179 MB (total 2740 MB)
VRAM total after preload: allocated 2740 MB, reserved 3100 MB (6 profiles)
```

### 판정표 — `reserved` 기준

| `reserved` 값 | 판정 | 다음 액션 |
|---------------|------|----------|
| < 4000 MB | ✅ 마진 충분 | STEP 5 |
| 4000~5500 MB | ⚠️ 동작은 함 | STEP 5 (반드시 진행 — 카메라+추론 동시 부하 확인) |
| > 5500 MB | ❌ 위험 | STEP 7 fallback 으로 직행 |

### 보조 확인 — tegrastats 의 RAM 곡선

```bash
tail -10 /tmp/tegrastats_preload.log
```

출력 예: `RAM 4123/7620MB (lfb ...) ... GR3D_FREQ 5%`

`<숫자>/7620MB` 에서 숫자가 **6000 안 넘어야** 안전. 넘으면 추론 시작 시 OOM 임박.

---

## STEP 5 — 시연 사이클 검증 (가장 중요)

VRAM 통과해도 카메라 + 추론 동시 부하에서 OOM 안 나야 진짜 통과.

**검증 순서**: 집중모드 진입 (pipeline 살아있나) → cached_profiles 확인 → 6개 swap (hit 확인) → 추론 30초.

### 실행 5-0: 집중모드 진입 (모드 trigger pipeline 확인)

집중모드는 `MODE_STEPS["focus"]` 가 비어있음 (`embedded/network/server.py:48`) → ACT 정책 안 돔, VRAM 변화 없음.
**BE→2호기 WS pipeline 살아있는지** 확인 목적.

```bash
# BE 는 2호기(j2) 에 떠 있음 (j2.sh 가 Backend 띄움). 다른 호스트에서:
curl -X POST http://<j2_ip>:8000/api/robot/mode \
     -H "Content-Type: application/json" \
     -d '{"mode":"focus"}'
```

또는 FE GNB 드롭다운에서 "집중모드" 선택.

### 기대 결과 5-0

**Curl 응답**:
```json
{"code":0,"message":"ok","data":{"task_id":"mode_20260514_..."}}
```

**`/tmp/j2.log` 에 새로 찍히는 줄**:
```
[Robot-Server] run_mode_sequence(focus, task_id=mode_...) start
[Robot-Server] focus: MODE_STEPS empty → idle pose (no policy steps)
```

### 판정 5-0

- 응답 `code=0` + j2.log 에 `run_mode_sequence(focus, ...)` 보임 → ✅ pipeline OK, 5-1 진행
- `code=4002` (`e_stop active`) → e_stop 해제 후 재시도
- 응답 timeout / `code != 0` → BE↔2호기 WS 끊김 (`/tmp/j2.log` 에서 `jetson_bridge` 검색)
- **VRAM 로그가 새로 찍히면 → bug** (focus 는 정책 안 돌아야 함)

### 실행 5-1: cached_profiles 확인

```bash
echo '{"action":"status"}' | nc -U /tmp/policy_daemon.sock
```

### 기대 결과 5-1

```json
{"status":"ok","ready":true,"profile":"key_left_o1_act_...","cached_profiles":["buds_left_...","card_left_...","key_left_...","key_left_...","pick_left_...","pick_left_..."]}
```

`cached_profiles` 배열 길이 = **6**.

### 실행 5-2: 6개 swap 한 번씩 (cache=hit 검증)

```bash
for p in key_left_o1_act_b64_ep20_cs80_as40_lr5e5 \
         pick_left_a1_act_b96_ep20_cs80_as40_lr75e6 \
         key_left_o1_act_b64_ep15_cs80_as40_lr5e5 \
         pick_left_a1_act_b96_ep25_cs80_as40_lr75e6 \
         buds_left_o1_plus_fix_act_b64_ep10_cs80_as40_lr5e5 \
         card_left_o1_act_b64_ep30_cs80_as40_lr5e5; do
    echo "--- swap to $p ---"
    echo "{\"action\":\"load_policy\",\"profile\":\"$p\"}" | nc -U /tmp/policy_daemon.sock
    echo
done
```

### 기대 결과 5-2

```
--- swap to key_left_o1_... ---
{"status":"ok","profile":"key_left_...","arm_side":"left","cache":"hit","swap_ms":32}

--- swap to pick_left_a1_... ---
{"status":"ok","profile":"pick_left_...","arm_side":"left","cache":"hit","swap_ms":28}

... (6개 다 cache="hit" + swap_ms < 50)
```

### 판정 5-2

- 6개 다 `cache="hit"` + `swap_ms < 50` → ✅ 5-3 진행
- 1개라도 `cache="miss"` → preload 빠짐, STEP 2 의 `POLICY_PROFILES_PRELOAD` 재확인
- `swap_ms > 100` 인데 hit → 보고 (bug 가능성)

### 실행 5-3: 추론 30초 + tegrastats 동시 측정

```bash
# 터미널 C
sudo tegrastats --interval 1000 > /tmp/tegrastats_inference.log &
echo $! > /tmp/tegra.pid

# 실제 시연 트리거 (영화모드 진입 → 작업 실행)
# FE / panel / 음성 어느 경로든 본인 운영대로 호출

sleep 30
kill $(cat /tmp/tegra.pid)
```

### 기대 결과 5-3

```bash
tail -30 /tmp/tegrastats_inference.log | awk '{print $1, $2}'
```

출력 예:
```
06-12-2026 RAM 5234/7620MB
06-12-2026 RAM 5301/7620MB
06-12-2026 RAM 5298/7620MB
... (30줄 정도)
```

### 판정 5-3

- 모든 줄 RAM `<X>/7620MB` 에서 X ≤ **7000** → ✅ 검증 완료, 6개 캐시 OK
- X 가 7000 초과 → ⚠️ STEP 7 fallback 고려
- 시연 중 daemon kill / OOM → ❌ STEP 7 fallback 필수

---

## STEP 6 — 결과 파일 보관 (검토/공유용)

```bash
mkdir -p ~/vram_verify_$(date +%Y%m%d)
cp /tmp/j1.log ~/vram_verify_$(date +%Y%m%d)/
cp /tmp/j2.log ~/vram_verify_$(date +%Y%m%d)/
cp /tmp/tegrastats_preload.log ~/vram_verify_$(date +%Y%m%d)/
cp /tmp/tegrastats_inference.log ~/vram_verify_$(date +%Y%m%d)/
ls -lh ~/vram_verify_$(date +%Y%m%d)/
```

### 4개 파일 의미

| 파일 | 진단 단서 |
|------|----------|
| `j1.log` | 1호기 vision/panel 충돌 |
| `j2.log` | **VRAM 로그 + policy_daemon 동작** (제일 중요) |
| `tegrastats_preload.log` | preload 진행 중 RAM 곡선 |
| `tegrastats_inference.log` | 추론 중 RAM 곡선 (OOM 임계 확인) |

문제 보고 시 위 4개 첨부.

---

## STEP 7 — Fallback: 모드 단위 lazy load (STEP 4/5 위험 판정 시)

6개 동시 캐시 불가 판정나면:

### 설계
- active 캐시 = 현재 모드 2개만
- 모드 전환 = 이전 2개 unload + 새 2개 cold load (1~3s × 2 = 2~6s)
- 모드 내부 swap 은 여전히 hit (<50ms)
- 사용자 체감: 모드 전환 시점에 약간의 지연 — 의도된 break point 라 자연스러움

### 구현 작업 (~1시간)
1. `policy_daemon.py` 에 `unload_policy` socket action 추가:
   ```python
   elif action == "unload":
       prof = payload.get("profile")
       if prof in state.policy_cache:
           del state.policy_cache[prof]
           torch.cuda.empty_cache()
   ```
2. 모드 전환 트리거 (FE 또는 panel) 에서 이전 모드 profile 들 `unload` 호출 → 새 모드 profile `preload` 호출

### 검증
다시 STEP 3~5 로 돌아가되 PRELOAD 는 한 모드 (2개) 만 시작값으로.

---

## 빠른 트러블슈팅

| 증상 | 원인 후보 | 대응 |
|------|----------|------|
| j2.sh 띄웠는데 `[Policy-Daemon]` 라인이 안 보임 | `POLICY_DAEMON=off` | `j2.sh:8` 확인, 또는 `POLICY_DAEMON=on sh j2.sh` |
| preload 도중 daemon 죽음 | OOM | `dmesg \| tail -30` 에 oom-killer 검색 → STEP 7 |
| `VRAM` 로그 한 줄도 안 찍힘 | torch 미설치 / CUDA 미인식 | `python -c "import torch; print(torch.cuda.is_available())"` |
| `cached_profiles` 가 비어있음 | preload 모두 실패 | j2.log 에서 `Preload <prof> failed` 검색 |
| `swap_ms > 1000` 인데 `cache="hit"` | bug (가능성 낮음) | 로그 첨부해서 보고 |
| `cache="miss"` 가 나옴 | PRELOAD 에 그 profile 빠짐 | `host.local.env` 재확인, daemon 재기동 |
| 6개 중 1~2개 preload 실패 (`MISSING` / `arm_side_mismatch`) | eval_*.env 누락 또는 ARM_SIDE 잘못 | 해당 profile 의 .env 확인 |

---

## 코드 변경 요약 (이미 적용됨)

| 위치 | 변경 |
|------|------|
| `policy_daemon.py:_load_to_cache` 시작 | `vram_before_mb = torch.cuda.memory_allocated()` |
| `policy_daemon.py:_load_to_cache` finally 직후 | `logger.info("VRAM[%s] +%.0f MB ...")` |
| `policy_daemon.py:__main__` preload 후 | `logger.info("VRAM total after preload: ...")` |

소스 위치: `embedded/scripts/lerobot/runtime/policy_daemon.py` (총 +36줄)
