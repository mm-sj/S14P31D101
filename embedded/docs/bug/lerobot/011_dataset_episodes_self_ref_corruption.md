# 011 — 데이터셋 meta/episodes parquet self-reference 손상으로 aggregate 실패

작성시간: 2026-05-10T17:45:49+09:00
상태: 부분 해결 (회피로 우회 가능, 영구 fix·근본원인 미확정)

## 증상

`lerobot.datasets.aggregate.aggregate_datasets()` 로 여러 LeRobot 데이터셋을 머지할 때, 특정 데이터셋(`ssafy-d101/buds_left_o1_plus_fix`)을 입력에 넣으면 다음 단계에서 `FileNotFoundError`:

```
Copy data and videos:  67%|██████▋   | 2/3 [01:09<00:34, 34.64s/it]
Traceback (most recent call last):
  File "/.../lerobot/datasets/aggregate.py", line 528, in aggregate_metadata
    df = pd.read_parquet(src_path)
FileNotFoundError: [Errno 2] No such file or directory:
  '/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_o1_plus_fix/meta/episodes/chunk-000/file-001.parquet'
```

데이터셋 자체로 학습(`LeRobotDataset` 로드/iterate)은 정상 동작. 후처리 메타 도구(aggregate)에서만 노출.

## 재현 조건

- LeRobot codebase v3.0, `lerobot` 0.4.4
- 입력 데이터셋: `ssafy-d101/buds_left_o1_plus_fix` (총 111 episodes / 57,952 frames, 카메라 front + wrist_left)
- 명령: `aggregate_datasets(repo_ids=[..., "ssafy-d101/buds_left_o1_plus_fix"], roots=[...], aggr_repo_id=..., aggr_root=...)`

`card_left_o1` (100ep), `key_left_o1` (50ep), `desk_clear_buds_left_o1` (91ep) 등 동일 record 파이프라인으로 만든 다른 데이터셋들은 self-ref 정상 → 재현되지 않음.

## 근본 원인

`buds_left_o1_plus_fix` 의 `meta/episodes/chunk-000/file-000.parquet` 안 self-reference 컬럼이 실제 디스크 레이아웃과 불일치:

| 컬럼 | 실제 값 | 정상 값 |
|---|---|---|
| `meta/episodes/chunk_index` | 모두 0 (정상) | 모두 0 |
| `meta/episodes/file_index` | **0~90 분산** | 모두 0 (실제 file은 file-000.parquet 1개뿐) |

`aggregate.py:520-528` 가 episodes table 의 `(chunk_index, file_index)` 유일 조합으로 file path 를 생성해 읽으므로, 존재하지 않는 `file-001.parquet, file-002.parquet, ...` 까지 시도하다 죽는다.

같은 데이터셋의 다른 self-ref(데이터/비디오) 는 정상:
- `data/file_index` 모두 0, 실제 `data/chunk-000/file-000.parquet` 1개 ✓
- `videos/<cam>/file_index` 0~2, 실제 mp4 3개 ✓

추정 (미확정): `buds_left_o1_plus_fix` 는 이름이 시사하듯 `desk_clear_buds_left_o1`(91ep, wrist_right 포함) + `buds_left_fix_o1`(20ep) 같은 두 데이터셋을 후처리로 합친 결과로 보임. 합치는 과정에서 episodes parquet 을 단일 파일로 통합할 때 self-ref 컬럼 정상화를 안 한 것이 1차 가설. 근거: episodes parquet 안에 `videos/observation.images.wrist_right/...` stale 컬럼이 남아있는데 info.json/실제 video 디렉토리/data 컬럼에는 wrist_right 가 없음 — 통합 시 메타만 부분 정리.

추정 가능한 발생 경로:
1. `dataset_tools.py` 의 image→video 변환 또는 카메라 키 제거 후처리
2. 사용자 정의 머지 스크립트로 두 데이터셋을 단일 episodes parquet 으로 concat 하면서 원본 file_index 그대로 잔존

`lerobot.datasets.dataset_tools.py:1737-1739` 도 episodes_df 를 `chunk-000/file-000.parquet` 한 파일에 통째 저장하는데 self-ref 갱신 로직 유무는 확인하지 않았다.

## 영향 범위

- `lerobot.datasets.aggregate.aggregate_datasets()` 머지 시 입력 데이터셋이 손상돼있으면 즉시 fail.
- 동일 self-ref 컬럼을 신뢰하는 다른 후처리(있다면) 도 동일 영향.
- **학습/eval 경로 (`LeRobotDataset(repo_id, root=...)`) 영향 없음** — `meta/episodes/file_index` 자체는 학습 시 참조하지 않음. 그래서 `buds_left_o1_plus_fix` 로 ACT 학습 여러 번 돌아갔어도 모르고 지나갔다.

## 임시 회피

원본 데이터셋은 그대로 두고, 임시 디렉토리에 `meta/episodes/chunk-000/file-000.parquet` 만 self-ref 컬럼을 0 으로 덮어쓴 사본 + 나머지(data, videos, info.json, stats.json, tasks.parquet) symlink 구성:

