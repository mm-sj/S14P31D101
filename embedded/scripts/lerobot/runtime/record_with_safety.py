#!/usr/bin/env python3

from __future__ import annotations

from gripper_safety import apply_gripper_safety_patch
from lerobot.scripts.lerobot_record import main


if __name__ == "__main__":
    apply_gripper_safety_patch()
    main()
