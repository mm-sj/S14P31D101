"""Inference 시 카메라 frame에 ROI crop+resize 적용 (env-gated monkey-patch).

S14P31D101-368 Phase 4. Codex 6차 권고 (session `019e35ff-eddc-7ab1-8256-9c8122eef012`):
  - ROI dataset 으로 학습한 ACT 모델은 추론 시에도 동일 ROI 처리 필수
  - ShmCameraAdapter 내부 X, robot.get_observation() 이후 + LeRobot preprocessor 이전
  - env-gated hook (LEROBOT_ROI_ENABLE=true)

학습-추론 일관성:
  - train wrap (LeRobotDataset wrap) → embedded/scripts/lerobot/lib/roi_preprocess.crop_resize_chw_tensor
  - infer wrap (이 모듈)          → embedded/scripts/lerobot/lib/roi_preprocess.crop_resize_bgr_hwc_uint8
  - 둘 다 같은 cv2.INTER_LINEAR backend → byte-identical (golden frame test PSNR 60dB 검증됨)

사용 (32_run_policy.sh 또는 record_with_safety.py 시작 시 import):
    from apply_roi_patch import apply_roi_patch
    apply_roi_patch()  # env 안 켜졌으면 no-op

env 변수:
    LEROBOT_ROI_ENABLE=true              # ROI 적용 활성화
    LEROBOT_ROI_FRONT_KEYS=front,left_front  # 카메라 키 (default: front + left_front)

비교 환경:
    [모델 A 원본] LEROBOT_ROI_ENABLE=false  POLICY_REPO_ID=ssafy-d101/buds_left_la1to4_act_...
    [모델 B ROI ] LEROBOT_ROI_ENABLE=true   POLICY_REPO_ID=ssafy-d101/buds_left_lab1to4_roi_...
"""
from __future__ import annotations

import functools
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def _is_enabled() -> bool:
    return os.environ.get("LEROBOT_ROI_ENABLE", "").strip().lower() == "true"


def _front_keys() -> list[str]:
    raw = os.environ.get("LEROBOT_ROI_FRONT_KEYS", "front,left_front")
    return [k.strip() for k in raw.split(",") if k.strip()]


def _cam_mode() -> str:
    """LEROBOT_CAM_MODE env. roi-center (default), roi-half-left, roi-half-right.
    S14P31D101-368 Phase E."""
    return os.environ.get("LEROBOT_CAM_MODE", "roi-center").strip().lower()


# Phase E (사용자 결정 2026-05-18): 절반 ROI = roi-center 안에서 가로 절반 + 회전 + letterbox.
# ⚠️ 명명 = "사용자 기준" (카메라 시점과 좌우 반대):
#   사용자 왼팔 task  = 카메라 오른쪽 영역 (image x=320~560) + CW
#   사용자 오른팔 task = 카메라 왼쪽 영역 (image x=80~320) + CCW
HALF_ROI_LEFT = {"x": 320, "y": 80, "w": 240, "h": 360}   # 사용자 왼팔
HALF_ROI_RIGHT = {"x": 80, "y": 80, "w": 240, "h": 360}   # 사용자 오른팔
IMAGENET_MEAN_BGR_TUPLE = (103, 116, 123)  # BGR


