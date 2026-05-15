"""LeRobot dataset 의 카메라 키 이름 일괄 rename.

문제 시나리오:
  record 스크립트가 옛날엔 wrist_left 키를 하드코딩해서 ARM_SIDE=right 로 녹화해도
  dataset 키는 wrist_left 였음. 이후 record 패치 (ARM_SIDE 분기) 적용되면 새 녹화는
  wrist_right 로 들어가지만 옛 dataset 은 wrist_left 그대로. 이 도구가 메타 4종을
  일괄 rename 해서 일관성 회복.

영향 받는 메타 4종:
  1. meta/info.json: features.observation.images.<old> 키
  2. meta/stats.json: observation.images.<old> 키
  3. data/chunk-*/file-*.parquet: observation.images.<old> 컬럼
  4. meta/episodes/chunk-*/file-*.parquet: videos/observation.images.<old>/*,
     stats/observation.images.<old>/* 컬럼
  5. videos/observation.images.<old>/ 디렉토리 → videos/observation.images.<new>/

사용:
  uv run python scripts/lerobot/rename_camera_key.py \
      ~/.cache/huggingface/lerobot/ssafy-d101/game_mode_o1 \
      --from wrist_left --to wrist_right --dry-run
  # 검증 후 --dry-run 빼고 재실행.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import pyarrow.parquet as pq
import pyarrow as pa


def rename_in_info_json(root: Path, old: str, new: str, dry_run: bool) -> bool:
    """meta/info.json 의 features key 와 video_path 안의 키 치환."""
    path = root / "meta" / "info.json"
    if not path.exists():
        logging.warning(f"  [info.json] 없음: {path}")
        return False
    info = json.loads(path.read_text())
    features = info.get("features", {})
    old_key = f"observation.images.{old}"
    new_key = f"observation.images.{new}"
    if old_key not in features:
        logging.info(f"  [info.json] {old_key} 키 없음 (이미 rename 됐거나 카메라 구성 다름) — skip")
        return False
    if new_key in features:
        logging.error(f"  [info.json] {new_key} 가 이미 존재 — 충돌, 중단")
        raise SystemExit(2)
    # dict insertion-order 보존
    new_features = {}
    for k, v in features.items():
        new_features[new_key if k == old_key else k] = v
    info["features"] = new_features
    if dry_run:
        logging.info(f"  [info.json] would rename: {old_key} → {new_key}")
    else:
        path.write_text(json.dumps(info, indent=4))
        logging.info(f"  [info.json] renamed: {old_key} → {new_key}")
    return True


def rename_in_stats_json(root: Path, old: str, new: str, dry_run: bool) -> bool:
    """meta/stats.json 의 키 치환."""
    path = root / "meta" / "stats.json"
    if not path.exists():
        logging.info(f"  [stats.json] 없음 — skip")
        return False
    stats = json.loads(path.read_text())
    old_key = f"observation.images.{old}"
    new_key = f"observation.images.{new}"
    if old_key not in stats:
        logging.info(f"  [stats.json] {old_key} 키 없음 — skip")
        return False
    if new_key in stats:
        logging.error(f"  [stats.json] {new_key} 가 이미 존재 — 충돌, 중단")
        raise SystemExit(2)
    new_stats = {}
    for k, v in stats.items():
        new_stats[new_key if k == old_key else k] = v
    if dry_run:
        logging.info(f"  [stats.json] would rename: {old_key} → {new_key}")
    else:
        path.write_text(json.dumps(new_stats, indent=4))
        logging.info(f"  [stats.json] renamed: {old_key} → {new_key}")
    return True


def rename_parquet_columns(path: Path, old: str, new: str, dry_run: bool) -> int:
    """parquet 파일 컬럼명 일괄 치환. obs.images.<old>* → obs.images.<new>*.

    또한 videos/observation.images.<old>/ 같은 경로 prefix 도 같이 치환 (episodes parquet).
    """
    table = pq.read_table(path)
    old_col = f"observation.images.{old}"
    new_col = f"observation.images.{new}"
    old_path_prefix = f"observation.images.{old}/"
    new_path_prefix = f"observation.images.{new}/"

    schema = table.schema
    rename_map = {}
    for field in schema:
        if field.name == old_col:
            rename_map[field.name] = new_col
        elif old_col + "/" in field.name or old_col + "." in field.name:
            # videos/observation.images.wrist_left/...  또는
            # stats/observation.images.wrist_left/...
            rename_map[field.name] = field.name.replace(old_col, new_col)
    if not rename_map:
        return 0
    if dry_run:
        for src, dst in rename_map.items():
            logging.info(f"    {path.name}: {src} → {dst}")
        return len(rename_map)
    new_columns = [rename_map.get(name, name) for name in schema.names]
    table = table.rename_columns(new_columns)
    pq.write_table(table, path)
    return len(rename_map)


def rename_in_data_parquets(root: Path, old: str, new: str, dry_run: bool) -> int:
    """data/chunk-*/file-*.parquet 일괄 rename."""
    paths = sorted((root / "data").rglob("file-*.parquet"))
    total = 0
    for p in paths:
        count = rename_parquet_columns(p, old, new, dry_run)
        if count:
            total += count
            verb = "would rename" if dry_run else "renamed"
            logging.info(f"  [data] {p.name}: {verb} {count} 컬럼")
    return total


def rename_in_episodes_parquets(root: Path, old: str, new: str, dry_run: bool) -> int:
    """meta/episodes/chunk-*/file-*.parquet 일괄 rename (videos/* + stats/* 컬럼)."""
    paths = sorted((root / "meta" / "episodes").rglob("file-*.parquet"))
    total = 0
    for p in paths:
        count = rename_parquet_columns(p, old, new, dry_run)
        if count:
            total += count
            verb = "would rename" if dry_run else "renamed"
            logging.info(f"  [episodes] {p.name}: {verb} {count} 컬럼")
    return total


def rename_videos_dir(root: Path, old: str, new: str, dry_run: bool) -> bool:
    """videos/observation.images.<old>/ → videos/observation.images.<new>/."""
    src = root / "videos" / f"observation.images.{old}"
    dst = root / "videos" / f"observation.images.{new}"
    if not src.exists():
        logging.info(f"  [videos] {src.name} 없음 — skip")
        return False
    if dst.exists():
        logging.error(f"  [videos] {dst.name} 가 이미 존재 — 충돌, 중단")
        raise SystemExit(2)
    if dry_run:
        logging.info(f"  [videos] would rename: {src.name} → {dst.name}")
    else:
        src.rename(dst)
        logging.info(f"  [videos] renamed: {src.name} → {dst.name}")
    return True


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dataset_root", type=Path, help="LeRobot dataset 루트 (예: ~/.cache/huggingface/lerobot/<ns>/<name>)")
    p.add_argument("--from", dest="old", required=True, help="원본 카메라 키 suffix (예: wrist_left)")
    p.add_argument("--to", dest="new", required=True, help="새 카메라 키 suffix (예: wrist_right)")
    p.add_argument("--dry-run", action="store_true", help="실제 수정 없이 변경 예정 항목만 출력")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    root = args.dataset_root.expanduser().resolve()
    if not root.exists():
        logging.error(f"dataset 루트 없음: {root}")
        return 2
    if args.old == args.new:
        logging.error("--from 과 --to 가 같습니다")
        return 2

    logging.info(f"[rename] {root}")
    logging.info(f"  observation.images.{args.old} → observation.images.{args.new}")
    if args.dry_run:
        logging.info("  (dry-run — 파일 수정 안 함)")

    rename_in_info_json(root, args.old, args.new, args.dry_run)
    rename_in_stats_json(root, args.old, args.new, args.dry_run)
    rename_in_data_parquets(root, args.old, args.new, args.dry_run)
    rename_in_episodes_parquets(root, args.old, args.new, args.dry_run)
    rename_videos_dir(root, args.old, args.new, args.dry_run)

    logging.info("[rename] 완료" + (" (dry-run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
