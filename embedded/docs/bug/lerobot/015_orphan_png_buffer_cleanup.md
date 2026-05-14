# 015 — record `images/<cam>/episode-NNN/` orphan PNG 버퍼 잔재

작성시간: 2026-05-14T07:30:00+09:00
상태: investigating (2개 root cause 식별, power-off 케이스는 미해결)

## 증상

`~/.cache/huggingface/lerobot/<ns>/<dataset>/images/observation.images.<cam>/episode-NNN/` 디렉토리에 PNG frame 들이 남아있음. `info.json` 의 `total_episodes` 가 인덱싱하지 않는 episode 번호이거나, parquet 어디에도 매칭되지 않는 PNG 묶음.

상황 예시 (2026-05-14, `ssafy-d101/game_mode_o1`):
- `images/observation.images.wrist_left/episode-000065/` — 290 MB (옛 wrist_left 시절 잔재, ep 65)
- `images/observation.images.front/episode-000098/` — 61 MB (power-off 직전 ep)
- `images/observation.images.wrist_right/episode-000098/` — 41 MB (power-off 직전 ep)

`upload_large_folder` 로 HF push 시 `images/*` 가 ignore 안 되면 1947 파일 / 392 MB 가 HF 로 같이 올라감 (실제 발생).

## 재현 조건

### 케이스 A — ← 키로 episode 폐기 후 잔재

1. `23_record_task_session.sh` 또는 `20_record_pen.sh` 로 녹화 시작.
2. 한 episode 진행 중 ← 키 (rerecord) 로 폐기.
3. LeRobot core 의 `clear_episode_buffer` (lerobot/datasets/lerobot_dataset.py:1598 부근) 가 호출됨.
4. `image_keys` (dtype='image') 만 순회 — 우리 카메라는 `dtype='video'` 라 디렉토리 안 정리됨.
5. PNG 들이 `images/<cam>/episode-N/` 에 남음. 다음 시도가 같은 N 으로 성공 commit 하면 parquet/mp4 는 새 시도의 것이지만 PNG 는 옛 시도의 것 (mismatch, 학습 무효).

### 케이스 B — record 중 power-off (또는 SIGKILL)

1. 녹화 진행 중 LeRobot 이 매 frame 마다 PNG 를 `images/<cam>/episode-N/` 에 write (image_writer 가 비동기 디스크 flush).
2. episode 종료 시점에 `save_episode()` 가 호출되어 PNG → mp4 인코딩 + parquet commit.
3. **`save_episode()` 호출 전에** 노트북 강제 종료 / 프로세스 SIGKILL → 인코딩 안 됨, parquet commit 안 됨.
4. 결과: PNG 만 존재, mp4 없음, parquet 없음, `total_episodes` 는 N-1 까지만 commit 된 상태.

이번 케이스는 사용자 노트북이 충전 부족 (port1 source 모드로 외부 모니터에 전력 출력하느라 net 충전 30W 만 됨) 으로 강제 종료된 게 트리거.

## 근본 원인

| 케이스 | 근본 원인 |
|---|---|
| A | LeRobot core `clear_episode_buffer` 가 `dtype='video'` 카메라의 디스크 PNG 버퍼를 인지 못 함 (image_keys 만 순회). dtype='video' 카메라는 디스크 PNG → mp4 인코딩 흐름인데, 폐기 시 PNG 정리 책무가 누락된 LeRobot upstream 디자인 결함. |
| B | LeRobot 의 PNG → mp4 인코딩이 episode 단위 batch 처리. 인코딩 + parquet commit 전에 프로세스 종료되면 PNG 가 disk 에 남고 dataset 메타와 분리됨. 정상 종료 흐름이 보장 안 되는 환경(power-off, OOM, SIGKILL) 에 취약. |

## 영향 범위

- **모든 record 흐름** (`20_record_pen.sh`, `23_record_task_session.sh`, `28_record_bimanual_task_session.sh`, `26_record_left_no_wrist_right.sh`).
- **모든 wrist 카메라 keys** (`wrist_left`, `wrist_right`, front 도 power-off 케이스에선 동일).
- HF push 시 `images/*` 가 ignore 안 되면 orphan 392 MB 단위로 HF 까지 누출.
- 학습/추론 자체 영향 없음 (LeRobot Dataset 로딩은 `images/` 안 읽음). 단, 디스크 낭비 + HF 용량 낭비 + 사용자 혼란 (`info.json` 카운트와 `images/` 디렉토리 불일치) 유발.

## 임시 회피

### 즉시 — 로컬 cleanup

```bash
rm -rf ~/.cache/huggingface/lerobot/<ns>/<dataset>/images
```

