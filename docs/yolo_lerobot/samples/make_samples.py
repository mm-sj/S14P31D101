#!/usr/bin/env python3
"""Phase 1 시각 검토용 sample 생성기.

3개 dataset의 첫 프레임을 추출해 다음 비교 PNG를 만든다:
  1. 원본 (front + wrist)
  2. yolov8n.pt detection overlay (어떤 COCO class가 잡히는지)
  3. yolov8n-seg.pt segmentation mask overlay
  4. ROI 후보 박스 overlay
  5. ROI 외부 단색 fill 결과 (PoC 실제 학습 입력 모양)

그리고 buds_left_la1 front 첫 30프레임으로 ROI-masked clip mp4 1개 저장.
"""
from __future__ import annotations

import json
from pathlib import Path

import av
import cv2
import numpy as np
from ultralytics import YOLO

LEROBOT_ROOT = Path.home() / ".cache" / "huggingface" / "lerobot"
OUT = Path(__file__).resolve().parent
DET_MODEL = Path("/home/gunho/project/2_em/embedded/yolov8n.pt")
SEG_MODEL = Path("/home/gunho/project/2_em/embedded/yolov8n-seg.pt")

DATASETS = [
    ("buds_left_la1", "ssafy-d101/buds_left_la1",
        ["observation.images.front", "observation.images.wrist_left"]),
    ("card_left_fix_o1", "ssafy-d101/card_left_fix_o1.bak.20260512",
        ["observation.images.front", "observation.images.wrist_left"]),
    ("kboard_bimanual_o1", "ssafy-d101/kboard_create_bimanual_o1",
        ["observation.images.left_front", "observation.images.left_wrist",
         "observation.images.right_wrist"]),
]

# 480x640 기준 ROI 후보 (B1 + 2~5행 보존 ≈ x=80..640, y=80..400 영역에서
# 실제 작업물체가 가장 자주 위치하는 중앙 사각형)
ROI_CANDIDATE = {"x": 120, "y": 80, "w": 400, "h": 320}  # 640x480 가정


def read_first_frame(mp4: Path) -> np.ndarray | None:
    with av.open(str(mp4)) as container:
        stream = container.streams.video[0]
        for frame in container.decode(stream):
            return frame.to_ndarray(format="bgr24")
    return None


def read_n_frames(mp4: Path, n: int) -> list[np.ndarray]:
    frames: list[np.ndarray] = []
    with av.open(str(mp4)) as container:
        stream = container.streams.video[0]
        for frame in container.decode(stream):
            frames.append(frame.to_ndarray(format="bgr24"))
            if len(frames) >= n:
                break
    return frames


