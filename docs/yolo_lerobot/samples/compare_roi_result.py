#!/usr/bin/env python3
"""ROI crop+resize 결과 시각 점검.

buds_la1 file-000 episode (713 frames, 23.7s) 에서
시작/1/3/2/3/끝 frame 4장을 골라 (원본 vs ROI 결과) 좌우 비교.
"""
from __future__ import annotations
from pathlib import Path
import av
import cv2
import numpy as np

SAMPLES = Path(__file__).resolve().parent
SRC = Path("/home/gunho/.cache/huggingface/lerobot/ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4")
ROI_RESULT = SAMPLES / "buds_la1_file000__roi_4x3.mp4"
ROI = (80, 80, 480, 360)


def read_frames_at_indices(mp4: Path, indices: list[int]) -> list[np.ndarray]:
    frames: list[np.ndarray] = []
    with av.open(str(mp4)) as c:
        stream = c.streams.video[0]
        for i, fr in enumerate(c.decode(stream)):
            if i in indices:
                frames.append(fr.to_ndarray(format="bgr24"))
            if len(frames) == len(indices):
                break
    return frames


def main():
    # 모르긴 해도 단일 file이 713 frames
    sample_idx = [0, 200, 450, 700]

    src_frames = read_frames_at_indices(SRC, sample_idx)
    roi_frames = read_frames_at_indices(ROI_RESULT, sample_idx)

    panels: list[np.ndarray] = []
    rx, ry, rw, rh = ROI
    for i, (s, r) in enumerate(zip(src_frames, roi_frames)):
        annotated_src = s.copy()
        cv2.rectangle(annotated_src, (rx, ry), (rx + rw, ry + rh), (0, 255, 255), 2)
        cv2.putText(annotated_src, f"frame {sample_idx[i]} (raw + ROI box)", (8, 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        cv2.putText(r, f"frame {sample_idx[i]} (ROI crop+resize 480x640)",
                    (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        row = np.hstack([annotated_src, r])
        panels.append(row)

    grid = np.vstack(panels)
    out = SAMPLES / "compare_roi_result.png"
    cv2.imwrite(str(out), grid)
    print(f"[saved] {out}  ({grid.shape[1]}x{grid.shape[0]})")


if __name__ == "__main__":
    main()
