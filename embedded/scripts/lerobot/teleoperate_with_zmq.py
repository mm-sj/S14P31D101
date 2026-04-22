#!/usr/bin/env python3

from __future__ import annotations

import sys

# lerobot-teleoperate 경로는 ZMQCameraConfig 를 import하지 않아 `type: zmq` 등록이 빠집니다.
# LeRobot 업그레이드 시 해당 import 경로가 바뀌면 이 래퍼도 같이 확인해야 합니다.
from lerobot.cameras.zmq.configuration_zmq import ZMQCameraConfig  # noqa: F401
from lerobot.robots.so_follower.so_follower import SOFollower
from lerobot.scripts.lerobot_teleoperate import main
from lerobot.teleoperators.so_leader.so_leader import SOLeader


def _patch_noninteractive_calibration(cls):
    original_calibrate = cls.calibrate

    def patched_calibrate(self):  # noqa: ANN001
        if sys.stdin.isatty():
            return original_calibrate(self)

        if self.calibration:
            print(
                f"[info] non-interactive 실행이므로 calibration 프롬프트를 생략하고 "
                f"{self.id} calibration 파일을 모터에 다시 씁니다.",
                file=sys.stderr,
            )
            self.bus.write_calibration(self.calibration)
            return

        raise RuntimeError(
            f"{self.id} calibration mismatch/no file 상태인데 non-interactive 실행이라 "
            "프롬프트를 진행할 수 없습니다. 먼저 check_hw.sh 또는 calibrate_side.sh 로 "
            "calibration을 맞춘 뒤 다시 시도하세요."
        )

    cls.calibrate = patched_calibrate


_patch_noninteractive_calibration(SOLeader)
_patch_noninteractive_calibration(SOFollower)


if __name__ == "__main__":
    main()
