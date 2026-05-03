import subprocess
import os
import sys
import time
import argparse
import signal

def run_process(name, command, cwd=None, env=None, use_uv=True):
    """프로세스를 실행합니다. Python 관련은 uv를 사용합니다."""
    # Python 관련 명령어(uvicorn, python)인 경우 uv --project를 붙임
    if use_uv and (command.startswith("python") or command.startswith("uvicorn")):
        project_dir = cwd if cwd else "."
        # 루트 기준에서 실행할 수 있도록 --project 경로 지정
        final_command = f"uv --project {project_dir} run {command}"
    else:
        final_command = command

    print(f"🚀 [{name}] 시작 중... ({final_command})")
    
    return subprocess.Popen(
        final_command,
        shell=True,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        preexec_fn=os.setsid if os.name != 'nt' else None
    )

def main():
    parser = argparse.ArgumentParser(description="Jabis 통합 실행 마스터 스크립트 (uv 최적화)")
    parser.add_argument("--node", required=True, choices=["j1", "j2"], help="실행 노드 (j1, j2)")
    parser.add_argument("--backend-ip", default="127.0.0.1", help="백엔드 IP")
    parser.add_argument("--model", default="qwen2.5:7b", help="Ollama 모델명")
    args = parser.parse_args()

    common_env = {
        "BACKEND_HOST": args.backend_ip,
        "LLM_HOST": args.backend_ip,
        "LLM_MODEL": args.model
    }

    processes = []

    try:
        if args.node == "j1":
            print(f"\n--- [1호기] uv 기반 가동 ---")
            # embedded 폴더의 환경을 사용
            processes.append(run_process("Voice", "python main.py --whisper-size small", cwd="embedded", env=common_env))
            processes.append(run_process("Vision", f"python scripts/vision_to_server.py --be-url http://{args.backend_ip}:8000", cwd="embedded", env=common_env))

        elif args.node == "j2":
            print(f"\n--- [2호기] uv 기반 가동 ---")
            # be 폴더의 환경을 사용
            processes.append(run_process("Backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000", cwd="be", env=common_env))
            # embedded 폴더의 환경을 사용 (Robot Server)
            processes.append(run_process("Robot-Server", "python network/server.py", cwd="embedded", env=common_env))
            # Frontend는 uv를 사용하지 않음, PC 테스트를 위해 VITE_LOCAL=true 주입
            fe_env = {**common_env, "VITE_LOCAL": "true"}
            processes.append(run_process("Frontend", "npm run dev", cwd="fe", env=fe_env, use_uv=False))

        print(f"\n✅ {args.node.upper()} 노드 실행 중. 종료: Ctrl+C\n")

        while True:
            time.sleep(1)
            for p in processes:
                if p.poll() is not None:
                    raise KeyboardInterrupt

    except KeyboardInterrupt:
        print("\n🛑 종료 중...")
        for p in processes:
            if os.name == 'nt': subprocess.call(['taskkill', '/F', '/T', '/PID', str(p.pid)])
            else: os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        print("👋 모든 프로세스가 정리되었습니다.")

if __name__ == "__main__":
    main()
