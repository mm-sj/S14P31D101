#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from pathlib import Path


def update_file(path: Path, mode: int) -> None:
    data = json.loads(path.read_text())
    if "gripper" not in data:
        raise RuntimeError(f"'gripper' key가 없습니다: {path}")
    before = data["gripper"].get("drive_mode")
    data["gripper"]["drive_mode"] = mode
    path.write_text(json.dumps(data, indent=4) + "\n")
    print(f"[done] {path}")
    print(f"       gripper.drive_mode: {before} -> {mode}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Calibration JSON의 gripper.drive_mode를 0/1로 바꿉니다."
    )
    parser.add_argument("--file", action="append", required=True, help="대상 calibration json")
    parser.add_argument("--mode", type=int, choices=[0, 1], required=True, help="0=normal, 1=inverted")
    args = parser.parse_args()

    for file_str in args.file:
        path = Path(file_str).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        update_file(path, args.mode)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
