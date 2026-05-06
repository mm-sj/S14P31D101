#!/usr/bin/env python3
"""Review LeRobot dataset episodes and delete bad episodes safely."""

from __future__ import annotations

import argparse
import html
import json
import os
import posixpath
import shlex
import shutil
import subprocess
import sys
import termios
import time
import tty
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import av
import cv2
import numpy as np
import pandas as pd
from lerobot.datasets.dataset_tools import delete_episodes
from lerobot.datasets.lerobot_dataset import LeRobotDataset


class _Capture:
    """PyAV 기반 VideoCapture wrapper. AV1 SW 디코딩(libdav1d) 사용을 보장.

    OpenCV cv2.VideoCapture가 ffmpeg HW 디코더(av1_cuvid)를 자동 선택해 실패하는
    환경에서, PyAV는 기본적으로 libdav1d 같은 SW 디코더를 사용한다.
    cv2.VideoCapture의 read()/set(CAP_PROP_POS_FRAMES, 0)/isOpened()/release()
    인터페이스만 모방한다.
    """

    def __init__(self, path: Path):
        self._path = str(path)
        self._container = av.open(self._path)
        self._stream = self._container.streams.video[0]
        self._iter = self._container.decode(video=0)
        self._opened = True

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._opened:
            return False, None
        try:
            frame = next(self._iter)
        except (StopIteration, av.error.EOFError):
            return False, None
        return True, frame.to_ndarray(format="bgr24")

    def set(self, prop: int, value: float) -> bool:
        if prop == cv2.CAP_PROP_POS_FRAMES and int(value) == 0:
            self._container.seek(0)
            self._iter = self._container.decode(video=0)
            return True
        return False

    def isOpened(self) -> bool:
        return self._opened

    def release(self) -> None:
        if self._opened:
            self._container.close()
            self._opened = False


def _load_episode_rows(root: Path) -> pd.DataFrame:
    paths = sorted((root / "meta" / "episodes").glob("chunk-*/file-*.parquet"))
    if not paths:
        raise FileNotFoundError(f"episode metadata parquet not found under {root / 'meta' / 'episodes'}")
    return pd.concat([pd.read_parquet(path) for path in paths], ignore_index=True).sort_values("episode_index")


def _load_info(root: Path) -> dict:
    return json.loads((root / "meta" / "info.json").read_text())


def _video_keys(info: dict, selected: list[str] | None) -> list[str]:
    keys = [
        key
        for key, value in info.get("features", {}).items()
        if key.startswith("observation.images.") and value.get("dtype") == "video"
    ]
    if selected:
        selected_set = set(selected)
        keys = [key for key in keys if key.removeprefix("observation.images.") in selected_set or key in selected_set]
    if not keys:
        raise ValueError("No video camera features found in dataset")
    return keys


def _video_path(root: Path, row: pd.Series, key: str) -> Path:
    chunk = int(row[f"videos/{key}/chunk_index"])
    file_index = int(row[f"videos/{key}/file_index"])
    return root / "videos" / key / f"chunk-{chunk:03d}" / f"file-{file_index:03d}.mp4"


def _read_frame_loop(cap: _Capture, fallback_shape: tuple[int, int]) -> np.ndarray:
    """영상이 끝나면 처음으로 되감아 루프 재생. 그래도 실패하면 검은 프레임."""
    ok, frame = cap.read()
    if ok and frame is not None:
        return frame
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    ok, frame = cap.read()
    if ok and frame is not None:
        return frame
    height, width = fallback_shape
    return np.zeros((height, width, 3), dtype=np.uint8)


def _read_frame_once(cap: _Capture, fallback_shape: tuple[int, int]) -> np.ndarray:
    ok, frame = cap.read()
    if ok and frame is not None:
        return frame
    height, width = fallback_shape
    return np.zeros((height, width, 3), dtype=np.uint8)