`images/` 는 LeRobot 가 record 시 자동 재생성하므로 안전. dataset 로딩 영향 없음.

### 즉시 — HF cleanup

```python
from huggingface_hub import HfApi
api = HfApi()
files = api.list_repo_files(repo_id, repo_type="dataset")
orphans = [f for f in files if f.startswith("images/")]
for i in range(0, len(orphans), 200):
    api.delete_files(
        repo_id=repo_id, repo_type="dataset",
        delete_patterns=orphans[i:i+200],
        commit_message="cleanup: orphan PNG buffer",
    )
```

이번에 1947 파일 7초 소요. 실제 적용 사례: `ssafy-d101/game_mode_o1` 의 392 MB orphan 정리.

### 푸시 단계 회피

`upload_large_folder` 호출 시 `ignore_patterns` 에 `images/*` 추가:

```python
api.upload_large_folder(
    folder_path=str(root),
    repo_id=repo_id,
    repo_type="dataset",
    private=True,
    ignore_patterns=[".cache", "*.preRepair*", "*.bak*", "tmp*", "images/*"],
)
```

## 영구 해결안

### 케이스 A — `clear_episode_buffer` patch 강화

현재 회피: `runtime/record_with_safety.py::apply_rerecord_video_png_cleanup_patch` 가 monkey-patch 로 `camera_keys` 디렉토리 명시 정리.

개선 방향:
1. 패치 적용 검증 로그 추가 — record 시작 시 "[png_cleanup] patch applied to clear_episode_buffer" 같은 확인 print 로 import 순서 / 모듈 cache 문제 조기 감지.
2. record 시작 시 `images/` 안 episode 디렉토리 인덱스가 `info.json`/`total_episodes` 와 정합한지 sanity check. 불일치 시 사용자에게 경고 + cleanup 옵션 제시.
3. (LeRobot upstream) `clear_episode_buffer` 가 `dtype='video'` features 도 PNG 디렉토리 정리 포함하도록 upstream PR.

### 케이스 B — power-off / 강제 종료 잔재

power-off 자체는 방지 불가 (배터리/하드웨어 문제). dataset 무결성만 보장하면 됨:

1. record 시작 시 `images/<cam>/episode-N/` 중 `N >= total_episodes` 인 디렉토리 자동 정리 (이전 power-off 잔재).
2. record 진행 중 episode 단위로 PNG → mp4 인코딩 + commit 을 더 자주 fsync 해서 power-off 시 lose 최소화.
3. record_with_safety.py 의 cleanup 흐름이 SIGTERM 가드 (signal handler) 로 부분적으로 보호되어 있으나, SIGKILL/power-off 는 보호 불가 — 시작 시 cleanup 이 현실적.

권장 패치 위치: `runtime/record_with_safety.py` 의 record 진입 직전. `info.json` 읽어 `total_episodes` 결정 → `images/<cam>/episode-{N}/ where N >= total_episodes` 삭제. dry-run 옵션 제공.

## 시도 로그

### 시도 A — bug 013 (의 옛 번호 시점에) `apply_rerecord_video_png_cleanup_patch` 도입 (🔶 부분 성공)
- **날짜**: 2026-05-12 (commit `bf518a2` "[S14P31D101-353] [S14P31D101-335] fix(record): rerecord 잉여 영상 PNG 잔재 회피")
- **변경 내용**: `runtime/record_with_safety.py` 에 monkey-patch `apply_rerecord_video_png_cleanup_patch` 추가. LeRobot core 의 `clear_episode_buffer` 를 wrap 해서 `camera_keys` 디렉토리도 명시 삭제.
- **결과**: 정상 흐름 (← 키 폐기) 에서는 PNG 정리됨. 단 power-off / SIGKILL 케이스는 보호 불가.
- **교훈**: monkey-patch 로 LeRobot core 의 버그는 회피 가능. 단 패치 import 순서 / 모듈 cache 영향으로 한 번 미적용되면 다시 발생 가능 — verification 로그 추가 필요.

### 시도 B — game_mode_o1 의 392 MB orphan 사후 정리 (✅ 성공)
- **날짜**: 2026-05-14 07:18
- **변경 내용**: `huggingface_hub.HfApi().delete_files()` 로 HF 의 `images/*` 1947 파일 7초 만에 일괄 삭제. 로컬 `images/` 도 `rm -rf` 로 정리.
- **결과**: HF 397 파일 (videos 196 + parquet 196 + meta 3 + misc 2), wrist_left 0, images/ 0. dataset 무결성 정상. v3.0 tag 유지.
- **교훈**: 발생 후 사후 정리는 빠르고 안전. 다만 push 단계에서 `ignore_patterns=["images/*"]` 추가하면 애초에 누출 방지 가능 — 푸시 스크립트 표준화 필요.

