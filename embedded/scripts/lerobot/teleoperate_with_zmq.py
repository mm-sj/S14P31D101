#!/usr/bin/env python3

# lerobot-teleoperate 경로는 ZMQCameraConfig 를 import하지 않아 `type: zmq` 등록이 빠집니다.
# LeRobot 업그레이드 시 해당 import 경로가 바뀌면 이 래퍼도 같이 확인해야 합니다.
from lerobot.cameras.zmq.configuration_zmq import ZMQCameraConfig  # noqa: F401
from lerobot.scripts.lerobot_teleoperate import main


if __name__ == "__main__":
    main()
