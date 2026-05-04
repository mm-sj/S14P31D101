# 18. LeRobot FPS 검증

이 문서는 `ssafy-d101/desk_clear_keys_left_v2` 데이터셋에 대해 로컬에서 확인한 FPS 관련 결과만 기록합니다.

검증일: 2026-04-30

## 대상

```text
dataset_repo_id: ssafy-d101/desk_clear_keys_left_v2
local_root: ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2
```

## `meta/info.json`

확인 명령:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run python - <<'PY'
import json
from pathlib import Path

root = Path.home() / ".cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2"
info = json.loads((root / "meta/info.json").read_text())

print("fps", info["fps"])
print("total_episodes", info["total_episodes"])
print("total_frames", info["total_frames"])
for key, feature in info["features"].items():
    if key.startswith("observation.images"):
        print(key, feature["dtype"], feature["shape"], feature["info"]["video.fps"])
PY
```

확인 결과:

```text
fps: 30
total_episodes: 5
total_frames: 2887
observation.images.front: dtype=video, shape=[480, 640, 3], video.fps=30
observation.images.wrist_left: dtype=video, shape=[480, 640, 3], video.fps=30
observation.images.wrist_right: dtype=video, shape=[480, 640, 3], video.fps=30
```

## Parquet Timestamp

확인 명령:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run python - <<'PY'
import pandas as pd
from pathlib import Path

root = Path.home() / ".cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2"
for path in sorted((root / "data/chunk-000").glob("file-*.parquet")):
    df = pd.read_parquet(path)
    dt = df["timestamp"].diff().dropna()
    print(
        path.name,
        len(df),
        int(df["frame_index"].iloc[0]),
        int(df["frame_index"].iloc[-1]),
        float(df["timestamp"].iloc[0]),
        float(df["timestamp"].iloc[-1]),
        round(float(dt.median()), 6),
    )
PY
```

확인 결과:

```text
file-000.parquet frames=525 frame_index=0~524 timestamp=0.0~17.466667 median_dt=0.033333
file-001.parquet frames=529 frame_index=0~528 timestamp=0.0~17.600000 median_dt=0.033333
file-002.parquet frames=596 frame_index=0~595 timestamp=0.0~19.833334 median_dt=0.033333
file-003.parquet frames=606 frame_index=0~605 timestamp=0.0~20.166666 median_dt=0.033333
file-004.parquet frames=631 frame_index=0~630 timestamp=0.0~21.000000 median_dt=0.033333
```

`timestamp` 간격의 중앙값은 모든 parquet 파일에서 `0.033333`초입니다.

## MP4 Stream

확인 명령:

```bash
for cam in observation.images.front observation.images.wrist_left observation.images.wrist_right; do
  for f in ~/.cache/huggingface/lerobot/ssafy-d101/desk_clear_keys_left_v2/videos/$cam/chunk-000/file-*.mp4; do
    printf '%s %s ' "$cam" "$(basename "$f")"
    ffprobe -v error -select_streams v:0 \
      -show_entries stream=avg_frame_rate,duration,nb_frames \
      -of csv=p=0 "$f"
  done
done
```

확인 결과:

```text
observation.images.front file-000.mp4 30/1,17.500000,525
observation.images.front file-001.mp4 30/1,17.633333,529
observation.images.front file-002.mp4 30/1,19.866667,596
observation.images.front file-003.mp4 30/1,20.200000,606
observation.images.front file-004.mp4 30/1,21.033333,631

observation.images.wrist_left file-000.mp4 30/1,17.500000,525
observation.images.wrist_left file-001.mp4 30/1,17.633333,529
observation.images.wrist_left file-002.mp4 30/1,19.866667,596
observation.images.wrist_left file-003.mp4 30/1,20.200000,606
observation.images.wrist_left file-004.mp4 30/1,21.033333,631

observation.images.wrist_right file-000.mp4 30/1,17.500000,525
observation.images.wrist_right file-001.mp4 30/1,17.633333,529
observation.images.wrist_right file-002.mp4 30/1,19.866667,596
observation.images.wrist_right file-003.mp4 30/1,20.200000,606
observation.images.wrist_right file-004.mp4 30/1,21.033333,631
```

## 확인된 내용

- 데이터셋 메타데이터의 FPS는 `30`입니다.
- 세 카메라 키는 모두 `video.fps=30`으로 기록되어 있습니다.
- parquet의 timestamp 간격 중앙값은 모든 episode에서 `0.033333`초입니다.
- `ffprobe` 기준 저장된 모든 mp4 stream은 `avg_frame_rate=30/1`입니다.
- 같은 episode 안에서 `front`, `wrist_left`, `wrist_right` mp4의 `duration`과 `nb_frames`는 서로 같습니다.

## 이 문서에서 검증하지 않은 내용

- 실제 RealSense 센서가 녹화 시점에 몇 FPS로 프레임을 공급했는지.
- 실제 UVC 손목 카메라가 녹화 시점에 몇 FPS로 프레임을 공급했는지.
- `front` 영상에 중복 프레임이 포함되었는지.
- 카메라별 실제 캡처 시각의 지연 또는 드리프트.
