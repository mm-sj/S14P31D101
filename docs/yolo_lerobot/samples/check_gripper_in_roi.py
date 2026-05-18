#!/usr/bin/env python3
"""모든 episode 시작/끝 프레임에 ROI 박스를 overlay 한 grid PNG.

목적: 그리퍼·작업물체가 ROI 안에 항상 들어오는지 사람이 한눈에 시각 검토.
(자동 detection은 그리퍼가 COCO에 없어 신뢰 불가 — 시각 확인이 가장 정확.)
"""
from __future__ import annotations
from pathlib import Path
import av
import cv2
import numpy as np

SAMPLES = Path(__file__).resolve().parent
DS_FRONT = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000")
ROI = (80, 80, 480, 360)


def read_first_last_frames(mp4: Path) -> tuple[np.ndarray, np.ndarray]:
    """첫 프레임 + 마지막 프레임 (av 디코딩, 마지막은 끝까지 순회)."""
    first = None
    last = None
    with av.open(str(mp4)) as c:
        for fr in c.decode(c.streams.video[0]):
            arr = fr.to_ndarray(format="bgr24")
            if first is None:
                first = arr
            last = arr
    return first, last


def annotate(img: np.ndarray, text: str) -> np.ndarray:
    out = img.copy()
    rx, ry, rw, rh = ROI
    cv2.rectangle(out, (rx, ry), (rx + rw, ry + rh), (0, 255, 255), 2)
    cv2.putText(out, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX,
                0.45, (0, 255, 255), 1)
    return out


def main():
    mp4_files = sorted(DS_FRONT.glob("file-*.mp4"))
    print(f"[info] {len(mp4_files)} episodes")
    rows: list[np.ndarray] = []
    for mp4 in mp4_files:
        ep = int(mp4.stem.split("-")[1])
        first, last = read_first_last_frames(mp4)
        a = annotate(first, f"ep{ep} first")
        b = annotate(last, f"ep{ep} last")
        rows.append(np.hstack([a, b]))
    grid = np.vstack(rows)
    out = SAMPLES / "gripper_in_roi_grid.png"
    cv2.imwrite(str(out), grid)
    print(f"[saved] {out}  ({grid.shape[1]}x{grid.shape[0]})")


if __name__ == "__main__":
    main()
