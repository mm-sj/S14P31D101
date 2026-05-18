"""LeRobot v3 dataset 의 rerecord(←) 잔재 잉여 영상 사후 복구 도구.

원인: LeRobotDataset.clear_episode_buffer (lerobot_dataset.py:1598) 가
self.meta.image_keys 만 순회해서 dtype='video' 카메라의 PNG 디렉토리가
rerecord 시점에 안 지워진다. 다음 → 저장 시 encode_video_frames 가
디렉토리를 glob 하여 잉여 PNG 까지 인코딩하므로 mp4 에 영상 잉여분이
박히고 to_timestamp 도 그만큼 길어진다.

복구: 각 episode 의 video slice [from_ts, from_ts+length/fps] 안에서
앞 length 프레임만 추출해 재인코딩하고 file_index 별로 concat 하여
원본 mp4 를 대체한다. meta/episodes/*.parquet 의 from/to_timestamp 도
새 값으로 갱신한다.

사용법:
    python repair_rerecord_video_extras.py <dataset_dir> [--dry-run] [--no-swap]
    python repair_rerecord_video_extras.py ~/.cache/huggingface/lerobot/ssafy-d101/buds_left_fix_o2
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from fractions import Fraction
from pathlib import Path

import av
import pandas as pd

LOGGER = logging.getLogger("repair_rerecord")


def _read_info(dataset_dir: Path) -> dict:
    return json.loads((dataset_dir / "meta" / "info.json").read_text())


def _video_keys_from_info(info: dict) -> list[str]:
    return [k for k, ft in info["features"].items() if ft.get("dtype") == "video"]


def _load_episodes(dataset_dir: Path) -> tuple[pd.DataFrame, list[Path]]:
    files = sorted((dataset_dir / "meta" / "episodes").rglob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no meta/episodes/*.parquet in {dataset_dir}")
    df = pd.concat([pd.read_parquet(p) for p in files], ignore_index=True)
    df = df.sort_values("episode_index").reset_index(drop=True)
    return df, files


def _video_path(dataset_dir: Path, vkey: str, chunk_idx: int, file_idx: int) -> Path:
    return dataset_dir / "videos" / vkey / f"chunk-{chunk_idx:03d}" / f"file-{file_idx:03d}.mp4"


def _extract_episode(src_mp4: Path, dst_mp4: Path, start_frame: int, length: int, fps: int) -> int:
    """src_mp4 의 frame [start_frame, start_frame+length) 만 새 mp4 로 재인코딩.
    LeRobot encode_video_frames 와 동일한 패턴: PIL Image -> av.VideoFrame.from_image.
    """
    dst_mp4.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    options = {"crf": "30", "preset": "12", "g": "2"}
    with av.open(str(src_mp4)) as in_c:
        in_s = in_c.streams.video[0]
        w, h = in_s.codec_context.width, in_s.codec_context.height
        with av.open(str(dst_mp4), "w") as out_c:
            out_s = out_c.add_stream("libsvtav1", fps, options=options)
            out_s.pix_fmt = "yuv420p"
            out_s.width = w
            out_s.height = h
            end_frame_excl = start_frame + length
            count = 0
            for frame in in_c.decode(in_s):
                if count >= end_frame_excl:
                    break
                if count >= start_frame:
                    img = frame.to_image()
                    nf = av.VideoFrame.from_image(img)
                    pkt = out_s.encode(nf)
                    if pkt:
                        out_c.mux(pkt)
                    written += 1
                count += 1
            pkt = out_s.encode()  # flush
            if pkt:
                out_c.mux(pkt)
    return written


def _concat_episodes(parts: list[Path], dst_mp4: Path, fps: int) -> int:
    """parts 의 mp4 를 디코드/재인코드하여 dst_mp4 로 합친다.
    stream copy 가 안전하지 않을 수 있어 (extradata, GOP 정렬) 재인코딩으로 통일.
    """
    dst_mp4.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    options = {"crf": "30", "preset": "12", "g": "2"}
    out_c = None
    out_s = None
    try:
        for idx, p in enumerate(parts):
            with av.open(str(p)) as in_c:
                in_s = in_c.streams.video[0]
                if out_c is None:
                    out_c = av.open(str(dst_mp4), "w")
                    out_s = out_c.add_stream("libsvtav1", fps, options=options)
                    out_s.pix_fmt = "yuv420p"
                    out_s.width = in_s.codec_context.width
                    out_s.height = in_s.codec_context.height
                for frame in in_c.decode(in_s):
                    img = frame.to_image()
                    nf = av.VideoFrame.from_image(img)
                    pkt = out_s.encode(nf)
                    if pkt:
                        out_c.mux(pkt)
                    total += 1
        pkt = out_s.encode()
        if pkt:
            out_c.mux(pkt)
    finally:
        if out_c is not None:
            out_c.close()
    return total


def _verify(mp4: Path, expected_frames: int) -> tuple[bool, dict]:
    """디코드해서 실제 프레임 수가 기대치와 일치하는지 확인."""
    n = 0
    width = height = 0
    codec = pix_fmt = ""
    with av.open(str(mp4)) as c:
        s = c.streams.video[0]
        width, height = s.codec_context.width, s.codec_context.height
        codec = s.codec_context.codec.name
        pix_fmt = s.codec_context.pix_fmt
        for _ in c.decode(s):
            n += 1
    info = {"frames": n, "width": width, "height": height, "codec": codec, "pix_fmt": pix_fmt}
    return n == expected_frames, info


def repair(dataset_dir: Path, dry_run: bool = False, swap: bool = True) -> int:
    info = _read_info(dataset_dir)
    fps = int(info["fps"])
    vkeys = _video_keys_from_info(info)
    if not vkeys:
        LOGGER.info("no video keys; nothing to do")
        return 0
    df, ep_files = _load_episodes(dataset_dir)

    LOGGER.info("dataset=%s  episodes=%d  video_keys=%s  fps=%d",
                dataset_dir.name, len(df), vkeys, fps)

    work_root = dataset_dir / ".repair_tmp"
    if work_root.exists():
        shutil.rmtree(work_root)
    work_root.mkdir(parents=True, exist_ok=True)

    # 1) 각 ep × 각 vkey 추출
    extracted: dict[tuple[str, int], Path] = {}
    for _, row in df.iterrows():
        ep = int(row["episode_index"])
        length = int(row["length"])
        for vkey in vkeys:
            from_ts = float(row[f"videos/{vkey}/from_timestamp"])
            chunk_idx = int(row[f"videos/{vkey}/chunk_index"])
            file_idx = int(row[f"videos/{vkey}/file_index"])
            start_frame = round(from_ts * fps)
            src = _video_path(dataset_dir, vkey, chunk_idx, file_idx)
            dst = work_root / vkey / f"ep{ep:06d}.mp4"
            t0 = time.time()
            wrote = _extract_episode(src, dst, start_frame, length, fps)
            dt = time.time() - t0
            LOGGER.info("  extract  %s  ep=%-3d  src=file-%03d  frames=%-4d  written=%-4d  %.1fs",
                        vkey, ep, file_idx, length, wrote, dt)
            assert wrote == length, f"ep {ep} {vkey}: wrote {wrote} != length {length}"
            extracted[(vkey, ep)] = dst

    # 2) file_index 별 ep 묶음 → concat
    # 각 vkey 별로 (chunk_idx, file_idx) -> [(ep, length)] 매핑
    files_groups: dict[tuple[str, int, int], list[tuple[int, int]]] = {}
    for _, row in df.iterrows():
        ep = int(row["episode_index"])
        length = int(row["length"])
        for vkey in vkeys:
            chunk_idx = int(row[f"videos/{vkey}/chunk_index"])
            file_idx = int(row[f"videos/{vkey}/file_index"])
            files_groups.setdefault((vkey, chunk_idx, file_idx), []).append((ep, length))

    new_files: dict[tuple[str, int, int], Path] = {}
    for (vkey, chunk_idx, file_idx), eps in sorted(files_groups.items()):
        eps_sorted = sorted(eps, key=lambda x: x[0])
        parts = [extracted[(vkey, ep)] for ep, _ in eps_sorted]
        expected = sum(L for _, L in eps_sorted)
        dst = work_root / vkey / f"chunk-{chunk_idx:03d}__file-{file_idx:03d}.new.mp4"
        t0 = time.time()
        total = _concat_episodes(parts, dst, fps)
        ok, vinfo = _verify(dst, expected)
        LOGGER.info("  concat   %s  chunk=%d file=%d  parts=%d  expected=%d  got=%d  %.1fs  ok=%s  %s",
                    vkey, chunk_idx, file_idx, len(parts), expected, total,
                    time.time() - t0, ok, vinfo)
        if not ok:
            raise RuntimeError(f"verify failed for {vkey} chunk={chunk_idx} file={file_idx}")
        new_files[(vkey, chunk_idx, file_idx)] = dst

    # 3) 새 from/to_timestamp 계산
    new_timestamps: dict[tuple[str, int], tuple[float, float]] = {}
    # 정렬 보장된 df 순회
    cumulative: dict[tuple[str, int, int], float] = {}
    for _, row in df.iterrows():
        ep = int(row["episode_index"])
        length = int(row["length"])
        for vkey in vkeys:
            chunk_idx = int(row[f"videos/{vkey}/chunk_index"])
            file_idx = int(row[f"videos/{vkey}/file_index"])
            key = (vkey, chunk_idx, file_idx)
            new_from = cumulative.get(key, 0.0)
            new_to = new_from + length / fps
            cumulative[key] = new_to
            new_timestamps[(vkey, ep)] = (new_from, new_to)

    if dry_run:
        LOGGER.info("dry-run: would swap %d mp4 files and update %d parquet rows",
                    len(new_files), len(df))
        return 0

    # 4) 영상 교체
    if swap:
        for (vkey, chunk_idx, file_idx), new_path in new_files.items():
            target = _video_path(dataset_dir, vkey, chunk_idx, file_idx)
            old = target.with_suffix(".mp4.preRepair.bak")
            if old.exists():
                old.unlink()
            shutil.move(str(target), str(old))
            shutil.move(str(new_path), str(target))
            LOGGER.info("  swap     %s  ->  %s  (old kept as %s)", new_path.name, target, old.name)

    # 5) parquet 갱신
    for ep_file in ep_files:
        edf = pd.read_parquet(ep_file)
        changed = False
        for vkey in vkeys:
            fcol = f"videos/{vkey}/from_timestamp"
            tcol = f"videos/{vkey}/to_timestamp"
            for i, row in edf.iterrows():
                ep = int(row["episode_index"])
                nf, nt = new_timestamps[(vkey, ep)]
                if abs(float(row[fcol]) - nf) > 1e-9 or abs(float(row[tcol]) - nt) > 1e-9:
                    edf.at[i, fcol] = nf
                    edf.at[i, tcol] = nt
                    changed = True
        if changed:
            tmp = ep_file.with_suffix(".parquet.tmp")
            edf.to_parquet(tmp)
            backup = ep_file.with_suffix(".parquet.preRepair.bak")
            if backup.exists():
                backup.unlink()
            shutil.move(str(ep_file), str(backup))
            shutil.move(str(tmp), str(ep_file))
            LOGGER.info("  parquet  %s  updated (backup: %s)", ep_file.name, backup.name)

    # 6) work_tmp 정리
    shutil.rmtree(work_root, ignore_errors=True)
    LOGGER.info("done.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dataset_dir", type=Path, help="path to dataset root (contains meta/, videos/, data/)")
    p.add_argument("--dry-run", action="store_true", help="run extract+concat+verify but do not swap or rewrite parquet")
    p.add_argument("--no-swap", action="store_true", help="rewrite parquet but keep old mp4 (debug)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("libav").setLevel(logging.ERROR)

    if not args.dataset_dir.exists():
        LOGGER.error("dataset not found: %s", args.dataset_dir)
        return 2
    return repair(args.dataset_dir, dry_run=args.dry_run, swap=not args.no_swap)


if __name__ == "__main__":
    sys.exit(main())