def draw_det(img: np.ndarray, model: YOLO, conf: float = 0.25) -> tuple[np.ndarray, list[dict]]:
    res = model(img, conf=conf, verbose=False, device="cpu")
    out = img.copy()
    hits: list[dict] = []
    if not res or res[0].boxes is None:
        return out, hits
    names = model.names
    for box in res[0].boxes:
        x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
        cls_id = int(box.cls[0])
        c = float(box.conf[0])
        label = f"{names[cls_id]} {c:.2f}"
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 255, 0), 2)
        cv2.putText(out, label, (x1, max(0, y1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        hits.append({"class": names[cls_id], "conf": round(c, 3)})
    return out, hits


def draw_seg(img: np.ndarray, model: YOLO, conf: float = 0.25) -> tuple[np.ndarray, list[dict]]:
    res = model(img, conf=conf, verbose=False, device="cpu")
    out = img.copy()
    hits: list[dict] = []
    if not res or res[0].masks is None:
        return out, hits
    masks = res[0].masks.data.cpu().numpy()  # (N, H, W)
    boxes = res[0].boxes
    names = model.names
    overlay = out.copy()
    rng = np.random.RandomState(42)
    for i, m in enumerate(masks):
        mask = (m > 0.5).astype(np.uint8)
        mask = cv2.resize(mask, (out.shape[1], out.shape[0]),
                          interpolation=cv2.INTER_NEAREST)
        color = rng.randint(60, 255, size=3).tolist()
        overlay[mask > 0] = (np.array(color) * 0.5 +
                             overlay[mask > 0] * 0.5).astype(np.uint8)
        cls_id = int(boxes.cls[i])
        c = float(boxes.conf[i])
        x1, y1, x2, y2 = map(int, boxes.xyxy[i].tolist())
        label = f"{names[cls_id]} {c:.2f}"
        cv2.putText(overlay, label, (x1, max(0, y1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)
        hits.append({"class": names[cls_id], "conf": round(c, 3)})
    return overlay, hits


def draw_roi_overlay(img: np.ndarray, roi: dict) -> np.ndarray:
    out = img.copy()
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    # 외부 영역 반투명 빨강 (확인용)
    shade = out.copy()
    shade[:y, :] = (0, 0, 200)
    shade[y + h:, :] = (0, 0, 200)
    shade[y:y + h, :x] = (0, 0, 200)
    shade[y:y + h, x + w:] = (0, 0, 200)
    out = cv2.addWeighted(out, 0.5, shade, 0.5, 0)
    # ROI 박스 테두리
    cv2.rectangle(out, (x, y), (x + w, y + h), (0, 255, 255), 2)
    cv2.putText(out, f"ROI {w}x{h} @({x},{y})", (x, max(0, y - 6)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
    return out


def apply_roi_mask(img: np.ndarray, roi: dict, fill=(0, 0, 0)) -> np.ndarray:
    out = np.full_like(img, fill, dtype=np.uint8)
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    out[y:y + h, x:x + w] = img[y:y + h, x:x + w]
    return out


def make_grid(panels: list[tuple[str, np.ndarray]], cols: int = 3) -> np.ndarray:
    h, w = panels[0][1].shape[:2]
    rows = (len(panels) + cols - 1) // cols
    canvas = np.zeros((rows * (h + 30), cols * w, 3), dtype=np.uint8)
    for i, (title, img) in enumerate(panels):
        r, c = divmod(i, cols)
        y0 = r * (h + 30)
        cv2.putText(canvas, title, (c * w + 8, y0 + 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        canvas[y0 + 30:y0 + 30 + h, c * w:c * w + w] = img
    return canvas


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    det = YOLO(str(DET_MODEL))
    seg = YOLO(str(SEG_MODEL))
    summary: dict = {}

    for tag, repo, cams in DATASETS:
        ds_root = LEROBOT_ROOT / repo
        if not ds_root.exists():
            print(f"[skip] {tag}: {ds_root} not found")
            continue
        print(f"[{tag}] ds_root={ds_root}")
        summary[tag] = {}
        for cam in cams:
            mp4 = next((ds_root / "videos" / cam / "chunk-000").glob("file-*.mp4"), None)
            if mp4 is None:
                print(f"  [skip] {cam}: no mp4")
                continue
            frame = read_first_frame(mp4)
            if frame is None:
                print(f"  [skip] {cam}: decode failed")
                continue
            h, w = frame.shape[:2]
            print(f"  [{cam}] {w}x{h}  {mp4.name}")

            # 1) 원본 저장
            base = OUT / f"{tag}__{cam.split('.')[-1]}"
            cv2.imwrite(str(base.with_suffix(".raw.png")), frame)

            # 2) YOLO det
            det_img, det_hits = draw_det(frame, det)
            cv2.imwrite(str(base.with_suffix(".det.png")), det_img)

            # 3) YOLO seg
            seg_img, seg_hits = draw_seg(frame, seg)
            cv2.imwrite(str(base.with_suffix(".seg.png")), seg_img)

            # 4) ROI overlay + 5) ROI mask 적용 (front-류 카메라만)
            is_front = "front" in cam
            if is_front and h == 480 and w == 640:
                roi_overlay = draw_roi_overlay(frame, ROI_CANDIDATE)
                roi_applied = apply_roi_mask(frame, ROI_CANDIDATE)
                cv2.imwrite(str(base.with_suffix(".roi_overlay.png")), roi_overlay)
                cv2.imwrite(str(base.with_suffix(".roi_masked.png")), roi_applied)
                grid = make_grid([
                    ("raw", frame),
                    ("yolov8n det (COCO)", det_img),
                    ("yolov8n-seg (COCO)", seg_img),
                    ("ROI candidate", roi_overlay),
                    ("ROI-masked (PoC input)", roi_applied),
                ], cols=3)
                cv2.imwrite(str(base.with_suffix(".compare.png")), grid)

            summary[tag][cam] = {
                "mp4": str(mp4.relative_to(LEROBOT_ROOT)),
                "shape": [h, w],
                "det_hits": det_hits,
                "seg_hits": seg_hits,
            }

    # 6) buds_left_la1 front 30프레임 ROI-masked clip mp4
    buds_front = LEROBOT_ROOT / "ssafy-d101/buds_left_la1/videos/observation.images.front/chunk-000/file-000.mp4"
    if buds_front.exists():
        frames = read_n_frames(buds_front, 30)
        if frames and frames[0].shape[:2] == (480, 640):
            masked = [apply_roi_mask(f, ROI_CANDIDATE) for f in frames]
            out_mp4 = OUT / "buds_left_la1__front_30f_roi_masked.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(out_mp4), fourcc, 30.0, (640, 480))
            for fr in masked:
                vw.write(fr)
            vw.release()
            print(f"[clip] {out_mp4} ({len(masked)} frames)")

    (OUT / "samples_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n[done] outputs under {OUT}")


if __name__ == "__main__":
    main()
