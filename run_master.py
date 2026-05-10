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
    
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    
    print(f"[{name}] 실행: {cmd}")
    return subprocess.Popen(
        cmd,
        shell=True,
        cwd=cwd,
        env=full_env,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
    )

def main():
    parser = argparse.ArgumentParser(description="Jabis 좌우 개별 장비 제어 마스터")
    parser.add_argument("--node", required=True, choices=["j1", "j2", "all"], help="실행 노드")
    parser.add_argument("--backend-ip", default="127.0.0.1", help="백엔드 IP")
    
    # 🔌 1호기 장비 제어
    parser.add_argument("--top-cam", choices=["on", "off"], default="off")
    parser.add_argument("--front-cam", choices=["on", "off"], default="on")
    parser.add_argument("--touch-panel", choices=["on", "off"], default="on")
    parser.add_argument("--speaker-and-mic", choices=["on", "off"], default="on")
    
    # 🦾 2호기 장비 제어 (좌우 개별)
    parser.add_argument("--left-arm", choices=["on", "off"], default="on")
    parser.add_argument("--right-arm", choices=["on", "off"], default="on")
    parser.add_argument("--left-arm-cam", choices=["on", "off"], default="on")
    parser.add_argument("--right-arm-cam", choices=["on", "off"], default="on")
    
    parser.add_argument("--mock-all", action="store_true", help="전체 시뮬레이션 모드")
    
    args = parser.parse_args()

    if args.mock_all:
        args.top_cam = args.front_cam = args.touch_panel = args.speaker_and_mic = "off"
        args.left_arm = args.right_arm = args.left_arm_cam = args.right_arm_cam = "off"

    policy_daemon_enabled = os.getenv("POLICY_DAEMON", "off").lower() == "on"
    if policy_daemon_enabled:
        args.top_cam = "off"
        args.left_arm_cam = "off"
        args.right_arm_cam = "off"

    # 백엔드 시뮬레이터에 전달할 환경 변수
    common_env = {
        "BACKEND_HOST": args.backend_ip,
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
            if args.speaker_and_mic == "on":
                voice_cmd = "python main.py"
                if args.touch_panel == "off": voice_cmd += " --lcd-port none"
                processes.append(run_process("Voice-System", voice_cmd, cwd="embedded", env=common_env))
            
            if args.front_cam == "on":
                vi_cmd = f"python scripts/vision_to_server.py --be-url http://{args.backend_ip}:8000"
                processes.append(run_process("Vision-System", vi_cmd, cwd="embedded", env=common_env))

        # --- 2호기 가동 ---
        if args.node in ["j2", "all"]:
            processes.append(run_process("Backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000", cwd="be", env=common_env))
            
            # 하나라도 실제 팔을 쓴다면 로봇 서버 가동
            if args.left_arm == "on" or args.right_arm == "on":
                if common_env["POLICY_DAEMON"].lower() == "on":
                    d_cmd = "python scripts/lerobot/runtime/policy_daemon.py"
                    processes.append(run_process("Policy-Daemon", d_cmd, cwd="embedded", env=common_env))

                r_cmd = "python network/server.py"
                # TODO: server.py에서 개별 팔 비활성화 인자를 지원하면 여기서 전달
                processes.append(run_process("Robot-Server", r_cmd, cwd="embedded", env=common_env))

            # Top 카메라 sender (D456 → BE MJPEG /api/vision/upload/top + YOLO)
            if args.top_cam == "on":
                t_cmd = f"python scripts/top_to_server.py --be-url http://{args.backend_ip}:8000"
                processes.append(run_process("Top-Sender", t_cmd, cwd="embedded", env=common_env))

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
        for p in processes:
            try:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
                else:
                    os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except Exception: pass
        print("👋 정리 완료.")

if __name__ == "__main__":
    main()
