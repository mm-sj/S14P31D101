# 012 — record episode 인코딩 시 'image file is truncated' PIL 에러로 episode 유실

작성시간: 2026-05-10T19:48:52+09:00
상태: investigating

## 증상

`scripts/lerobot/26_record_left_no_wrist_right.sh` 로 record 정상 진행 후 episode 종료(→ 키 저장) 시 video encoding 단계에서 다음 에러:

```
ERROR 2026-05-10 19:46:03 dataset.py:1329 Video encoding failed for observation.images.wrist_left: image file is truncated
INFO  2026-05-10 19:46:06 ls/utils.py:227 Stop recording
INFO  2026-05-10 19:46:07 ealsense.py:639 RealSenseCamera(248622302354) disconnected.
INFO  2026-05-10 19:46:07 a_opencv.py:592 OpenCVCamera(...wrist_left...) disconnected.
... concurrent.futures.process._RemoteTraceback
```

결과: 사용자가 → 키로 정상 저장 시도한 episode가 **dataset 에는 미반영**. `meta/info.json` `total_episodes` 그대로(7), `meta/episodes/file-000.parquet` 도 7 rows 그대로. 단, `tmp*/` 디렉토리에 부분 mp4(front 12.8MB, wrist_left 8.8MB)는 만들어져 있음.

## 재현 조건

- LeRobot 0.4.4, codebase v3.0
- 카메라: front(RealSense D456 RGB only) + wrist_left(UVC MJPG) 두 개
- 26번(`CAMERA_MODE=front_wrist_left`) → 23번 → 20번 흐름, batch session mode, `--resume=true` 자동 적용
- `vcodec=libsvtav1`, `streaming_encoding=False`, `num_image_writer_threads_per_camera=4`
- 시스템 부하 load avg 3.7 (uptime 1:28, viewer/Rerun 동시 실행 중)
- 직전에 다른 record 세션 한 번 ctrl+C 로 abort 한 이력 있음 — image_writer 비정상 종료 잔재 가능성

## 근본 원인

현재까지 확인된 것:

`lerobot.datasets.video_utils.encode_video_frames` (line 425-485) 가 image_writer 가 비동기로 디스크에 저장한 PNG 들을 차례로 열어 PyAV/ffmpeg 에 stream 으로 인코딩한다:

```python
# line 432 — 첫 PNG 로 width/height 결정
with Image.open(input_list[0]) as dummy_image:
    width, height = dummy_image.size
...
# line 467 — 매 PNG 를 PIL 로 열어 PyAV 에 push
for input_data in input_list:
    with Image.open(input_data) as input_image:
        input_image = input_image.convert("RGB")
        input_frame = av.VideoFrame.from_image(input_image)
        ...
```

`PIL.Image.open` 은 기본적으로 `ImageFile.LOAD_TRUNCATED_IMAGES=False` 라, **PNG 가 EOF 전에 잘려있으면 즉시 `OSError: image file is truncated` 를 raise** 한다. lerobot 어디에도 `LOAD_TRUNCATED_IMAGES=True` 설정이 없다 (검색 결과 hit 0).

PNG 가 truncated 인 이유 추정 (셋 다 동시 발생 가능):

1. **image_writer flush race** — `lerobot.datasets.image_writer.write_image` 가 `img.save(fpath, compress_level=1)` (line 102) 만 호출하고 `fsync` 나 atomic rename 을 하지 않는다. record loop 종료 → image_writer queue join → encode_video_worker 시작 사이 동기화에 missing 이 있으면 마지막 한두 프레임이 partial flush 상태에서 PIL 이 읽을 수 있다.
2. **이전 ctrl+C 잔재 PNG** — 직전 abort 시 image_writer 가 큐 처리 중이던 PNG 들을 정상 cleanup 못 했고, resume 모드에서 같은 `imgs_dir` 에 새 PNG 가 추가되며 이전 partial PNG 가 섞였을 가능성. 단, `_encode_video_worker` 가 끝에 `shutil.rmtree(img_dir)` 하므로 같은 episode_index 에 대한 잔재는 일반적으로 없을 것이다.
3. **시스템 부하로 디스크 buffer 부분 flush** — load avg 3.7, image_writer thread 8개(2 cam × 4 threads) + libsvtav1 + Rerun 동시 부하. compress_level=1 이라 PNG 자체는 가벼우나 동시 IO 가 많으면 partial write 가능.

`image file is truncated` 가 정확히 어느 PNG 에서 발생했는지(첫 프레임 line 432 인지, 중간 프레임 line 467 인지)는 traceback 에 미표시 — 다음 확인할 것.

## 영향 범위

- `lerobot-record` (20/23/26 wrapper 포함) 의 episode 종료 → mp4 인코딩 단계.
- 한 번 발생 시 해당 episode 가 dataset 에 안 들어가고 record 세션이 종료되면서 record loop 자체가 끊김 (concurrent.futures 가 raise 를 위로 올리고 worker 가 정리하면서 disconnect 진행).
- 이미 저장된 이전 episode 들은 영향 없음 (인코딩 완료 후 mp4 가 `videos/<key>/chunk-XXX/file-YYY.mp4` 로 move 된 상태).
- 학습/eval 경로엔 영향 없음 — 영향은 record 시점만.

## 임시 회피

미실행. 다음 후보:

