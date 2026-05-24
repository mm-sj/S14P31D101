import subprocess
import os
import signal
import sys
import time
import argparse

def run_process(name, command, cwd=None, env=None, use_uv=True):
    """프로세스를 실행하고 핸들을 반환"""
    cmd = command
    if use_uv:
        cmd = f"uv run {command}"
    # POSIX 셸에서만 exec 적용 — bash→uv→python 계층 제거로 os.killpg 가 python 에 직통.
    # Windows cmd 에는 exec 명령이 없어 그대로 붙이면 깨짐 (S14P31D101-362 의 exec 추가 보완).
    if os.name != 'nt':
        cmd = f"exec {cmd}"

    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    
    print(f"[{name}] 실행: {cmd}")
    return subprocess.Popen(
        cmd,
        shell=True,
        cwd=cwd,
        env=full_env,
        start_new_session=(os.name != 'nt'),
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
    )

def main():
    parser = argparse.ArgumentParser(description="Jabis 좌우 개별 장비 제어 마스터")
    parser.add_argument("--node", required=True, choices=["j1", "j2", "all"], help="실행 노드")
    parser.add_argument("--backend-ip", default="127.0.0.1", help="백엔드 IP")
    
    # 🔌 1호기 장비 제어
    parser.add_argument("--top-cam", choices=["on", "off"], default="on")
    parser.add_argument("--front-cam", choices=["on", "off"], default="on")
    parser.add_argument("--touch-panel", choices=["on", "off"], default="on")
    parser.add_argument("--speaker-and-mic", choices=["on", "off"], default="on")
    
    # 🦾 2호기 장비 제어 (좌우 개별)
    parser.add_argument("--left-arm", choices=["on", "off"], default="on")
    parser.add_argument("--right-arm", choices=["on", "off"], default="on")
    parser.add_argument("--left-arm-cam", choices=["on", "off"], default="on")
    parser.add_argument("--right-arm-cam", choices=["on", "off"], default="on")
    
    parser.add_argument("--mock-all", action="store_true", help="전체 시뮬레이션 모드")
    parser.add_argument("--mock-mode", action="store_true",
                        help="BE mock_generator 전체 활성화 (m.sh 전용). j1/j2.sh 에서는 절대 켜지 말 것.")
    parser.add_argument("--posture-config", choices=["prod", "test"], default="prod",
                        help="거북목 감지 설정 (prod=30분, test=10초)")
    
    args = parser.parse_args()

    if args.mock_all:
        args.top_cam = args.front_cam = args.touch_panel = args.speaker_and_mic = "off"
        args.left_arm = args.right_arm = args.left_arm_cam = args.right_arm_cam = "off"

    policy_daemon_enabled = os.getenv("POLICY_DAEMON", "off").lower() == "on"

    # camera_daemon 이 wrist/D456 을 점유하고 SHM 으로 모든 소비자에 배포하므로
    # POLICY_DAEMON=on 이어도 wrist_to_server 는 공존 가능 — 강제 off 잔재 제거.

    # 백엔드 시뮬레이터에 전달할 환경 변수
    # MOCK_MODE: m.sh 만 true. j1/j2.sh 운영 실행에선 false → BE mock_generator 전체 비활성화.
    common_env = {
        "BACKEND_HOST": args.backend_ip,
        "MOCK_MODE": "true" if args.mock_mode else "false",
        "MOCK_TOP_CAM": "true" if args.top_cam == "off" else "false",
        "MOCK_FRONT_CAM": "true" if args.front_cam == "off" else "false",
        "MOCK_TOUCH": "true" if args.touch_panel == "off" else "false",
        "MOCK_VOICE": "true" if args.speaker_and_mic == "off" else "false",
        "MOCK_LEFT_ARM": "true" if args.left_arm == "off" else "false",
        "MOCK_RIGHT_ARM": "true" if args.right_arm == "off" else "false",
        "MOCK_LEFT_ARM_CAM": "true" if args.left_arm_cam == "off" else "false",
        "MOCK_RIGHT_ARM_CAM": "true" if args.right_arm_cam == "off" else "false",
        "POLICY_DAEMON": "on" if policy_daemon_enabled else "off",
    }

    processes = []

    try:
        # --- 1호기 가동 ---
        if args.node in ["j1", "all"]:
            # 1호기는 D405 소비자가 vision_to_server 하나뿐이고 PostureEngine 이
            # depth 데이터를 직접 써야 하므로 camera_daemon 중계 없이 직접 점유.
            # (2호기와 달리 외부 노출 / 동시 소비자 없음)
            if args.speaker_and_mic == "on":
                voice_cmd = "python main.py"
                if args.touch_panel == "off": voice_cmd += " --lcd-port none"
                processes.append(run_process("Voice-System", voice_cmd, cwd="embedded", env=common_env))

            if args.front_cam == "on":
                vi_cmd = f"python scripts/vision_to_server.py --be-url http://{args.backend_ip}:8000"
                if args.posture_config == "test":
                    vi_cmd += " --config config/posture_thresholds_test.yaml"
                processes.append(run_process("Vision-System", vi_cmd, cwd="embedded", env=common_env))

            # D456 (2호기) 프레임을 1호기에서 YOLO 처리 — 2호기 camera_daemon 이 있어야 유효.
            if args.left_arm_cam == "on" or args.right_arm_cam == "on":
                ty_cmd = f"python scripts/top_yolo_runner.py --be-url http://{args.backend_ip}:8000 --fps 15"
                processes.append(run_process("Top-YOLO-Runner", ty_cmd, cwd="embedded", env=common_env))

        # --- 2호기 가동 ---
        if args.node in ["j2", "all"]:
            processes.append(run_process("Backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000", cwd="be", env=common_env))

            # camera_daemon 먼저 — wrist_to_server / policy_daemon 이 SHM 에 의존.
            # 2호기 카메라 (D456 + wrist L/R) 모두 점유. WS 8001 에서 D456 외부 노출.
            # 실제 카메라가 있을 때만 기동 — mock 모드(PC)에서는 스킵.
            if args.left_arm_cam == "on" or args.right_arm_cam == "on":
                cd_cmd = "python -m vision.camera_daemon --config config/cameras/cameras_jetson_two.yaml"
                processes.append(run_process("Camera-Daemon-J2", cd_cmd, cwd="embedded", env=common_env))
                time.sleep(2)  # SHM 초기화 시간

            # 하나라도 실제 팔을 쓴다면 로봇 서버 가동
            if args.left_arm == "on" or args.right_arm == "on":
                if common_env["POLICY_DAEMON"].lower() == "on":
                    d_cmd = "python scripts/lerobot/runtime/policy_daemon.py"
                    processes.append(run_process("Policy-Daemon", d_cmd, cwd="embedded", env=common_env))

                r_cmd = "python network/server.py"
                # TODO: server.py에서 개별 팔 비활성화 인자를 지원하면 여기서 전달
                processes.append(run_process("Robot-Server", r_cmd, cwd="embedded", env=common_env))

            # 손목 카메라 sender (BE MJPEG /api/vision/upload/arm-{left,right})
            if args.left_arm_cam == "on" or args.right_arm_cam == "on":
                w_cmd = f"python scripts/wrist_to_server.py --be-url http://{args.backend_ip}:8000"
                processes.append(run_process("Wrist-Sender", w_cmd, cwd="embedded", env=common_env))

            fe_env = {**common_env, "VITE_LOCAL": "true"}
            processes.append(run_process("Frontend", "npm run dev", cwd="fe", env=fe_env, use_uv=False))

        print(f"\n✅ {args.node.upper()} 가동 중... (종료: Ctrl+C)")
        while True: time.sleep(1)

    except KeyboardInterrupt:
        print("\n🛑 종료 중...")
    finally:
        if os.name == 'nt':
            for p in processes:
                try:
                    subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
                except Exception:
                    pass
        else:
            for p in processes:
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                except Exception:
                    pass
            # 최대 8초 대기 (policy_daemon 로봇 disconnect 포함)
            deadline = time.time() + 8
            alive = list(processes)
            while alive and time.time() < deadline:
                alive = [p for p in alive if p.poll() is None]
                if alive:
                    time.sleep(0.2)
            # 잔존 프로세스 강제 종료
            for p in alive:
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                except Exception:
                    pass
        print("👋 정리 완료.")

if __name__ == "__main__":
    main()
