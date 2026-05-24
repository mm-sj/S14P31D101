from __future__ import annotations

import asyncio
import collections
import logging
import os
import time

from daemon_config import (
    ArmSideMismatch,
    _auto_derive_roi_env_from_model,
    _config_args,
    _load_runtime_env,
    _make_dataset_repo_id,
    _parse_record_config,
    _validate_roi_env_guard,
    validate_arm_side,
)
from policy_runtime import PolicyRuntime

logger = logging.getLogger("policy_daemon")


class DaemonState:
    def __init__(self) -> None:
        self.runtime: PolicyRuntime | None = None
        self.lock = asyncio.Lock()
        self._run_lock = asyncio.Lock()  # policy 동시 실행 방지
        self.ready = asyncio.Event()  # set=runtime 준비 완료, clear=초기화 중/종료
        # Phase 7: 멀티 정책 GPU 캐시. profile → cache entry
        # entry = {policy, preprocessor, postprocessor, bridge, env, cfg, dataset_features, profile}
        # 캐시 hit 시 instant pointer rebind (<50ms). miss 시 cold load (1~3s) + 캐시 저장.
        self.policy_cache: dict[str, dict] = {}
        # S14P31D101-363: inference 가 read 한 obs 를 telemetry 가 재사용
        # (시리얼 bus 동시 점유 race 차단). is_inferring 으로 분기.
        self.latest_obs: dict | None = None
        self.is_inferring: bool = False
        # 1호기 top_yolo_runner → server.py perception broadcast 캐시
        self.latest_perception: list[dict] | None = None
        # 안정 감지 판단용 — 최근 10개 perception 스냅샷 (deque)
        self.perception_history: collections.deque = collections.deque(maxlen=10)

    async def get_runtime(self, profile: str) -> PolicyRuntime:
        """boot 또는 robot 자체를 새로 빌드해야 하는 경우 (cold start)."""
        async with self.lock:
            if self.runtime is not None and self.runtime.profile == profile:
                return self.runtime
            if self.runtime is not None:
                self.ready.clear()
                self.runtime.close()
            self.runtime = await asyncio.to_thread(PolicyRuntime, profile)
            self.ready.set()
            return self.runtime

    def _snapshot_runtime(self) -> dict:
        """Phase 7: 현재 runtime 의 swap 가능 상태를 캐시 entry 로 추출.

        호출자가 self.lock 을 보유한 상태여야 함 (이 메서드는 lock 안 잡음).
        """
        rt = self.runtime
        if rt is None:
            raise RuntimeError("runtime not initialized")
        return {
            "policy":           rt.policy,
            "preprocessor":     rt.preprocessor,
            "postprocessor":    rt.postprocessor,
            "bridge":           rt.bridge,
            "env":              rt.env,
            "cfg":              rt.cfg,
            "dataset_features": rt.dataset_features,
            "profile":          rt.profile,
        }

    async def _load_to_cache(self, profile: str) -> dict:
        """Phase 7: profile 의 정책/processor 를 GPU 에 cold load → 캐시 entry 반환.

        기존 swap_policy 의 Step 1~8 추출. robot 은 변경 X (그대로 사용).
        호출자가 self.lock 을 보유한 상태여야 함.

        swap 순서 (Codex Q2 BLOCKER fix — 절대 순서 바꾸지 말 것):
          Step 1. 새 profile env 로드
          Step 2. 새 cfg 파싱
          Step 3. _build_dataset_features 로 bridge-facing features 재계산
          Step 4. warm_dataset 생성 (Step 3 features 적용)
          Step 5. make_policy(cfg, ds_meta=warm_dataset.meta)
          Step 6. validate_arm_side (policy/dataset schema 실측 ↔ ARM_SIDE)
          Step 7. make_pre_post_processors
          Step 8. new_policy.reset() / pre.reset() / post.reset()
        """
        from lerobot.datasets.lerobot_dataset import LeRobotDataset
        from lerobot.scripts import lerobot_record
        from bridge import make_bridge

        if self.runtime is None:
            raise RuntimeError("runtime not initialized — boot first")
        runtime = self.runtime

        # S14P31D101-363: VRAM 측정 (캐시 사이징 검증용)
        vram_before_mb = 0.0
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.synchronize()
                vram_before_mb = torch.cuda.memory_allocated() / 1024**2
        except Exception:
            pass

        # Step 1. 새 profile env 로드
        new_env = _load_runtime_env(profile)
        _auto_derive_roi_env_from_model(new_env, profile)
        _validate_roi_env_guard(new_env, profile)
        # Step 2. 신규 cfg 파싱 (robot 재빌드 X — CLI 인자만 만듦)
        warm_repo_id = _make_dataset_repo_id(new_env, "daemon_warm_cache")
        new_cfg = _parse_record_config(_config_args(new_env, warm_repo_id))
        # Step 3. dataset_features 재계산 (단팔↔양팔 schema 다름)
        new_features = runtime._build_dataset_features(new_env["ARM_SIDE"])

        # Step 4. warm_dataset 생성 (새 features 적용)
        warm_dataset = await asyncio.to_thread(
            LeRobotDataset.create,
            new_cfg.dataset.repo_id, new_cfg.dataset.fps,
            root=new_cfg.dataset.root,
            robot_type=runtime.robot.name,
            features=new_features,
            use_videos=new_cfg.dataset.video,
            image_writer_processes=new_cfg.dataset.num_image_writer_processes,
            image_writer_threads=new_cfg.dataset.num_image_writer_threads_per_camera * len(runtime.robot.cameras),
            batch_encoding_size=new_cfg.dataset.video_encoding_batch_size,
            vcodec=new_cfg.dataset.vcodec,
            streaming_encoding=new_cfg.dataset.streaming_encoding,
            encoder_queue_maxsize=new_cfg.dataset.encoder_queue_maxsize,
            encoder_threads=new_cfg.dataset.encoder_threads,
        )
        try:
            # Step 5. make_policy (Step 4 의 ds_meta 사용)
            new_policy = await asyncio.to_thread(
                lerobot_record.make_policy, new_cfg.policy, ds_meta=warm_dataset.meta
            )
            # Step 6. validate_arm_side (fail-fast)
            validate_arm_side(new_env["ARM_SIDE"], new_policy, warm_dataset.meta)
            # Step 7. make_pre_post_processors
            new_pre, new_post = lerobot_record.make_pre_post_processors(
                policy_cfg=new_cfg.policy,
                pretrained_path=new_cfg.policy.pretrained_path,
                dataset_stats=lerobot_record.rename_stats(
                    warm_dataset.meta.stats, new_cfg.dataset.rename_map
                ),
                preprocessor_overrides={
                    "device_processor": {"device": new_cfg.policy.device},
                    "rename_observations_processor": {"rename_map": new_cfg.dataset.rename_map},
                },
            )
            # Step 8. reset 3종 (ACT _action_queue + temporal_ensembler 통합 reset)
            new_policy.reset()
            new_pre.reset()
            new_post.reset()
        finally:
            warm_dataset.finalize()

        # S14P31D101-363: VRAM 측정 — 이 모델 로드로 GPU 가 정확히 몇 MB 증가했는지
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.synchronize()
                vram_after_mb = torch.cuda.memory_allocated() / 1024**2
                logger.info(
                    "VRAM[%s] +%.0f MB (total %.0f MB)",
                    profile, vram_after_mb - vram_before_mb, vram_after_mb,
                )
        except Exception:
            pass

        return {
            "policy":           new_policy,
            "preprocessor":     new_pre,
            "postprocessor":    new_post,
            "bridge":           make_bridge(new_env["ARM_SIDE"]),
            "env":              new_env,
            "cfg":              new_cfg,
            "dataset_features": new_features,
            "profile":          profile,
        }

    async def preload(self, profiles: list[str] | None = None) -> dict:
        """Phase 7: boot 직후 시연용 정책 N 개를 GPU 캐시에 미리 로드.

        - default profile (runtime.profile) 은 자동으로 snapshot 으로 캐시 등록
        - 추가 profiles 는 _load_to_cache 로 cold load
        - 각 profile 의 load 실패는 isolated — 다른 profile 로드는 계속 시도

        반환: {profile: status_str, ...}
        """
        if profiles is None:
            profiles = []

        async with self.lock:
            if self.runtime is None:
                return {"_error": "runtime not initialized"}

            results: dict[str, str] = {}

            # default 는 이미 PolicyRuntime.__init__ 에서 GPU 에 있음 — snapshot 으로 등록
            current_profile = self.runtime.profile
            if current_profile not in self.policy_cache:
                self.policy_cache[current_profile] = self._snapshot_runtime()
                results[current_profile] = "snapshot (already loaded)"
            else:
                results[current_profile] = "already cached"

            # 추가 profiles cold load
            for profile in profiles:
                if profile == current_profile:
                    continue
                if profile in self.policy_cache:
                    results[profile] = "already cached"
                    continue
                try:
                    t0 = time.perf_counter()
                    cached = await self._load_to_cache(profile)
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    self.policy_cache[profile] = cached
                    results[profile] = f"loaded ({elapsed_ms:.0f}ms)"
                    logger.info("Preloaded policy: %s (%.0fms)", profile, elapsed_ms)
                except ArmSideMismatch as exc:
                    results[profile] = f"arm_side_mismatch: {exc}"
                    logger.warning("Preload %s ARM_SIDE mismatch: %s", profile, exc)
                except Exception as exc:  # noqa: BLE001
                    results[profile] = f"error: {type(exc).__name__}: {exc}"
                    logger.exception("Preload %s failed", profile)

            return results

    async def swap_policy(self, profile: str) -> dict:
        """Phase 7: 캐시 hit/miss 분기. robot disconnect 없이 policy/processor 만 교체.

        - hit:  pointer rebind 만 (~수십 ms)
        - miss: _load_to_cache + 캐시 저장 + rebind (1~3 초)
        - same profile (current): no-op

        반환: {status, profile, arm_side, cache: "hit"|"miss"|"current", swap_ms}
        """
        async with self.lock:
            if self.runtime is None:
                return {"status": "error", "msg": "runtime not initialized — boot first"}

            # 동일 profile 호출 — no-op
            if profile == self.runtime.profile:
                return {
                    "status": "loaded",
                    "profile": profile,
                    "arm_side": self.runtime.env["ARM_SIDE"],
                    "cache": "current",
                    "swap_ms": 0,
                }

            self.ready.clear()  # swap 중 inference/telemetry 차단
            t0 = time.perf_counter()
            try:
                # cache hit / miss 결정
                if profile in self.policy_cache:
                    cache_status = "hit"
                    cached = self.policy_cache[profile]
                else:
                    cache_status = "miss"
                    try:
                        cached = await self._load_to_cache(profile)
                        self.policy_cache[profile] = cached
                    except ArmSideMismatch as exc:
                        logger.warning("swap_policy ARM_SIDE mismatch: %s", exc)
                        return {"status": "error", "reason": "arm_side_mismatch", "msg": str(exc)}
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("swap_policy cold load failed")
                        return {"status": "error", "reason": type(exc).__name__, "msg": str(exc)}

                # 현재 runtime 상태가 캐시에 없으면 보관 (방어적 — preload 안 됐을 때)
                runtime = self.runtime
                original_profile = runtime.profile
                original_arm_side = runtime.env["ARM_SIDE"]
                if original_profile not in self.policy_cache:
                    self.policy_cache[original_profile] = self._snapshot_runtime()

                # process env 동기화 (boot 시 PolicyRuntime.__init__ 와 같은 갱신).
                # apply_roi_patch 의 dynamic _is_enabled()/_cam_mode() 가 os.environ 참조하므로
                # swap 시 LEROBOT_ROI_ENABLE/LEROBOT_CAM_MODE 가 새 profile 값으로 반영되어야 함.
                os.environ.update(cached["env"])

                # atomic pointer rebind (robot 그대로!)
                runtime.policy = cached["policy"]
                runtime.preprocessor = cached["preprocessor"]
                runtime.postprocessor = cached["postprocessor"]
                runtime.bridge = cached["bridge"]
                runtime.env = cached["env"]
                runtime.cfg = cached["cfg"]
                runtime.dataset_features = cached["dataset_features"]
                runtime.profile = cached["profile"]

                # rebind 직후 reset 4종 (cache hit 시에도 이전 inference stateful 잔재 정리)
                # bridge.reset() 누락 시 _held_positions 가 stale → 왼팔 jerk (S14P31D101-363).
                runtime.policy.reset()
                runtime.preprocessor.reset()
                runtime.postprocessor.reset()
                runtime.bridge.reset()

                elapsed_ms = (time.perf_counter() - t0) * 1000
                logger.info(
                    "Policy swap: %s → %s (%s, %.1fms, arm_side: %s → %s)",
                    original_profile, profile, cache_status, elapsed_ms,
                    original_arm_side, cached["env"]["ARM_SIDE"],
                )
                return {
                    "status":   "loaded",
                    "profile":  profile,
                    "arm_side": cached["env"]["ARM_SIDE"],
                    "cache":    cache_status,
                    "swap_ms":  round(elapsed_ms, 1),
                }
            finally:
                self.ready.set()

    def cached_profiles(self) -> list[str]:
        """현재 GPU 메모리에 캐시된 profile 목록."""
        return sorted(self.policy_cache.keys())

    async def close(self) -> None:
        async with self.lock:
            if self.runtime is not None:
                self.ready.clear()
                await asyncio.to_thread(self.runtime.close)
                self.runtime = None
            # Phase 7: 캐시 비우기 + GPU 메모리 해제
            self.policy_cache.clear()
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass
