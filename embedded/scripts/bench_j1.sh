#!/bin/bash
# S14P31D101-317 — 1호기에서 LLM 인터랙티브 벤치 실행 (mic+STT 로컬, LLM은 2호기).
#
# 사용:
#   sh embedded/scripts/bench_j1.sh                # 기본 (remote LLM, PTT)
#   sh embedded/scripts/bench_j1.sh --wake         # 자비스 웨이크워드
#   sh embedded/scripts/bench_j1.sh --llm local    # 1호기 자체에 ollama 있으면
#   STT_DEVICE=cuda sh embedded/scripts/bench_j1.sh   # 321 CUDA wheel 적용시
#
# 환경:
#   J1_DIR        repo 루트 추정 (스크립트 기준 상위 2단계)
#   LLM_HOST_REMOTE  2호기 ollama 호스트 (default: 192.168.100.230)
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
EMB_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="$(cd "$EMB_DIR/.." && pwd)"

# j1.sh와 동일한 LD_LIBRARY_PATH 처리 (cudss .so 경로). bench는 torch 불필요하지만
# uv run 이 환경을 같이 잡아주므로 안전 차원에서 추가.
if [ -d "${EMB_DIR}/.venv/lib/python3.10/site-packages/nvidia/cu12/lib" ]; then
    export LD_LIBRARY_PATH="${EMB_DIR}/.venv/lib/python3.10/site-packages/nvidia/cu12/lib:${LD_LIBRARY_PATH:-}"
fi

LLM_HOST_REMOTE="${LLM_HOST_REMOTE:-192.168.100.230}"
export LLM_HOST_REMOTE

# 2호기 Ollama 헬스체크 — 빠른 fail 가이드
if command -v curl >/dev/null 2>&1; then
    if ! curl -sS -m 2 "http://${LLM_HOST_REMOTE}:11434/api/tags" >/dev/null 2>&1; then
        echo "⚠️  2호기 Ollama (${LLM_HOST_REMOTE}:11434) 응답 없음."
        echo "   --llm local 로 전환하거나 2호기 ollama serve 확인 후 재실행."
    else
        echo "✓ 2호기 Ollama OK (${LLM_HOST_REMOTE}:11434)"
    fi
fi

cd "$EMB_DIR"
echo "▶ bench 시작 (cwd=$EMB_DIR)"
echo "   기본: --llm remote (2호기). 인자 추가/덮어쓰기 가능."
exec uv run python -m llm.bench_interactive --llm remote "$@"
