#!/usr/bin/env python3
"""x86 워크트리(camera_daemon 미가동) 전용 record entrypoint.

record_with_safety.py 와 patch 호출 set 은 동일하되, `apply_camera_daemon_patch()`
한 가지만 의도적으로 제외한다. 그 patch 는 LeRobot 의 `make_cameras_from_configs`
를 가로채 모든 카메라를 `vision.lerobot_camera_adapter.ShmCameraAdapter` 로 강제
swap 하는데, SHM 의 원본은 jetson 표준 `vision/camera_daemon.py` (j1.sh / j2.sh
가 자동 기동) 이다. 사용자 x86 노트북 워크트리(1_em/2_em/3_em) 는 camera_daemon
을 띄우지 않으므로 SHM 부재로 10s timeout 후 RuntimeError 로 죽는다.

선택은 `embedded/scripts/lerobot/32_run_policy.sh` 의 BASE_CMD 가
`${EMBEDDED_RECORD_RUNTIME:-record_with_safety}.py` 로 분기. 머신별 값은
`~/.config/lerobot/host.local.env` (gitignored) 에 보관 — x86 노트북에는
`EMBEDDED_RECORD_RUNTIME=record_with_safety_local`, jetson 머신에서는 미설정
(또는 `record_with_safety`).

drift 주의: record_with_safety.py 에 새로운 `apply_*_patch()` 가 추가되면 아래
호출 목록에도 반영할지 검토. `apply_camera_daemon_patch` 만 제외하는 정책이
유일한 분기점이다.
"""

from __future__ import annotations

from apply_roi_patch import apply_roi_patch
from gripper_safety import apply_gripper_safety_patch
from lerobot.scripts import lerobot_record
from record_with_safety import (
    apply_act_queue_fastpath_patch,
    apply_calibration_auto_accept_patch,
    # apply_camera_daemon_patch,  # 의도적으로 호출하지 않음 — 모듈 함수는 그대로 살아 있다.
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
    # apply_camera_daemon_patch() 제외 — x86 워크트리는 camera_daemon 미가동.
    apply_frame_upload_patch()
    apply_rerecord_video_png_cleanup_patch()
    apply_startup_stale_png_cleanup_patch()
    apply_pil_load_truncated_images_patch()
    # S14P31D101-368: ROI dataset 학습 모델 추론 시 카메라 frame 에 동일 처리 적용.
    # env LEROBOT_ROI_ENABLE 안 켜져 있으면 no-op. 33_run_policy_roi.sh 가 set.
    apply_roi_patch()
    apply_realsense_max_age_patch()
    lerobot_record.main()
