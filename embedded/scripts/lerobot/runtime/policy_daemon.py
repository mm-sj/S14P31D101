#!/usr/bin/env python3
"""Persistent LeRobot policy daemon for low-latency eval runs.

The daemon keeps the selected robot, cameras, and ACT policy warm, then accepts
one JSON request per Unix-socket connection:

    {"action": "run", "policy_name": "buds_left", "task_id": "..."}

If POLICY_DAEMON=off, this process exits with status 0 so launchers can start it
unconditionally while retaining an environment toggle.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Any

from daemon_config import (
    ROOT_DIR,
    RUNTIME_DIR,
    SOCKET_PATH,
    _env_flag,
    _install_safety_patches,
)

sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(RUNTIME_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("policy_daemon")

from daemon_state import DaemonState
from phase1_runner import _run_phase1, _run_phase1_auto
from policy_runtime import PolicyRuntime
from stream_loops import _idle_stream_loop, _joint_stream_loop, _perception_stream_loop


async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, state: DaemonState) -> None:
    response: dict[str, Any]
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
        request = json.loads(raw.decode())
        action = request.get("action")

        if action == "run":
            profile = str(
                request.get("policy_name") or request.get("profile")
                or os.environ.get("POLICY_DAEMON_PROFILE", "desk_clear_left")
            )
            task_id = str(request.get("task_id") or "daemon")

            # S14P31D101-363: boot 전엔 cold start, 이후엔 캐시 hot-swap.
            # 과거 매번 get_runtime → robot disconnect+재빌드라 PRELOAD 캐시 우회 +
            # USB/카메라 busy 로 모드 전환 즉시 실패. swap_policy 가 hit/miss 모두 robot 보존.
            if state.runtime is None:
                await state.get_runtime(profile)
                response = None
            else:
                swap_result = await state.swap_policy(profile)
                if swap_result.get("status") != "loaded":
                    response = {"status": "error", "msg": f"swap failed: {swap_result}"}
                else:
                    response = None

            if response is None:
                # S14P31D101-363: inference 의 obs 를 telemetry 가 재사용하도록 콜백 + 플래그 set
                # inference 는 양팔 전체 obs, rest 이동은 단일 side dict 만 push 하므로
                # merge 로 누적해 반대 side 가 frozen 되지 않게 함.
                def _on_obs(obs: dict) -> None:
                    prev = state.latest_obs
                    state.latest_obs = {**prev, **obs} if prev else dict(obs)

                async with state._run_lock:
                    state.is_inferring = True
                    try:
                        response = await asyncio.to_thread(state.runtime.run, task_id, _on_obs)
                    finally:
                        state.is_inferring = False
                        state.latest_obs = None

        elif action == "load_policy":
            # v4.2 hot-swap: robot 그대로, policy + bridge + processor 만 교체
            profile = str(request.get("profile") or request.get("policy_name") or "")
            if not profile:
                response = {"status": "error", "msg": "profile required"}
            else:
                response = await state.swap_policy(profile)

        elif action == "phase1":
            if state.runtime is None:
                response = {"status": "error", "msg": "runtime not initialized"}
            elif state.latest_perception is None:
                response = {"status": "not_found", "msg": "perception 데이터 없음 — 1호기 top_yolo_runner 실행 중인지 확인"}
            else:
                raw_dry_run = request.get("dry_run", False)
                if isinstance(raw_dry_run, str):
                    dry_run = raw_dry_run.strip().lower() in {"1", "true", "yes", "y", "on"}
                else:
                    dry_run = bool(raw_dry_run)
                perception_snapshot = list(state.latest_perception)
                async with state._run_lock:
                    response = await asyncio.to_thread(
                        _run_phase1,
                        state.runtime.robot,
                        perception_snapshot,
                        str(request.get("side", "left")),
                        int(request.get("class_id", 64)),
                        float(request.get("conf", 0.25)),
                        float(request.get("lift_offset", 15.0)),
                        dry_run,
                    )

        elif action == "phase1_auto":
            if state.runtime is None:
                response = {"status": "error", "msg": "runtime not initialized"}
            elif state.latest_perception is None:
                response = {"status": "not_found", "msg": "perception 없음 — 1호기 top_yolo_runner 확인"}
            else:
                raw_dry_run = request.get("dry_run", False)
                if isinstance(raw_dry_run, str):
                    dry_run = raw_dry_run.strip().lower() in {"1", "true", "yes", "y", "on"}
                else:
                    dry_run = bool(raw_dry_run)

                perception_snapshot = list(state.latest_perception)
                history_snapshot = list(state.perception_history)

                async with state._run_lock:
                    # Phase 1: 접근 이동
                    phase1_result = await asyncio.to_thread(
                        _run_phase1_auto,
                        state.runtime.robot,
                        perception_snapshot,
                        history_snapshot,
                        dry_run,
                    )

                if phase1_result.get("status") != "done" or dry_run:
                    response = phase1_result
                else:
                    # Phase 2: 접근 완료 → 목표 모델 자동 실행
                    target_profile = phase1_result.get("target_profile", "")
                    if not target_profile:
                        response = {**phase1_result, "run_status": "skipped (no target_profile)"}
                    else:
                        swap_result = await state.swap_policy(target_profile)
                        if swap_result.get("status") != "loaded":
                            response = {**phase1_result, "run_status": "error", "run_msg": str(swap_result)}
                        else:
                            def _on_obs(obs: dict) -> None:
                                prev = state.latest_obs
                                state.latest_obs = {**prev, **obs} if prev else dict(obs)

                            async with state._run_lock:
                                state.is_inferring = True
                                try:
                                    run_result = await asyncio.to_thread(
                                        state.runtime.run, "phase1_auto", _on_obs, True
                                    )
                                finally:
                                    state.is_inferring = False
                                    state.latest_obs = None

                            response = {
                                **phase1_result,
                                "run_status": run_result.get("status"),
                                "run_result": run_result,
                            }

        elif action == "goto_rest":
            if state.runtime is None:
                response = {"status": "error", "msg": "runtime not initialized"}
            else:
                duration_s = float(request.get("duration_s", 3.0))

                def _on_obs_rest(obs: dict) -> None:
                    prev = state.latest_obs
                    state.latest_obs = {**prev, **obs} if prev else dict(obs)

                async with state._run_lock:
                    state.is_inferring = True
                    try:
                        await asyncio.to_thread(
                            state.runtime._goto_follower_rest, duration_s, _on_obs_rest
                        )
                        response = {"status": "done"}
                    except Exception as exc:
                        response = {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}
                    finally:
                        state.is_inferring = False
                        state.latest_obs = None

        elif action == "status":
            if state.runtime is None:
                response = {
                    "status": "ok", "profile": None, "arm_side": None,
                    "ready": False, "cached_profiles": [],
                }
            else:
                response = {
                    "status":          "ok",
                    "profile":         state.runtime.profile,
                    "arm_side":        state.runtime.env.get("ARM_SIDE"),
                    "ready":           state.ready.is_set(),
                    "cached_profiles": state.cached_profiles(),
                }

        elif action == "preload":
            # Phase 7: 추가 profile 들을 GPU 캐시에 미리 로드 (시연 직전 warm-up 용)
            profiles_raw = request.get("profiles") or []
            if isinstance(profiles_raw, str):
                profiles_raw = [p.strip() for p in profiles_raw.split(",") if p.strip()]
            response = {"status": "ok", "results": await state.preload(list(profiles_raw))}

        else:
            response = {"status": "error", "msg": f"unsupported action: {action!r}"}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Socket request failed")
        response = {"status": "error", "msg": f"{type(exc).__name__}: {exc}"}

    writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
    await writer.drain()
    writer.close()
    await writer.wait_closed()


async def async_main() -> int:
    _install_safety_patches()
    state = DaemonState()
    # profile = os.environ.get("POLICY_DAEMON_PROFILE", "buds_left")
    profile = os.environ.get("POLICY_DAEMON_PROFILE", "kboard_create_bimanual")
    try:
        await state.get_runtime(profile)
    except Exception as e:
        logger.error(f"Failed to initialize active profile {profile} at boot: {e}", exc_info=True)

    # Phase 7: 멀티 정책 GPU 캐시 — 시연용 정책 N 개를 boot 시점에 warm-up.
    # POLICY_PROFILES_PRELOAD="profile_a,profile_b,profile_c" 형식.
    # 명시 안 됐어도 default profile 은 snapshot 으로 캐시 등록 (이후 swap 시 cache hit).
    preload_env = os.environ.get("POLICY_PROFILES_PRELOAD", "").strip()
    preload_profiles = [p.strip() for p in preload_env.split(",") if p.strip()] if preload_env else []
    if preload_profiles:
        logger.info("Phase 7 preload 시작: %d 개 — %s", len(preload_profiles), preload_profiles)
    preload_results = await state.preload(preload_profiles)
    for prof, status in preload_results.items():
        logger.info("  preload[%s]: %s", prof, status)
    logger.info("Cached profiles: %s", state.cached_profiles())
    # S14P31D101-363: preload 완료 후 총 VRAM — 캐시 사이징 검증용
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.synchronize()
            total_mb = torch.cuda.memory_allocated() / 1024**2
            reserved_mb = torch.cuda.memory_reserved() / 1024**2
            logger.info(
                "VRAM total after preload: allocated %.0f MB, reserved %.0f MB (%d profiles)",
                total_mb, reserved_mb, len(state.cached_profiles()),
            )
    except Exception:
        pass

    # FE 송출 담당은 외부 sender (top_yolo_runner / wrist_to_server / vision_to_server) 전담 — 기본 off.
    # 외부 sender 와 동일 camera_id 로 동시 업로드 시 ColorMode 차이로 R/B 깜빡임 발생 (S14P31D101-362).
    # 외부 sender 가 없는 환경에서만 POLICY_DAEMON_IDLE_STREAM=1 로 명시 활성.
    stream_task = None
    if _env_flag("POLICY_DAEMON_IDLE_STREAM", False):
        be_url = os.environ.get("IDLE_STREAM_BE_URL", "")
        if not be_url:
            host = os.environ.get("BACKEND_HOST", "127.0.0.1")
            be_url = f"http://{host}:8000"
        from vision.be_uploader import start_upload_worker
        upload_q = start_upload_worker(be_url)
        stream_task = asyncio.create_task(_idle_stream_loop(state, upload_q))
        logger.info("Idle streaming → %s", be_url)
    joint_stream_task = asyncio.create_task(_joint_stream_loop(state))
    perception_stream_task = asyncio.create_task(_perception_stream_loop(state))

    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink()
    server = await asyncio.start_unix_server(lambda r, w: _handle_client(r, w, state), path=str(SOCKET_PATH))
    logger.info("Policy daemon listening on %s", SOCKET_PATH)
    try:
        async with server:
            await server.serve_forever()
    finally:
        if stream_task is not None:
            stream_task.cancel()
        joint_stream_task.cancel()
        perception_stream_task.cancel()
        if stream_task is not None:
            try:
                await stream_task
            except asyncio.CancelledError:
                pass
        try:
            await joint_stream_task
        except asyncio.CancelledError:
            pass
        try:
            await perception_stream_task
        except asyncio.CancelledError:
            pass
        server.close()
        await server.wait_closed()
        await state.close()
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()
    return 0


def main() -> int:
    if not _env_flag("POLICY_DAEMON", True):
        logger.info("POLICY_DAEMON=off; exiting without starting daemon")
        return 0
    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        logger.info("Policy daemon interrupted")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
