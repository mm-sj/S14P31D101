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


def apply_roi_patch() -> bool:
    """env LEROBOT_ROI_ENABLE=true 면 LeRobot robot 클래스 get_observation 에 ROI hook 적용.

    Returns:
        True if patch was applied, False if env not set (no-op).
    """
    if not _is_enabled():
        return False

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

    front_keys = _front_keys()

    def _should_apply(cam_key: str) -> bool:
        """cam_key 가 front 카메라인지. 'front' / 'left_front' / 'observation.images.front' 모두 cover."""
        short = cam_key.rsplit(".", 1)[-1].lower()
        return any(fk.lower() in short for fk in front_keys)

    for cls in target_classes:
        if getattr(cls, "_roi_patched", False):
            continue
        original = cls.get_observation

        @functools.wraps(original)
        def patched(self, _orig=original):
            obs = _orig(self)
            if not isinstance(obs, dict):
                return obs
            for cam_key in list(obs.keys()):
                val = obs[cam_key]
                if not isinstance(val, np.ndarray):
                    continue
                if val.ndim != 3 or val.shape[2] != 3:
                    continue  # image가 아닌 다른 ndarray (joint state 등)
                if _should_apply(cam_key):
                    new = crop_resize_bgr_hwc_uint8(val)
                    obs[cam_key] = new
            return obs

        cls.get_observation = patched
        cls._roi_patched = True

    msg = (f"[roi_patch] ✓ active  front_keys={front_keys}  "
           f"ROI={DEFAULT_ROI}  target={DEFAULT_TARGET_HW}  "
           f"classes={[c.__name__ for c in target_classes]}")
    print(msg, flush=True)
    logger.info(msg)
    return True


if __name__ == "__main__":
    # sanity test
    os.environ["LEROBOT_ROI_ENABLE"] = "true"
    applied = apply_roi_patch()
    print(f"sanity: applied={applied}")
    # 더 깊은 테스트는 실제 robot 인스턴스에서 진행 (Phase 4 실 검증)