```python
# /tmp/buds_fix_meta.py
import os, shutil, pandas as pd
from pathlib import Path

SRC = Path("~/.cache/huggingface/lerobot/ssafy-d101/buds_left_o1_plus_fix").expanduser()
DST = Path("/tmp/buds_left_o1_plus_fix_fixed")

if DST.exists():
    shutil.rmtree(DST)
DST.mkdir(parents=True)
(DST / "meta").mkdir()
for name in ("info.json", "stats.json", "tasks.parquet"):
    os.symlink(SRC / "meta" / name, DST / "meta" / name)

(DST / "meta/episodes/chunk-000").mkdir(parents=True)
df = pd.read_parquet(SRC / "meta/episodes/chunk-000/file-000.parquet")
df["meta/episodes/chunk_index"] = 0
df["meta/episodes/file_index"] = 0
df.to_parquet(DST / "meta/episodes/chunk-000/file-000.parquet", index=False)

os.symlink(SRC / "data", DST / "data")
os.symlink(SRC / "videos", DST / "videos")
```

`aggregate_datasets()` 의 `roots=` 인자에 `/tmp/buds_left_o1_plus_fix_fixed` 를 넣으면 머지 통과.

## 영구 해결안 (미실행)

옵션 A — 손상된 데이터셋 정상화:
1. 위 임시 사본 파일을 원본 위치로 덮어쓰기 (`meta/episodes/chunk-000/file-000.parquet` 만 교체).
2. HF Hub 에 push 했다면 동일 파일 재업로드.
3. 추가로 `videos/observation.images.wrist_right/*` stale 컬럼도 dataframe drop 후 재저장하면 더 깨끗. 학습엔 영향 없으므로 선택.

옵션 B — root cause 추적:
- `buds_left_o1_plus_fix` 가 만들어진 정확한 명령/스크립트 확인 (record session, dataset_tools 호출, 사용자 머지 코드 등).
- 그 경로에서 `meta/episodes/file_index` 정상화 누락이 발생하는지 재현 → LeRobot 본가 또는 자체 도구에 fix 패치.

## 시도 로그

### 시도 A — features 차이 의심 (❌ 오진)
- **날짜**: 2026-05-10
- **변경 내용**: 첫 fail 직후, episodes parquet 안에 `videos/observation.images.wrist_right/*` 컬럼이 보여 카메라 차이로 인한 `validate_all_metadata` 우회 의심.
- **결과**: `info.json` features 비교 결과 세 데이터셋 모두 카메라 2개(front + wrist_left), action/state 6dof 동일. wrist_right 는 episodes parquet 안에만 잔존하는 stale 통계 컬럼이고 학습/aggregate 입력 검증엔 미사용.
- **교훈**: `validate_all_metadata` 는 `info.json` features 만 본다. episodes parquet 통계 컬럼은 별도 — stale 잔재는 이 단계에서 잡히지 않는다.

### 시도 B — 사용자 의도 데이터셋 재확인 (❌ 다른 후보 없음)
- **날짜**: 2026-05-10
- **변경 내용**: 사용자가 "다른 폴더에 정상본이 있을 수도" 라고 해서 `~/.cache/huggingface/lerobot/ssafy-d101/`, `~/.cache/huggingface/hub/`, 프로젝트 outputs 등 전수 검색.
- **결과**: 카메라 2개 + 110ep 규모 buds 데이터셋은 시스템 안에 `buds_left_o1_plus_fix` 1개뿐. (대안 후보 `desk_clear_buds_left_o1_no_wrist_right` 91ep, self-ref 정상 — 사이즈 차이로 사용자가 의도한 것 아님)
- **교훈**: HF hub cache 에는 `models--*` 만 있고 `datasets--*` 가 없어, 정상 원격본을 다시 풀하는 fallback 도 불가.

### 시도 C — episodes parquet self-ref 컬럼만 0으로 fix (✅ 성공)
- **날짜**: 2026-05-10
- **변경 내용**: `/tmp/buds_left_o1_plus_fix_fixed/` 임시 디렉토리에 위 "임시 회피" 코드로 사본 구성. `aggregate_datasets()` 의 `roots[2]` 를 임시 경로로 교체.
- **결과**: 성공. card 100 + key 50 + buds 111 = 261 episodes / 155,616 frames 로 머지 완료, HF push 성공 (`ssafy-d101/desk_clear_left_a1`).
- **교훈**: data/file_index, videos/file_index 가 정상이면 메타 self-ref 만 강제 정정해도 머지/학습 모두 안전. 영구 fix 시점도 동일 1줄 변경이면 됨.

## 관련 파일/링크

- 원본 손상 데이터셋: `~/.cache/huggingface/lerobot/ssafy-d101/buds_left_o1_plus_fix/meta/episodes/chunk-000/file-000.parquet`
- 우회 사본 (작업 후 삭제 가능): `/tmp/buds_left_o1_plus_fix_fixed/`, `/tmp/buds_fix_meta.py`, `/tmp/merge_desk_clear_left_a1.py`
- 머지 결과: `~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_left_a1/`, https://huggingface.co/datasets/ssafy-d101/desk_clear_left_a1
- LeRobot aggregate 코드: `lerobot/datasets/aggregate.py:500-555` (특히 520-528 의 `chunk_file_ids` 루프)
- LeRobot dataset_tools 의 episodes parquet 작성 로직: `lerobot/datasets/dataset_tools.py:1737-1739`
- 다음 확인할 것:
  - `buds_left_o1_plus_fix` 가 만들어진 정확한 절차 (사용자 기록 / shell 히스토리)
  - `dataset_tools.py` 의 image→video 변환이 self-ref 를 정상화하는지 직접 재현 테스트
  - 다른 `_plus_*` 같은 후처리 데이터셋도 동일 손상이 있는지 자동 검증 스크립트 (위 시도 C 코드의 self-ref uniq 검사 재사용 가능)