def _label_frame(frame: np.ndarray, text: str) -> np.ndarray:
    cv2.rectangle(frame, (0, 0), (frame.shape[1], 30), (0, 0, 0), -1)
    cv2.putText(frame, text, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return frame


def _make_mosaic(frames: list[np.ndarray], labels: list[str], width_each: int) -> np.ndarray:
    resized = []
    for frame, label in zip(frames, labels, strict=True):
        ratio = width_each / frame.shape[1]
        resized_frame = cv2.resize(frame, (width_each, int(frame.shape[0] * ratio)))
        resized.append(_label_frame(resized_frame, label))
    max_height = max(frame.shape[0] for frame in resized)
    padded = []
    for frame in resized:
        if frame.shape[0] < max_height:
            pad = np.zeros((max_height - frame.shape[0], frame.shape[1], 3), dtype=np.uint8)
            frame = np.vstack([frame, pad])
        padded.append(frame)
    return np.hstack(padded)


def _overlay_status(
    image: np.ndarray,
    repo_id: str,
    episode: int,
    ordinal: int,
    total: int,
    length: int,
    marked: bool,
    paused: bool,
) -> np.ndarray:
    status = "DELETE MARKED" if marked else "keep"
    pause_text = "paused" if paused else "playing"
    lines = [
        f"{repo_id} | episode {episode} ({ordinal + 1}/{total}) | frames={length} | {status} | {pause_text}",
        "keys: d mark+next | u unmark | n next | p prev | r replay | space pause | m motor replay | q finish",
    ]
    overlay = image.copy()
    cv2.rectangle(overlay, (0, 0), (image.shape[1], 58), (0, 0, 0), -1)
    for idx, line in enumerate(lines):
        color = (80, 220, 255) if idx == 0 and marked else (255, 255, 255)
        cv2.putText(overlay, line, (10, 22 + idx * 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 1, cv2.LINE_AA)
    return overlay


def _open_captures(root: Path, row: pd.Series, keys: list[str]) -> list[_Capture]:
    captures: list[_Capture] = []
    missing = []
    for key in keys:
        path = _video_path(root, row, key)
        if not path.exists():
            missing.append(str(path))
            continue
        try:
            cap = _Capture(path)
        except av.error.FFmpegError as exc:
            missing.append(f"{path} ({exc})")
            continue
        captures.append(cap)
    if missing:
        for cap in captures:
            cap.release()
        raise FileNotFoundError("video open failed:\n" + "\n".join(missing))
    return captures


def _release(captures: list[_Capture]) -> None:
    for cap in captures:
        cap.release()


def _run_physical_replay(command_template: str, episode: int) -> None:
    if not command_template:
        print("[info] physical replay command is not configured. Use 25_review_dataset.sh or --physical-replay-command.")
        return
    command = command_template.format(episode=episode)
    print()
    print("[physical replay] 실제 follower arm이 움직입니다.")
    print(f"Running: {command}")
    subprocess.run(command, shell=True, check=False)
    print("[physical replay] finished; press any key in the review window.")


def _read_terminal_key(prompt: str) -> str:
    if not sys.stdin.isatty():
        return input(prompt).strip().lower()

    print(prompt, end="", flush=True)
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        first = sys.stdin.read(1)
        if first == "\x1b":
            second = sys.stdin.read(1)
            third = sys.stdin.read(1) if second == "[" else ""
            raw = first + second + third
        else:
            raw = first
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    print()

    mapping = {
        "\x1b[C": "n",  # right arrow
        "\x1b[D": "p",  # left arrow
        "\r": "n",
        "\n": "n",
        " ": "r",
        "\x1b": "q",
    }
    return mapping.get(raw, raw.strip().lower())


def _has_display_env() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _has_gui() -> bool:
    """Return True only when OpenCV GUI windows are likely to work.

    Checking DISPLAY/WAYLAND_DISPLAY is not enough on Jupyter or SSH hosts:
    OpenCV can abort the whole process if Qt cannot connect to the display.
    Probe in a child process so auto mode can safely fall back to terminal.
    """
    if not _has_display_env():
        return False
    if os.environ.get("LEROBOT_REVIEW_SKIP_GUI_PROBE") == "1":
        return True

    code = (
        "import cv2, numpy as np; "
        "cv2.namedWindow('__lerobot_review_probe__', cv2.WINDOW_NORMAL); "
        "cv2.imshow('__lerobot_review_probe__', np.zeros((8, 8, 3), dtype=np.uint8)); "
        "cv2.waitKey(1); "
        "cv2.destroyAllWindows()"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
            check=False,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    return result.returncode == 0


def _episode_data_path(root: Path, row: pd.Series) -> Path:
    chunk = int(row["data/chunk_index"])
    file_index = int(row["data/file_index"])
    return root / "data" / f"chunk-{chunk:03d}" / f"file-{file_index:03d}.parquet"


def _format_vector(values: np.ndarray) -> str:
    return "[" + ", ".join(f"{float(value):7.2f}" for value in values.reshape(-1)) + "]"


def _print_episode_summary(root: Path, row: pd.Series) -> None:
    data_path = _episode_data_path(root, row)
    df = pd.read_parquet(data_path, columns=["action", "observation.state", "timestamp"])
    actions = np.stack(df["action"].to_numpy())
    states = np.stack(df["observation.state"].to_numpy())
    duration = float(df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]) if len(df) > 1 else 0.0
    actual_hz = (len(df) - 1) / duration if duration > 0 else 0.0
    print(f"  duration={duration:.2f}s actual_hz={actual_hz:.2f}")
    print(f"  first_state:  {_format_vector(states[0])}")
    print(f"  last_state:   {_format_vector(states[-1])}")
    print(f"  action_span:  {_format_vector(actions.max(axis=0) - actions.min(axis=0))}")
    print(f"  state_span:   {_format_vector(states.max(axis=0) - states.min(axis=0))}")


def _html_video_src(html_path: Path, video_path: Path) -> str:
    rel = os.path.relpath(video_path, start=html_path.parent)
    rel = rel.replace(os.sep, "/")
    return quote(posixpath.normpath(rel), safe="/.")


def _write_episode_html(
    root: Path,
    row: pd.Series,
    repo_id: str,
    camera_keys: list[str],
    html_path: Path,
) -> None:
    episode = int(row["episode_index"])
    length = int(row["length"])
    cards = []
    for key in camera_keys:
        label = key.removeprefix("observation.images.")
        video_path = _video_path(root, row, key)
        src = _html_video_src(html_path, video_path)
        cards.append(
            f"""
            <section class="camera">
              <h2>{html.escape(label)}</h2>
              <video controls loop muted preload="metadata" src="{src}"></video>
              <p>{html.escape(str(video_path))}</p>
            </section>
            """
        )

    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(
        f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>LeRobot review episode {episode}</title>
  <style>
    :root {{
      color-scheme: dark;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #111;
      color: #f4f4f4;
    }}
    body {{
      margin: 0;
      padding: 18px;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px 18px;
      align-items: baseline;
      margin-bottom: 14px;
    }}
    h1 {{
      margin: 0;
      font-size: 20px;
      font-weight: 650;
    }}
    .meta {{
      color: #bbb;
      font-size: 14px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 12px;
    }}
    .camera {{
      min-width: 0;
      border: 1px solid #333;
      border-radius: 6px;
      padding: 10px;
      background: #181818;
    }}
    h2 {{
      margin: 0 0 8px;
      font-size: 15px;
      font-weight: 600;
    }}
    video {{
      display: block;
      width: 100%;
      max-height: 58vh;
      background: #000;
    }}
    p {{
      margin: 8px 0 0;
      color: #aaa;
      font-size: 12px;
      overflow-wrap: anywhere;
    }}
  </style>
</head>
<body>
  <header>
    <h1>{html.escape(repo_id)} / episode {episode}</h1>
    <div class="meta">frames={length}</div>
  </header>
  <main class="grid">
    {''.join(cards)}
  </main>
</body>
</html>
""",
        encoding="utf-8",
    )


def _sample_contact_sheet(
    root: Path,
    row: pd.Series,
    camera_keys: list[str],
    width_each: int,
    sample_count: int,
) -> np.ndarray:
    length = int(row["length"])
    target_indices = sorted(set(np.linspace(0, max(0, length - 1), num=max(1, sample_count), dtype=int).tolist()))
    camera_labels = [key.removeprefix("observation.images.") for key in camera_keys]
    captures = _open_captures(root, row, camera_keys)
    rows = []
    try:
        target_pos = 0
        last_target = target_indices[-1]
        for frame_index in range(last_target + 1):
            frames = [_read_frame_once(cap, (480, 640)) for cap in captures]
            if frame_index == target_indices[target_pos]:
                labels = [f"{label} f={frame_index}" for label in camera_labels]
                rows.append(_make_mosaic(frames, labels, width_each))
                target_pos += 1
                if target_pos >= len(target_indices):
                    break
    finally:
        _release(captures)

    if not rows:
        rows.append(np.zeros((120, width_each * len(camera_keys), 3), dtype=np.uint8))

    max_width = max(row_image.shape[1] for row_image in rows)
    padded = []
    for row_image in rows:
        if row_image.shape[1] < max_width:
            pad = np.zeros((row_image.shape[0], max_width - row_image.shape[1], 3), dtype=np.uint8)
            row_image = np.hstack([row_image, pad])
        padded.append(row_image)
    return np.vstack(padded)


def review_episode_terminal(
    root: Path,
    repo_id: str,
    row: pd.Series,
    ordinal: int,
    total: int,
    camera_keys: list[str],
    marked_delete: set[int],
    width_each: int,
    physical_replay_command: str,
    review_dir: Path,
    sample_count: int,
    write_html: bool,
) -> str:
    episode = int(row["episode_index"])
    length = int(row["length"])
    review_dir.mkdir(parents=True, exist_ok=True)
    image_path = review_dir / f"episode_{episode:06d}.jpg"
    html_path = review_dir / f"episode_{episode:06d}.html"
    image = _sample_contact_sheet(root, row, camera_keys, width_each, sample_count)
    status = "DELETE MARKED" if episode in marked_delete else "keep"
    image = _overlay_status(
        image,
        repo_id=repo_id,
        episode=episode,
        ordinal=ordinal,
        total=total,
        length=length,
        marked=episode in marked_delete,
        paused=False,
    )
    cv2.imwrite(str(image_path), image)
    if write_html:
        _write_episode_html(root, row, repo_id, camera_keys, html_path)

    while True:
        print()
        print(f"[episode {episode} ({ordinal + 1}/{total})] frames={length} status={status}")
        print(f"  contact_sheet image: {image_path.resolve()}")
        if write_html:
            print(f"  video review html : {html_path.resolve()}")
        _print_episode_summary(root, row)
        command = _read_terminal_key(
            "command [→ next, ← prev, d delete, r/Space replay view, m LeRobot physical replay, q finish]: "
        )
        if command == "":
            command = "n"
        if command == "d":
            marked_delete.add(episode)
            return "next"
        if command == "u":
            marked_delete.discard(episode)
            status = "keep"
            continue
        if command in {"n", "next"}:
            return "next"
        if command in {"p", "prev"}:
            return "prev"
        if command in {"r", "replay", " "}:
            continue
        if command == "m":
            _run_physical_replay(physical_replay_command, episode)
            continue
        if command in {"q", "quit", "esc"}:
            return "quit"
        print(f"[warn] unknown command: {command}")


def review_episode(
    root: Path,
    repo_id: str,
    row: pd.Series,
    ordinal: int,
    total: int,
    camera_keys: list[str],
    marked_delete: set[int],
    width_each: int,
    speed: float,
    physical_replay_command: str,
) -> str:
    episode = int(row["episode_index"])
    length = int(row["length"])
    camera_labels = [key.removeprefix("observation.images.") for key in camera_keys]
    delay_ms = max(1, int(1000 / max(1.0, 30.0 * speed)))

    while True:
        captures = _open_captures(root, row, camera_keys)
        paused = False
        command = ""
        while True:
            frames = [_read_frame_loop(cap, (480, 640)) for cap in captures]
            image = _make_mosaic(frames, camera_labels, width_each)
            image = _overlay_status(
                image,
                repo_id=repo_id,
                episode=episode,
                ordinal=ordinal,
                total=total,
                length=length,
                marked=episode in marked_delete,
                paused=paused,
            )
            cv2.imshow("LeRobot dataset review", image)
            raw_key = cv2.waitKey(0 if paused else delay_ms) & 0xFF
            # 대문자(Caps Lock) 키도 받아주기 위해 알파벳은 lowercase로 정규화.
            if 0x41 <= raw_key <= 0x5A:  # 'A'-'Z'
                key = raw_key + 0x20  # to lowercase
            else:
                key = raw_key

            if key in {255, 0xFF}:
                continue
            if key in {ord(" "), ord("k")}:
                paused = not paused
            elif key in {ord("d")}:
                marked_delete.add(episode)
                command = "next"
                break
            elif key in {ord("u")}:
                marked_delete.discard(episode)
            elif key in {ord("n"), 13, 10, 83}:
                command = "next"
                break
            elif key in {ord("p"), 81}:
                command = "prev"
                break
            elif key in {ord("r")}:
                command = "replay"
                break
            elif key in {ord("m")}:
                cv2.destroyWindow("LeRobot dataset review")
                _run_physical_replay(physical_replay_command, episode)
                command = "replay"
                break
            elif key in {ord("q"), 27}:
                command = "quit"
                break
        _release(captures)
        if command == "replay":
            continue
        return command


def _apply_delete(repo_id: str, root: Path, episodes: list[int], new_repo_id: str | None) -> None:
    if new_repo_id:
        output_root = root.parent / new_repo_id.split("/")[-1]
        output_repo_id = new_repo_id
        dataset = LeRobotDataset(repo_id=repo_id, root=root)
        delete_episodes(dataset, episode_indices=episodes, output_dir=output_root, repo_id=output_repo_id)
        print(f"[done] saved filtered dataset: {output_root}")
        return

    backup = root.with_name(f"{root.name}_old_review_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    print(f"[backup] {root} -> {backup}")
    shutil.move(str(root), str(backup))
    dataset = LeRobotDataset(repo_id=repo_id, root=backup)
    delete_episodes(dataset, episode_indices=episodes, output_dir=root, repo_id=repo_id)
    print(f"[done] rewritten dataset: {root}")
    print(f"[backup] original kept at: {backup}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--start-episode", type=int, default=0)
    parser.add_argument("--cameras", nargs="*", default=None, help="camera names, e.g. front wrist_left")
    parser.add_argument("--width-each", type=int, default=420)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--mode", choices=["auto", "gui", "terminal"], default="auto")
    parser.add_argument("--review-dir", default="outputs/dataset_review")
    parser.add_argument("--contact-samples", type=int, default=5)
    parser.add_argument(
        "--no-html",
        action="store_true",
        help="terminal mode에서 카메라 mp4를 나란히 보는 HTML 파일 생성을 끕니다",
    )
    parser.add_argument("--physical-replay-command", default="")
    parser.add_argument("--new-repo-id", default=None, help="write filtered dataset to a new repo id instead of in-place")
    parser.add_argument("--no-apply", action="store_true", help="only print delete list; do not rewrite dataset")
    args = parser.parse_args()

    root = Path(args.root).expanduser()
    info = _load_info(root)
    rows = _load_episode_rows(root)
    camera_keys = _video_keys(info, args.cameras)
    episode_indices = [int(value) for value in rows["episode_index"].tolist()]
    if not episode_indices:
        raise ValueError("dataset has no episodes")

    start_idx = 0
    if args.start_episode in episode_indices:
        start_idx = episode_indices.index(args.start_episode)

    marked_delete: set[int] = set()
    use_terminal = args.mode == "terminal" or (args.mode == "auto" and not _has_gui())
    review_dir = Path(args.review_dir).expanduser() / args.repo_id.replace("/", "__")
    if use_terminal:
        print("[mode] terminal review mode")
        print(f"[mode] contact sheets will be written to: {review_dir}")
        if not args.no_html:
            print("[mode] side-by-side video HTML files will also be written there")
    else:
        print("[mode] gui review mode")

    idx = start_idx
    try:
        while 0 <= idx < len(rows):
            if use_terminal:
                command = review_episode_terminal(
                    root=root,
                    repo_id=args.repo_id,
                    row=rows.iloc[idx],
                    ordinal=idx,
                    total=len(rows),
                    camera_keys=camera_keys,
                    marked_delete=marked_delete,
                    width_each=args.width_each,
                    physical_replay_command=args.physical_replay_command,
                    review_dir=review_dir,
                    sample_count=args.contact_samples,
                    write_html=not args.no_html,
                )
            else:
                command = review_episode(
                    root=root,
                    repo_id=args.repo_id,
                    row=rows.iloc[idx],
                    ordinal=idx,
                    total=len(rows),
                    camera_keys=camera_keys,
                    marked_delete=marked_delete,
                    width_each=args.width_each,
                    speed=args.speed,
                    physical_replay_command=args.physical_replay_command,
                )
            if command == "next":
                idx += 1
            elif command == "prev":
                idx = max(0, idx - 1)
            elif command == "quit":
                break
            else:
                idx += 1
    finally:
        if not use_terminal:
            cv2.destroyAllWindows()

    if not marked_delete:
        print("[done] 삭제 표시한 episode가 없습니다.")
        return

    episodes = sorted(marked_delete)
    print()
    print(f"[delete candidates] {episodes}")
    if args.no_apply:
        print("[no-apply] dataset을 변경하지 않았습니다.")
        return

    confirm = input("LeRobot delete_episodes로 위 episode를 삭제하려면 DELETE 를 입력하세요: ").strip()
    if confirm != "DELETE":
        print("[abort] dataset을 변경하지 않았습니다.")
        return

    _apply_delete(args.repo_id, root, episodes, args.new_repo_id)


if __name__ == "__main__":
    main()
