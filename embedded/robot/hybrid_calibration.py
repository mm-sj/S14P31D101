"""카메라 좌표계 → 로봇 베이스 프레임 extrinsic 캘리브레이션.

robot.calibration 의 re-export stub.
로직 본체는 calibration.py 에 있으며, hybrid_arm_controller 가 이 모듈에서 임포트한다.

CLI 사용법:
    uv run python -m robot.hybrid_calibration --collect
    uv run python -m robot.hybrid_calibration --verify
    uv run python -m robot.hybrid_calibration --test 0.12 0.05 0.55

    # calibration.py 를 직접 써도 동일:
    uv run python -m robot.calibration --collect
"""
from robot.calibration import (  # noqa: F401
    CameraRobotCalibration,
    DEFAULT_CALIB_PATH,
    fk_end_effector,
)

if __name__ == "__main__":
    # robot.calibration CLI 를 그대로 위임한다
    import runpy
    runpy.run_module("robot.calibration", run_name="__main__", alter_sys=True)