### 시도 C — push 도구의 ignore_patterns 표준화 (⏳ 예정)
- **계획**: `embedded/scripts/lerobot/` 에 dataset HF push helper 신규 작성. `upload_large_folder` 호출 + `v3.0` tag 자동 생성 + `images/*` / `tmp*` / `.cache` ignore 표준 적용. `rename_and_push_all.py` 패턴 따라가되 LeRobot 전용 ignore set 적용.
- **상태**: 아직 미구현. game_mode_o1 만 임시로 inline script 로 처리.

### 시도 D — startup stale PNG cleanup + dataset lock + patch verification log 도입 (🔶 부분 성공)
- **날짜**: 2026-05-14
- **변경 내용**:
  - `runtime/record_with_safety.py::apply_startup_stale_png_cleanup_patch` 신규. `LeRobotDataset.__init__` 와 `LeRobotDataset.create` (classmethod) 둘 다 wrap 해서 resume / non-resume 양쪽 경로 보호.
  - record 시작 시 `images/<cam>/episode-N/` 중 `N >= total_episodes` 인 디렉토리 자동 정리. `N < total_episodes` 는 keep + warn. unparseable 디렉토리는 skip + warn.
  - 같은 dataset root 에 동시 record 진입 막기 위해 non-blocking `fcntl.flock` (LOCK_EX | LOCK_NB) 으로 `.em_record.lock` 락 획득. 실패 시 RuntimeError. 락 파일은 `a+` 로 열어서 기존 pid 진단 정보 보존, 획득 성공 후에만 truncate + 새 pid write.
  - 환경 변수 `LEROBOT_STALE_PNG_CLEANUP=auto` (기본, 자동 삭제) / `=dry-run` (경고만).
  - `apply_rerecord_video_png_cleanup_patch` 도 idempotency guard (`_em_rerecord_cleanup_patched` flag) + class 메타 검증 로그 추가. 모듈 cache / import 순서로 미적용 시 조기 발견 가능.
  - `record_with_safety_local.py` (x86 entrypoint) 도 동일 패치 import + 호출 추가.
- **결과**: resume 경로 + non-resume create() 경로 둘 다 startup 시 stale `images/<cam>/episode-{>=total_episodes}/` 자동 정리 + dataset lock 활성화. rerecord patch 적용 시점 / 처리 episode / 삭제 byte 가 log 로 추적 가능. idempotency guard 로 중복 wrap 방지.
- **교훈**:
  - `record` 시작 보호는 `LeRobotDataset.__init__` wrap 만으로 부족. LeRobot 가 신규 dataset 은 `create()` (classmethod, `__init__` 우회) 로 만들므로 둘 다 wrap 해야 안전.
  - fcntl.flock 의 advisory lock 은 fd 기반 — 파일 자체 잔존은 문제 없음. 단 lock 획득 전 `"w"` 로 열면 기존 진단 정보 손실 — `"a+"` 가 안전.
  - 검증 로그 (적용된 class 의 module path + file path) 가 monkey-patch 경로 drift 조기 진단에 유효. import 순서 / 모듈 reload 케이스에서 valuable.
- **남은 제한**: LeRobot upstream 의 `clear_episode_buffer` 자체 bug (image_keys 만 순회) 는 monkey-patch 회피 중. vendored LeRobot 갱신 또는 upstream PR 가 정공법.

## 관련 파일/링크

- **LeRobot core (buggy)**: `embedded/.venv/lib/python3.10/site-packages/lerobot/datasets/lerobot_dataset.py:1598` 부근 `clear_episode_buffer` — `image_keys` 만 순회, video keys 디렉토리 정리 누락.
- **회피 패치**: `embedded/scripts/lerobot/runtime/record_with_safety.py::apply_rerecord_video_png_cleanup_patch`.
- **관련 bug**: [013_dataset_episodes_self_ref_corruption](./013_dataset_episodes_self_ref_corruption.md) (메타 손상), [014_record_video_encoding_truncated_png](./014_record_video_encoding_truncated_png.md) (PNG 인코딩 truncated).
- **재현 사례 dataset**: `ssafy-d101/game_mode_o1` (2026-05-14 07:18 사후 정리 완료).
- **연관 시스템 이슈**: 노트북 USB-C port1 source 모드 (외부 모니터에 PD 출력) 로 net 충전 30W 만 됨 → power-off cascade. 하드웨어 / 충전기 / dock 설정 별도 이슈로 관리.
