#!/usr/bin/env python3
"""28_record_bimanual_task_session.sh 전용 lerobot-record wrapper.

`BiSOFollower` 는 내부적으로 `SOFollower` 두 인스턴스(self.left_arm/self.right_arm)
를 묶는 구조라(lerobot/robots/bi_so_follower/bi_so_follower.py), `SOFollower.*`
monkey-patch 가 양팔 모두에 자연스럽게 적용된다. 따라서 record_with_safety_local
의 patch 세트(노트북 워크트리 = camera_daemon 미가동)를 그대로 적용해 단일팔
23 흐름과 동일한 조작감/안정성 보장.

drift 주의: record_with_safety.py 에 새로운 apply_*_patch() 가 추가되면 아래
호출 목록 동기화 필요. `apply_camera_daemon_patch` 는 노트북 워크트리에서 SHM
부재로 죽으므로 의도적으로 제외 — record_with_safety_local.py 와 동일 정책.

RealSense `read_latest` stale frame 임계는 apply_realsense_max_age_patch 로
환경변수 REALSENSE_MAX_AGE_MS (default 2000ms) 제어. bimanual get_observation
이 left/right 직렬 처리라 default 500ms 가 빠듯한 케이스 회피용.
"""

from __future__ import annotations

from gripper_safety import apply_gripper_safety_patch
from lerobot.scripts import lerobot_record
from record_with_safety import (
    apply_act_queue_fastpath_patch,
    apply_calibration_auto_accept_patch,
    # apply_camera_daemon_patch,  # 의도적으로 호출하지 않음 — 노트북 워크트리는 camera_daemon 미가동.
    apply_frame_upload_patch,
    apply_goal_sync_on_enable_torque_patch,
    apply_keep_torque_on_disconnect_patch,
    apply_pil_load_truncated_images_patch,
    apply_realsense_max_age_patch,
    apply_record_timing_patch,
    apply_rerecord_video_png_cleanup_patch,
    apply_startup_stale_png_cleanup_patch,
)


if __name__ == "__main__":
    apply_calibration_auto_accept_patch()
    apply_keep_torque_on_disconnect_patch()
    apply_goal_sync_on_enable_torque_patch()
    apply_gripper_safety_patch()
    apply_act_queue_fastpath_patch()
    apply_record_timing_patch()
    # apply_camera_daemon_patch() 제외 — 노트북 워크트리는 SHM 부재.
    apply_frame_upload_patch()
    apply_rerecord_video_png_cleanup_patch()
    apply_startup_stale_png_cleanup_patch()
    apply_pil_load_truncated_images_patch()
    apply_realsense_max_age_patch()
    lerobot_record.main()
