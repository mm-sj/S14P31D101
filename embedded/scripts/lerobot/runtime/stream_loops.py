from __future__ import annotations

import asyncio
import json
import logging

from daemon_config import _CAM_ID_MAP

logger = logging.getLogger("policy_daemon")


def _iterate_robot_cameras(robot):
    """bi_so_follower 양팔 카메라를 prefix 붙여 unique key 로 iterate.

    bi_so_follower.cameras (line 66) 의 flat merge 는 'wrist' 키 충돌로 한쪽이
    덮어쓰임. left_arm.cameras / right_arm.cameras 를 분리 iterate 해서 충돌 회피.
    """
    if hasattr(robot, "left_arm") and hasattr(robot, "right_arm"):
        for cam_name, cam_obj in robot.left_arm.cameras.items():
            yield f"left_{cam_name}", cam_obj
        for cam_name, cam_obj in robot.right_arm.cameras.items():
            yield f"right_{cam_name}", cam_obj
    else:
        # SOFollower fallback
        for cam_name, cam_obj in robot.cameras.items():
            yield cam_name, cam_obj


# SO-ARM101 그리퍼 모터 범위 (pincopen_lookup_table.json calibration 기준)
# FE RobotTwin 은 gripper 를 0~1 비율로 기대 → motorAngleDeg = gripper * 130 → LUT 조회.
# sync_read("Present_Position") 는 use_degrees=true 로 degree(0~130) 반환.
# 정규화 없이 raw degree 그대로 보내면: 예) gripper=65 → 65*130=8450 → clamp→130 → 완전 열림.
_GRIPPER_MAX_DEG: float = 130.0


def _build_joint_entry(positions: dict[str, float], prefix: str) -> dict:
    """양팔 통합 positions dict → FE 의 한쪽 팔 entry 형식 변환.

    positions 키는 {prefix}{motor_name} 형식 (예: 'left_shoulder_pan').
    motor 값이 없으면 0.0 fallback (해당 팔 카메라/모터 비활성 케이스).
    gripper 는 degree → 0~1 비율로 정규화 (FE LUT 조회 포맷).
    """
    raw_gripper = positions.get(f"{prefix}gripper", 0.0)
    gripper_ratio = max(0.0, min(1.0, raw_gripper / _GRIPPER_MAX_DEG))
    return {
        "angles": [
            positions.get(f"{prefix}shoulder_pan", 0.0),
            positions.get(f"{prefix}shoulder_lift", 0.0),
            positions.get(f"{prefix}elbow_flex", 0.0),
            positions.get(f"{prefix}wrist_flex", 0.0),
            positions.get(f"{prefix}wrist_roll", 0.0),
            0.0,
        ],
        "gripper": gripper_ratio,
    }


async def _idle_stream_loop(state: DaemonState, upload_q, interval: float = 0.2) -> None:
    """데몬 idle 중 카메라 프레임을 BE로 5fps 전송."""
    import cv2
    from vision.be_uploader import enqueue_frame
    try:
        from lerobot.cameras.configs import ColorMode
    except ImportError:
        ColorMode = None

    while True:
        try:
            await state.ready.wait()
            runtime = state.runtime
            if runtime is None or not getattr(runtime.robot, "is_connected", False):
                await asyncio.sleep(0.5)
                continue

            # v4.2 Phase 6: bi_so_follower flat merge 의 wrist 키 충돌 회피.
            for cam_name, cam_obj in list(_iterate_robot_cameras(runtime.robot)):
                camera_id = _CAM_ID_MAP.get(cam_name)
                if not camera_id:
                    continue
                read_fn = getattr(cam_obj, "read_latest", None)
                if not callable(read_fn):
                    read_fn = cam_obj.read
                frame = await asyncio.to_thread(read_fn)
                if not state.ready.is_set():
                    break
                raw_mode = getattr(cam_obj, "color_mode", None)
                mode = getattr(raw_mode, "value", raw_mode)
                if str(mode).strip().lower() == "rgb":
                    frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                enqueue_frame(upload_q, camera_id, frame)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("idle stream error")
        await asyncio.sleep(interval)


