import subprocess
import os
import signal
import sys
import time
import argparse

def run_process(name, command, cwd=None, env=None, use_uv=True):
    """프로세스를 실행하고 핸들을 반환 (uv 권장)"""
    cmd = command
    if use_uv:
        cmd = f"uv run {command}"
    
    # 시스템 환경 변수 복사 후 사용자 정의 변수 추가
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
    parser = argparse.ArgumentParser(description="Jabis 통합 실행 마스터 스크립트")
    parser.add_argument("--node", required=True, choices=["j1", "j2", "all"], help="실행 노드 (j1, j2, all)")
    parser.add_argument("--backend-ip", default="127.0.0.1", help="백엔드 IP")
    parser.add_argument("--model", default="qwen2.5:7b", help="Ollama 모델명")
    parser.add_argument("--mock-all", action="store_true", help="하드웨어 없이 백엔드 마스터 시뮬레이터로 전체 실행")
    
    args = parser.parse_args()

    common_env = {
        "BACKEND_HOST": args.backend_ip,
        "LLM_HOST": args.backend_ip,
        "LLM_MODEL": args.model
    }

    processes = []

    try:
        # 1. 시뮬레이션 모드 (mock-all)
        if args.mock_all:
            print("\n🎮 [Simulation Mode] 백엔드 마스터 시뮬레이터 기반 가동")
            # 백엔드와 프론트엔드만 실행 (백엔드가 모든 Mock 데이터를 생성함)
            processes.append(run_process("Backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000", cwd="be", env=common_env))
            
            fe_env = {**common_env, "VITE_LOCAL": "true"}
            processes.append(run_process("Frontend", "npm run dev", cwd="fe", env=fe_env, use_uv=False))

        # 2. 실기/하드웨어 모드
        else:
            if args.node in ["j1", "all"]:
                print(f"\n--- [1호기 장치] 가동 ---")
                processes.append(run_process("Voice", "python main.py", cwd="embedded", env=common_env))
                processes.append(run_process("Vision", f"python scripts/vision_to_server.py --be-url http://{args.backend_ip}:8000", cwd="embedded", env=common_env))

            if args.node in ["j2", "all"]:
                print(f"\n--- [2호기 서버] 가동 ---")
                processes.append(run_process("Backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000", cwd="be", env=common_env))
                processes.append(run_process("Robot-Server", "python network/server.py", cwd="embedded", env=common_env))
                
                fe_env = {**common_env, "VITE_LOCAL": "true"}
                processes.append(run_process("Frontend", "npm run dev", cwd="fe", env=fe_env, use_uv=False))

        print(f"\n✅ {args.node.upper()} 실행 중. 종료: Ctrl+C\n")

        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\n🛑 종료 중...")
    finally:
        for p in processes:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
            else:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        print("👋 모든 프로세스가 정리되었습니다.")

if __name__ == "__main__":
    main()
