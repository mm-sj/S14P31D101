# S14P31D101-363 — 정책 캐싱 / 핫스왑 운영 가이드

**브랜치**: `S14P31D101-363-act-multi-cashing` (전제: 342 머지 후)

---

## 새 정책 추가

```bash
# 김건호가 HF push 한 후
uv run python embedded/scripts/lerobot/scaffold_eval_env.py \
    --policy ssafy-d101/<repo> --task <task>
# → embedded/config/lerobot/eval_<repo>.env 자동 생성
git add embedded/config/lerobot/eval_<repo>.env && git commit
```

## Preload 정책 목록 변경

**파일**: `embedded/config/lerobot/host.local.env` (gitignore, 머신별)

```bash
POLICY_PROFILES_PRELOAD="profile_a,profile_b,profile_c"  # comma 구분
POLICY_DAEMON_PROFILE="profile_a"                          # 첫 부팅 시 활성
```

profile 이름 = `eval_<profile>.env` 의 `<profile>` 부분.

권장 3~5개 (Jetson 8GB 한계).

## Daemon 재시작 후 점검

```bash
# 5~9초 대기 (preload 진행)
echo '{"action":"status"}' | nc -U /tmp/policy_daemon.sock
# cached_profiles 에 preload 한 거 다 있는지 확인
```

## 시연 중 swap

```bash
echo '{"action":"load_policy","profile":"<name>"}' | nc -U /tmp/policy_daemon.sock
# 응답: cache="hit" + swap_ms<50  → 시연 임팩트 OK
# 응답: cache="miss" + swap_ms 1000~3000 → preload 빠진 정책
```

## 코드 차원 변경 시 파일 위치

| 변경 종류 | 파일 |
|----------|------|
| 캐시 / swap 동작 | `embedded/scripts/lerobot/runtime/policy_daemon.py` (`DaemonState`) |
| Bridge / 반대편 hold | `embedded/scripts/lerobot/runtime/bridge.py` |
| ARM_SIDE schema | `embedded/scripts/lerobot/runtime/policy_daemon.py` (`ALLOWED_STATE_NAMES`) |
| 카메라 SHM 매핑 | `embedded/vision/lerobot_camera_adapter.py` (`LEROBOT_TO_DAEMON_ID`) |
| 양팔 robot 빌더 | `embedded/scripts/lerobot/runtime/policy_daemon.py` (`_build_bi_so_cameras` / `_config_args`) |

---

GPU 캐시는 daemon 재시작 시 사라짐 — preload 매번 다시 실행 (5~9초). HF 디스크 캐시는 영구.