async def _joint_stream_loop(state: DaemonState, interval: float = 0.05) -> None:
    """데몬 idle/run 중 양팔 관절 각도를 로컬 WS 9000으로 20Hz 전송 (FE 릴레이).

    v4.2 Phase 6: telemetry_adapter.read_joint_positions 사용 (카메라 read 부담 0).
    daemon 이 항상 bi_so_follower 빌드 → 양팔 동시 송출 (반대편 0.0 패딩 제거).
    """
    import websockets
    from websockets.exceptions import ConnectionClosed
    from datetime import datetime, timezone
    from telemetry_adapter import read_joint_positions

    ws_uri = "ws://127.0.0.1:9000/ws"

    while True:
        try:
            await state.ready.wait()
            runtime = state.runtime
            if runtime is None or not getattr(runtime.robot, "is_connected", False):
                await asyncio.sleep(0.5)
                continue

            async with websockets.connect(ws_uri) as ws:
                logger.info(f"Joint stream connected to {ws_uri}")
                last_hb_time = 0.0

                while True:
                    await state.ready.wait()
                    runtime = state.runtime
                    if runtime is None or not getattr(runtime.robot, "is_connected", False):
                        break  # 연결 끊김 시 재접속

                    # heartbeat 를 read/send 시도 앞으로 이동 — ACT inference 중
                    # latest_obs=None 또는 빈 positions 로 continue 가 발생해도
                    # heartbeat 가 유지돼야 server.py watchdog(10s) 에 안 끊김.
                    now = asyncio.get_event_loop().time()
                    if now - last_hb_time >= 5.0:
                        try:
                            await ws.send(json.dumps({"type": "heartbeat"}, ensure_ascii=False))
                        except ConnectionClosed as e:
                            logger.warning(f"Joint stream closed during heartbeat, reconnecting: {e}")
                            break
                        except Exception:
                            pass
                        last_hb_time = now

                    try:
                        # S14P31D101-363: inference 중이면 inference 가 read 한 obs 재사용
                        # → 시리얼 bus 동시 점유 race 차단. idle 시간엔 직접 read.
                        # _build_joint_entry 가 기대하는 키 형식은 prefix+motor (e.g. left_shoulder_pan,
                        # `.pos` 없음). obs 의 키는 `.pos` suffix 가 붙어 있으므로 제거 후 박음.
                        if state.is_inferring:
                            if state.latest_obs is None:
                                await asyncio.sleep(interval)
                                continue
                            positions = {
                                k.removesuffix(".pos"): float(v)
                                for k, v in state.latest_obs.items()
                                if k.endswith(".pos") and not hasattr(v, "shape")
                            }
                        else:
                            # v4.2 Q5 fix: telemetry_adapter 사용 (lerobot 내부 API 격리)
                            positions = await asyncio.to_thread(read_joint_positions, runtime.robot)

                        if not positions:
                            # 양팔 모두 읽기 실패 시 skip
                            await asyncio.sleep(interval)
                            continue

                        # bi_so_follower 결과는 left_*/right_* prefix 키.
                        # SOFollower fallback 은 unprefixed → SELECTED_SIDE 로 라우팅.
                        if any(k.startswith(("left_", "right_")) for k in positions):
                            joint_data = {
                                "left":  _build_joint_entry(positions, prefix="left_"),
                                "right": _build_joint_entry(positions, prefix="right_"),
                            }
                        else:
                            # 단팔 fallback
                            arm_side = runtime.env.get("SELECTED_SIDE", "left")
                            joint_data = {
                                "left":  {"angles": [0.0] * 6, "gripper": 0.0},
                                "right": {"angles": [0.0] * 6, "gripper": 0.0},
                            }
                            joint_data[arm_side] = _build_joint_entry(positions, prefix="")

                        payload = {
                            "type": "joint_state",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "data": joint_data,
                        }

                        await ws.send(json.dumps(payload, ensure_ascii=False))
                    except ConnectionClosed as e:
                        # ACT inference 중 시리얼 bus 점유로 heartbeat 5초 누락 시
                        # server.py watchdog 이 connection 을 close. inner exception 을
                        # swallow 하면 closed ws 로 무한 send → 영원히 telemetry 0건.
                        # break 로 inner while 종료 → async with 종료 → outer 재연결.
                        logger.warning(f"Joint stream closed during send, reconnecting: {e}")
                        break
                    except Exception as e:
                        logger.warning(f"Telemetry loop iteration failed (reconnecting): {e}")
                        break

                    await asyncio.sleep(interval)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug(f"Joint stream ws connection error: {e}")
            await asyncio.sleep(2.0)


async def _perception_stream_loop(state: DaemonState) -> None:
    """1호기 top_yolo_runner → server.py perception 브로드캐스트 구독.

    type=="perception" 메시지가 오면 state.latest_perception 갱신.
    _joint_stream_loop 과 동일 WS 재연결 패턴.
    heartbeat 를 5초마다 전송해 server.py watchdog(20초) 이 이 연결을
    끊고 .estop 파일을 생성하는 것을 방지한다.
    """
    import websockets
    from websockets.exceptions import ConnectionClosed

    ws_uri = "ws://127.0.0.1:9000/ws"

    while True:
        try:
            async with websockets.connect(ws_uri) as ws:
                logger.info("Perception stream connected to %s", ws_uri)
                last_hb_time = 0.0
                while True:
                    # heartbeat 전송 — _joint_stream_loop 과 동일 패턴
                    now = asyncio.get_event_loop().time()
                    if now - last_hb_time >= 5.0:
                        try:
                            await ws.send(json.dumps({"type": "heartbeat"}, ensure_ascii=False))
                        except ConnectionClosed as e:
                            logger.warning("Perception stream closed during heartbeat, reconnecting: %s", e)
                            break
                        except Exception:
                            pass
                        last_hb_time = now

                    try:
                        # recv 에 timeout 을 걸어 heartbeat 전송 기회를 확보
                        raw = await asyncio.wait_for(ws.recv(), timeout=4.0)
                        msg = json.loads(raw)
                        if msg.get("type") == "perception":
                            objects = msg.get("objects") or []
                            state.latest_perception = objects
                            state.perception_history.append(list(objects))
                    except asyncio.TimeoutError:
                        continue  # timeout → heartbeat 체크로 복귀
                    except ConnectionClosed as e:
                        logger.warning("Perception stream closed, reconnecting: %s", e)
                        break
                    except Exception as e:
                        logger.warning("Perception stream recv error: %s", e)
                        break
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug("Perception stream ws error: %s", e)
            await asyncio.sleep(2.0)