1. **PIL LOAD_TRUNCATED_IMAGES patch** — lerobot 진입 시점에 `from PIL import ImageFile; ImageFile.LOAD_TRUNCATED_IMAGES = True` 를 monkey-patch 하면 truncated PNG 에서도 raise 안 하고 가능한 데까지 디코드한다. 마지막 한두 프레임 손상 정도면 그대로 인코딩 통과. 단, 정말 손상된 byte 영역의 픽셀은 회색/검정으로 남을 수 있음 (한두 프레임이라 학습엔 무시 수준).
2. **부하 줄이고 재시도** — Rerun(DISPLAY_DATA=false), CPU 부하 낮춘 상태에서 record. 본인 환경에서 한 번만 발생한 거면 저부하가 회피책.
3. **streaming_encoding=true** — `--dataset.streaming_encoding=true --dataset.encoder_threads=2` 로 경로 자체를 PNG-on-disk 우회. 매 프레임을 메모리에서 ffmpeg stdin 으로 직접 push. PIL 단계 자체가 빠지므로 truncated 노출 안 됨. lerobot 권장.

## 영구 해결안

미확정. 후보:

1. lerobot upstream 에 `LOAD_TRUNCATED_IMAGES=True` PR — 단순/안전. truncated 발생을 silent 로 흡수.
2. image_writer 의 atomic write (write 임시 파일 → rename) + queue join 보장. 더 정공법.
3. streaming_encoding 을 default 권장으로 record.env 에 박기 — record 흐름 자체를 PNG-on-disk 에서 떼어냄.

## 시도 로그

### 시도 A — 코드 트레이스로 PIL 진입점 확정 (✅ 진단 성공)
- **날짜**: 2026-05-10
- **변경 내용**:
  - `lerobot/datasets/lerobot_dataset.py:1329` 의 logging.error 가 어떤 worker exception 을 잡는지 추적 → `_encode_video_worker` (line 548-565) 가 `encode_video_frames` 에 위임.
  - `lerobot/datasets/video_utils.py:432, 467` 두 곳에서 `PIL.Image.open` 사용 확인.
  - `grep -rn "LOAD_TRUNCATED" lerobot/` — hit 0. PIL 의 truncated 허용 설정이 없음 확인.
  - tmp 디렉토리(`buds_left_fix_o2/tmp9hu5w1zw/`, `tmpp0t_qke_/`) 에 mp4 가 만들어져 있음 확인 → ffmpeg 자체는 어느 정도 진행했고, PIL 단계 일부에서 raise 됨을 알 수 있음.
  - `meta/info.json` `total_episodes=7`, `meta/episodes/...parquet` 도 7 rows — 새 episode 가 dataset 에 안 박힘 확인.
- **결과**: 코드 경로, 에러 책임 위치, dataset 상태 모두 확정.
- **교훈**: 다음 시도(임시 회피)에서 PIL LOAD_TRUNCATED_IMAGES 설정만으로 회피 가능한지 한 번 검증하면 영구 해결안 1번의 방향이 맞는지 확정 가능.

### 시도 B — 임시 회피 적용 (⏳ 미실행)
- 다음에 record 다시 돌릴 때 시도할 것:
  1. `lerobot-record` 진입 시점에 `LOAD_TRUNCATED_IMAGES=True` patch (예: `scripts/lerobot/runtime/record_with_safety.py` 상단 또는 wrapper env hook).
  2. 또는 `--dataset.streaming_encoding=true --dataset.encoder_threads=2` 인자 추가해 PNG 단계 우회.
  3. 또는 단순히 부하 낮춘 상태(viewer 종료, DISPLAY_DATA=false, 다른 background 프로세스 정리) 에서 다시 시도해 재현 빈도 측정.

## 관련 파일/링크

- 코드:
  - `lerobot/datasets/video_utils.py:425-485` (`encode_video_frames`, PIL 진입점)
  - `lerobot/datasets/lerobot_dataset.py:548-565` (`_encode_video_worker`)
  - `lerobot/datasets/lerobot_dataset.py:1311-1340` (encode 결과 raise 처리)
  - `lerobot/datasets/image_writer.py:71-110` (`write_image` — `img.save(fpath, compress_level=1)`, atomic 아님)
- 데이터:
  - 실패 dataset: `~/.cache/huggingface/lerobot/ssafy-d101/buds_left_fix_o2`
  - 잔재 tmp: `buds_left_fix_o2/tmp9hu5w1zw/observation.images.front_007.mp4`, `tmpp0t_qke_/observation.images.wrist_left_007.mp4`
- 관련 bug:
  - [007](./007_three_camera_30fps_instability.md) — 카메라 + 인코딩 부하 관련 동시 발생 이슈 (배경)
  - [008](./008_record_with_safety_silent_exit.md) — record_with_safety 자식 silent exit (이번엔 silent 아니지만 시그널 cleanup 패턴이 비슷)
- 다음 확인할 것:
  - `_encode_video_worker` 에 traceback 잡아서 truncated 가 line 432(첫 프레임)인지 467(중간)인지 확정
  - `imgs_dir` 안 PNG 파일들 직접 검사 — `file *.png` / `pngcheck` 로 어느 파일이 손상됐는지 식별
  - 이번 episode 의 image_writer queue size 와 종료 시점 sync 로그 확인 (lerobot 안에 그 로그가 있는지)
