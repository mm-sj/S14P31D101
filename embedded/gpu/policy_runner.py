"""Policy Runner -- action을 LeRobot policy로 매핑하고 실행.

docs/04_모방학습_팔제어.md 4절 POLICY_MAP 구현체.
server.py command 핸들러에서 호출한다.

TODO(policy-preload): this module is still a subprocess launcher around
32_run_policy.sh/record_with_safety.py. It has no in-process ACT runtime,
camera handles, or robot session to keep warm between requests. A real
preload needs a persistent LeRobot eval runtime that owns model, cameras,
robot.connect(), pause/resume, and E-STOP cleanup in one process.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger("gpu.policy_runner")

ROOT_DIR = Path(__file__).parent.parent  # embedded/

# (action, target) -> (policy_name, default_arm)
POLICY_MAP: dict[tuple[str, Optional[str]], tuple[str, str]] = {
    ("pick_and_place", "cup"):    ("pick_and_place_cup", "left"),
    ("pick_and_place", "pen"):    ("pick_and_place_pen", "right"),
    ("pick_and_place", "trash"):  ("pick_and_place_trash", "left"),
    ("push", "bottle"):           ("push_bottle", "left"),
    ("mount", "phone"):           ("phone_to_mount", "left"),
    ("tap", None):                ("tap_desk", "right"),
    ("wave_hand", None):          ("wave_hand", "right"),
}

EVAL_ENV_DIR = ROOT_DIR / "config" / "lerobot"


def policy_preload_status() -> dict[str, str | bool]:
    """Return whether server startup can warm ACT/cameras with today's runner."""
    return {
        "feasible": False,
        "reason": (
            "gpu.policy_runner currently shells out to 32_run_policy.sh per request; "
            "there is no persistent ACT/camera/robot runtime to preload safely."
        ),
    }


def resolve_policy(action: str, target: Optional[str]) -> tuple[str, str] | None:
    """action+target -> (policy_name, default_arm). 매핑 없으면 None."""
    if target == "none":
        target = None

    result = POLICY_MAP.get((action, target))
    if result is None and target is not None:
        result = POLICY_MAP.get((action, None))
    return result


def _find_eval_env(policy_name: str) -> Path | None:
    """policy_name에 대응하는 eval env 파일 탐색."""
    candidates = [
        EVAL_ENV_DIR / f"eval_{policy_name}.env",
        EVAL_ENV_DIR / "eval.env",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


async def run_policy(
    action: str,
    target: Optional[str],
    arm: Optional[str] = None,
    task_id: str = "unknown",
    timeout_s: float = 180.0,
) -> dict:
    """LeRobot policy를 subprocess로 실행.

    Returns:
        {"success": bool, "policy_name": str, "message": str}
    """
    mapping = resolve_policy(action, target)
    if mapping is None:
        msg = f"No policy mapping for action={action}, target={target}"
        logger.warning(msg)
        return {"success": False, "policy_name": "", "message": msg}

    policy_name, default_arm = mapping
    arm = arm or default_arm

    eval_env = _find_eval_env(policy_name)
    if eval_env is None:
        msg = f"eval env 파일 없음: eval_{policy_name}.env"
        logger.warning(msg)
        return {"success": False, "policy_name": policy_name, "message": msg}

    script = str(ROOT_DIR / "scripts" / "lerobot" / "32_run_policy.sh")
    env = {
        **os.environ,
        "EVAL_ENV": str(eval_env),
        "EVAL_ASSUME_YES": "true",
        "ARM_SIDE": arm,
    }

    logger.info(
        "[%s] policy 실행 시작: %s (arm=%s, env=%s)",
        task_id, policy_name, arm, eval_env.name,
    )

    try:
        proc = await asyncio.create_subprocess_exec(
            "bash", script,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(ROOT_DIR),
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        output = stdout.decode(errors="replace")

        if proc.returncode == 0:
            logger.info("[%s] policy %s 완료", task_id, policy_name)
            return {"success": True, "policy_name": policy_name, "message": "completed"}
        else:
            logger.error(
                "[%s] policy %s 실패 (rc=%d): %s",
                task_id, policy_name, proc.returncode, output[-2000:],
            )
            return {"success": False, "policy_name": policy_name, "message": f"exit code {proc.returncode}"}

    except asyncio.TimeoutError:
        logger.error("[%s] policy %s 타임아웃 (%ds)", task_id, policy_name, timeout_s)
        proc.kill()
        await proc.wait()
        return {"success": False, "policy_name": policy_name, "message": f"timeout after {timeout_s}s"}
    except Exception as e:
        logger.error("[%s] policy %s 실행 에러: %s", task_id, policy_name, e)
        return {"success": False, "policy_name": policy_name, "message": str(e)}
