#!/usr/bin/env python
import argparse
import json
import logging
import time
from pathlib import Path
import sys

# Embedded directory
ROOT_DIR = Path(__file__).resolve().parents[2]
RUNTIME_DIR = ROOT_DIR / "scripts" / "lerobot" / "runtime"

# Path 설정 (lerobot 및 로컬 모듈 참조용)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("follower_rest")

def get_robot_port(side: str):
    return f"/dev/so101_{side}"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=["left", "right"], required=True)
    parser.add_argument("--capture", action="store_true", help="현재 자세를 캡처하여 저장합니다.")
    parser.add_argument(
        "--kind",
        choices=["rest", "done"],
        default="rest",
        help="rest=idle 자세 (기본, 시연 시작 자세) / done=task 종료 자세 (ACT 마지막 자세)",
    )
    args = parser.parse_args()

    port = get_robot_port(args.side)
    rest_path = ROOT_DIR / "config" / "lerobot" / f"follower_{args.side}_{args.kind}_pose.json"

    # SOFollower 초기화
    from lerobot.robots.so_follower.so_follower import SOFollower
    from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
    
    # Calibration 폴더 경로 설정
    cal_dir = ROOT_DIR / "calibration" / "lerobot" / "shared" / "robots" / "so_follower"
    
    config = SOFollowerRobotConfig(
        id=args.side,
        port=port, 
        calibration_dir=cal_dir,
        disable_torque_on_disconnect=False
    )
    # 캘리브레이션 미스매치 자동 해결 패치 (파일 기반으로 모터 영점 강제 설정)
    original_calibrate = SOFollower.calibrate
    def patched_calibrate(self):
        if self.calibration:
            logger.info(f"🛠️ [cal-fix] 미스매치 감지: {self.id} 캘리브레이션 파일을 모터에 강제 적용합니다.")
            self.bus.write_calibration(self.calibration)
            return
        return original_calibrate(self)
    SOFollower.calibrate = patched_calibrate

    robot = SOFollower(config)
    # calibrate=True 로 설정하여 패치된 로직이 작동하게 함
    robot.connect(calibrate=True)
    
    try:
        if args.capture:
            logger.info(f"🔓 [{args.side}] 토크를 해제합니다. 원하는 자세를 잡고 ENTER를 누르세요...")
            robot.bus.disable_torque()
            input(">> 자세를 잡은 뒤 [ENTER]를 누르면 저장됩니다...")
            
            # 토크 켜기 전 Snap-back 방지를 위해 현재 위치로 Goal 동기화
            # (normalize=False 로 원본 데이터 직접 정렬)
            raw_current = robot.bus.sync_read("Present_Position", normalize=False)
            robot.bus.sync_write("Goal_Position", raw_current, normalize=False)
            
            logger.info("⚡ 토크 재활성화 및 위치 고정...")
            robot.bus.enable_torque()
            time.sleep(0.5)
            
            current = robot.bus.sync_read("Present_Position")
            logger.info(f"📸 캡처된 각도: {current}")
            pose_data = {f"{k}.pos": round(float(v), 3) for k, v in current.items()}
            
            # 기존 파일 로드 또는 새 구조 생성
            if rest_path.exists():
                with open(rest_path, "r") as f:
                    data = json.load(f)
            else:
                data = {"pose": {}, "move_duration_s": 2.0}
            
            data["pose"] = pose_data
            
            with open(rest_path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            
            logger.info(f"✅ 자세 저장 완료: {rest_path}")
            logger.info("⚡ 다시 토크를 활성화합니다.")
            robot.bus.enable_torque()
            
        else:
            # 이동 모드
            if not rest_path.exists():
                logger.error(f"❌ 저장된 자세 파일이 없습니다: {rest_path}\n--capture 먼저 실행하세요.")
                return

            with open(rest_path, "r") as f:
                data = json.load(f)
            target = {k.removesuffix(".pos"): float(v) for k, v in data["pose"].items()}

            logger.info("⚡ 토크 활성화 및 이동 준비...")
            # 이동 시작 전에도 Snap-back 방지
            raw_current = robot.bus.sync_read("Present_Position", normalize=False)
            robot.bus.sync_write("Goal_Position", raw_current, normalize=False)
            robot.bus.enable_torque()
            time.sleep(0.5)
            
            current = robot.bus.sync_read("Present_Position")
            common = [k for k in target if k in current]
            
            duration_s = data.get("move_duration_s", 2.0)
            steps = int(duration_s * 30)
            logger.info(f"🔄 저장된 자세로 이동 중... ({duration_s}초)")
            
            for i in range(1, steps + 1):
                t = i / steps
                smooth = t * t * (3.0 - 2.0 * t)
                goal = {k: float(current[k]) + (target[k] - float(current[k])) * smooth for k in common}
                robot.bus.sync_write("Goal_Position", goal)
                time.sleep(duration_s / steps)
            
            time.sleep(0.5)
            robot.bus.sync_write("Goal_Position", target)
            logger.info("✅ 이동 완료!")

    finally:
        robot.disconnect()

if __name__ == "__main__":
    main()
