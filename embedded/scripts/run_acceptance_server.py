"""S14P31D101-136 실측용 2호기 서버 기동 스크립트.

일반 `uvicorn network.server:app` 와 달리, `GpuArbiter`에 `ActGpuProxy`를
미리 주입해 `acquire("ollama")` 시 자동으로 pause/empty_cache → resume이
일어나도록 한다. 완료조건 테스트(`tests.gpu.test_acceptance`)의 전제 환경.

실 ACT 브링업 이후에는 이 스크립트 대신 본 서비스 유닛이 ActRuntime 구현체를
주입하는 방식으로 전환된다. 136 기간에만 사용.

실행:
    uv run python scripts/run_acceptance_server.py
    uv run python scripts/run_acceptance_server.py --ckpt-size-mb 800 --port 9001
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# scripts/ 에서 실행돼도 embedded/ 를 import root로 잡는다.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

from gpu.act_proxy import ActGpuProxy
from network.server import app, gpu_arbiter


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument(
        "--ckpt-size-mb",
        type=int,
        default=600,
        help="ACT 프록시가 CUDA에 상주시킬 텐서 크기 (ACT-small ≈ 600MB)",
    )
    ap.add_argument("--no-act", action="store_true", help="ActRuntime 주입 생략 (GPU 프록시 없이 기동)")
    ap.add_argument(
        "--coexist",
        action="store_true",
        help="ACT 프록시 pause 시 언로드 생략, GPU 텐서 유지 (옵션 B 검증)",
    )
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
    )
    log = logging.getLogger("136.server")

    if not args.no_act:
        mode_desc = "coexist (텐서 유지)" if args.coexist else "기본 (pause 시 언로드)"
        log.info("ActGpuProxy 로드 중 (%d MB on cuda, %s)...", args.ckpt_size_mb, mode_desc)
        act = ActGpuProxy(ckpt_size_mb=args.ckpt_size_mb, coexist_mode=args.coexist)
        act.resume()
        gpu_arbiter.set_act_runtime(act)
        log.info("arbiter에 ActRuntime 주입 완료 (coexist=%s)", args.coexist)
    else:
        log.warning("--no-act: ActRuntime 주입 생략. 136 acceptance 테스트는 의미 없음.")

    log.info("uvicorn 기동 %s:%d", args.host, args.port)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