def _half_crop_rotate_letterbox(frame, side: str, target_hw=(480, 640)):
    """절반 ROI crop → 90° 회전 → letterbox (ImageNet mean padding).

    side (사용자 기준):
      'left'  = 사용자 왼팔 = image right + CW
      'right' = 사용자 오른팔 = image left + CCW
    """
    import cv2
    import numpy as np
    roi = HALF_ROI_LEFT if side == "left" else HALF_ROI_RIGHT
    rx, ry, rw, rh = roi["x"], roi["y"], roi["w"], roi["h"]
    cropped = frame[ry:ry + rh, rx:rx + rw]   # 240×360 (세로형)
    rotated = cv2.rotate(
        cropped,
        # 사용자 왼팔 = CW, 사용자 오른팔 = CCW
        cv2.ROTATE_90_CLOCKWISE if side == "left" else cv2.ROTATE_90_COUNTERCLOCKWISE,
    )  # 360×240 (가로형)
    th, tw = target_hw
    h, w = rotated.shape[:2]
    scale = min(tw / w, th / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(rotated, (new_w, new_h), cv2.INTER_LINEAR)
    out = np.full((th, tw, 3), IMAGENET_MEAN_BGR_TUPLE, dtype=np.uint8)
    y0, x0 = (th - new_h) // 2, (tw - new_w) // 2
    out[y0:y0 + new_h, x0:x0 + new_w] = resized
    return out


def apply_roi_patch() -> bool:
    """LeRobot robot 클래스 get_observation 에 ROI hook 항상 설치.

    ENABLE/CAM_MODE 는 patched 함수가 매 호출마다 env 에서 평가 → hot-swap 대응.
    apply_roi_patch() 자체는 module load 시점에 한 번만 호출되어도 OK
    (이후 LEROBOT_ROI_ENABLE/LEROBOT_CAM_MODE 가 동적으로 바뀌어도 즉시 반영).

    Returns:
        True if patch was applied, False if target robot class not found.
    """
    # roi_preprocess 모듈 import (같은 디렉토리의 lib/ 하위)
    lib_path = Path(__file__).resolve().parent.parent / "lib"
    if str(lib_path) not in sys.path:
        sys.path.insert(0, str(lib_path))

    import numpy as np  # noqa: E402
    from roi_preprocess import (   # noqa: E402
        crop_resize_bgr_hwc_uint8,
        DEFAULT_ROI,
        DEFAULT_TARGET_HW,
    )

    # 어떤 robot class 든 get_observation 가지면 patch 가능하지만,
    # 본 sprint 검증 대상은 SOFollower (단팔) + BiSoFollower (양팔).
    target_classes: list[type] = []
    try:
        from lerobot.robots.so_follower.so_follower import SOFollower
        target_classes.append(SOFollower)
    except ImportError:
        pass
    try:
        from lerobot.robots.bi_so_follower.bi_so_follower import BiSoFollower
        target_classes.append(BiSoFollower)
    except ImportError:
        pass

    if not target_classes:
        logger.warning("[roi_patch] target robot class 못 찾음 (SOFollower / BiSoFollower)")
        return False

    def _should_apply(cam_key: str) -> bool:
        """cam_key 가 front 카메라인지 — front_keys 는 매번 env 에서 평가."""
        short = cam_key.rsplit(".", 1)[-1].lower()
        return any(fk.lower() in short for fk in _front_keys())

    def _process(frame):
        """현재 cam_mode 에 따라 frame 처리 — env 매번 평가 (hot-swap 대응)."""
        cam_mode_now = _cam_mode()
        if cam_mode_now == "roi-center":
            return crop_resize_bgr_hwc_uint8(frame)
        if cam_mode_now == "roi-half-left":
            return _half_crop_rotate_letterbox(frame, "left")
        if cam_mode_now == "roi-half-right":
            return _half_crop_rotate_letterbox(frame, "right")
        # unknown mode → roi-center fallback
        logger.warning(f"[roi_patch] unknown LEROBOT_CAM_MODE={cam_mode_now!r}, fallback to roi-center")
        return crop_resize_bgr_hwc_uint8(frame)

    _debug_dump_count: dict[str, int] = {}

    def _maybe_dump_debug(cam_key: str, raw, processed) -> None:
        """LEROBOT_ROI_DEBUG_DUMP_DIR 박혀있으면 raw + ROI frame 처음 N번 PNG 저장.

        시각 비교용. 운영 영향 0 (env unset 시 즉시 return).
        ShmCameraAdapter 가 RGB 로 return → cv2.imwrite 직전 BGR reverse.
        """
        dump_dir = os.environ.get("LEROBOT_ROI_DEBUG_DUMP_DIR", "").strip()
        if not dump_dir:
            return
        try:
            max_count = int(os.environ.get("LEROBOT_ROI_DEBUG_DUMP_MAX", "3") or "3")
        except ValueError:
            max_count = 3
        count = _debug_dump_count.get(cam_key, 0)
        if count >= max_count:
            return
        try:
            import cv2
            import time
            safe_key = cam_key.replace(".", "_").replace("/", "_")
            ts = time.strftime("%H%M%S")
            Path(dump_dir).mkdir(parents=True, exist_ok=True)
            raw_bgr = raw[..., ::-1] if raw.ndim == 3 and raw.shape[2] == 3 else raw
            proc_bgr = processed[..., ::-1] if processed.ndim == 3 and processed.shape[2] == 3 else processed
            raw_path = Path(dump_dir) / f"{ts}_{safe_key}_{count:02d}_raw.png"
            roi_path = Path(dump_dir) / f"{ts}_{safe_key}_{count:02d}_roi.png"
            cv2.imwrite(str(raw_path), raw_bgr)
            cv2.imwrite(str(roi_path), proc_bgr)
            try:
                combined = cv2.hconcat([raw_bgr, proc_bgr])
                comb_path = Path(dump_dir) / f"{ts}_{safe_key}_{count:02d}_combined.png"
                cv2.imwrite(str(comb_path), combined)
            except Exception:
                pass
            print(
                f"[roi_debug] {cam_key} #{count}: raw{raw.shape} → roi{processed.shape}  "
                f"→ {raw_path.name} / {roi_path.name}",
                flush=True,
            )
            _debug_dump_count[cam_key] = count + 1
        except Exception as exc:
            logger.warning(f"[roi_debug] dump failed for {cam_key}: {exc}")

    for cls in target_classes:
        if getattr(cls, "_roi_patched", False):
            continue
        original = cls.get_observation

        @functools.wraps(original)
        def patched(self, _orig=original):
            obs = _orig(self)
            if not isinstance(obs, dict):
                return obs
            # ROI enable 은 매 호출마다 env 평가 (hot-swap 대응).
            if not _is_enabled():
                return obs
            for cam_key in list(obs.keys()):
                val = obs[cam_key]
                if not isinstance(val, np.ndarray):
                    continue
                if val.ndim != 3 or val.shape[2] != 3:
                    continue
                if _should_apply(cam_key):
                    processed = _process(val)
                    _maybe_dump_debug(cam_key, val, processed)
                    obs[cam_key] = processed
            return obs

        cls.get_observation = patched
        cls._roi_patched = True

    msg = (f"[roi_patch] ✓ installed (dynamic ROI gated by env)  "
           f"classes={[c.__name__ for c in target_classes]}  "
           f"current: cam_mode={_cam_mode()} enabled={_is_enabled()}")
    print(msg, flush=True)
    logger.info(msg)
    return True


if __name__ == "__main__":
    # sanity test
    os.environ["LEROBOT_ROI_ENABLE"] = "true"
    applied = apply_roi_patch()
    print(f"sanity: applied={applied}")
    # 더 깊은 테스트는 실제 robot 인스턴스에서 진행 (Phase 4 실 검증)
