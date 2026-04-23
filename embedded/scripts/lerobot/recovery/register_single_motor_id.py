#!/usr/bin/env python3

from __future__ import annotations

import argparse

import scservo_sdk as scs
from lerobot.motors import Motor, MotorNormMode
from lerobot.motors.feetech import FeetechMotorsBus
from lerobot.motors.feetech.tables import STS_SMS_SERIES_CONTROL_TABLE


ID_ADDR, _ = STS_SMS_SERIES_CONTROL_TABLE["ID"]
LOCK_ADDR, _ = STS_SMS_SERIES_CONTROL_TABLE["Lock"]


def make_probe_bus(port: str, baudrate: int) -> FeetechMotorsBus:
    bus = FeetechMotorsBus(
        port=port,
        motors={"probe": Motor(1, "sts3215", MotorNormMode.DEGREES)},
    )
    bus.default_baudrate = baudrate
    return bus


def scan_single_motor_id(port: str, baudrate: int) -> int:
    bus = make_probe_bus(port, baudrate)
    bus._connect(handshake=False)
    try:
        bus.set_baudrate(baudrate)
        ids_to_model = bus.broadcast_ping(raise_on_error=False)
        if not ids_to_model:
            raise RuntimeError("모터가 감지되지 않았습니다. 새 그리퍼 모터만 단독 연결했는지 확인하세요.")
        if len(ids_to_model) != 1:
            raise RuntimeError(
                f"모터가 {len(ids_to_model)}개 감지되었습니다: {sorted(ids_to_model)}. "
                "ID 변경은 대상 모터 하나만 연결한 상태에서 하세요."
            )
        return next(iter(ids_to_model))
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)


def write_new_id(port: str, baudrate: int, current_id: int, new_id: int) -> None:
    bus = make_probe_bus(port, baudrate)
    bus._connect(handshake=False)
    try:
        bus.set_baudrate(baudrate)
        # Quick ping-style sanity check using SDK directly so we fail early on wrong current_id.
        _, comm, err = bus.packet_handler.ping(bus.port_handler, current_id)
        if comm != scs.COMM_SUCCESS:
            raise RuntimeError(
                f"현재 ID {current_id} 응답 실패: {bus.packet_handler.getTxRxResult(comm)}"
            )
        if err != 0:
            raise RuntimeError(
                f"현재 ID {current_id} 상태 에러: {bus.packet_handler.getRxPacketError(err)}"
            )

        # Unlock EEPROM writes if needed.
        comm, err = bus.packet_handler.write1ByteTxRx(bus.port_handler, current_id, LOCK_ADDR, 0)
        if comm != scs.COMM_SUCCESS:
            raise RuntimeError(f"Lock 해제 실패: {bus.packet_handler.getTxRxResult(comm)}")
        if err != 0:
            raise RuntimeError(f"Lock 해제 상태 에러: {bus.packet_handler.getRxPacketError(err)}")

        comm, err = bus.packet_handler.write1ByteTxRx(bus.port_handler, current_id, ID_ADDR, new_id)
        if comm != scs.COMM_SUCCESS:
            raise RuntimeError(f"ID 변경 실패: {bus.packet_handler.getTxRxResult(comm)}")
        if err != 0:
            raise RuntimeError(f"ID 변경 상태 에러: {bus.packet_handler.getRxPacketError(err)}")

        # Verify on the new id.
        _, comm, err = bus.packet_handler.ping(bus.port_handler, new_id)
        if comm != scs.COMM_SUCCESS:
            raise RuntimeError(
                f"새 ID {new_id} 검증 실패: {bus.packet_handler.getTxRxResult(comm)}"
            )
        if err != 0:
            raise RuntimeError(
                f"새 ID {new_id} 상태 에러: {bus.packet_handler.getRxPacketError(err)}"
            )
    finally:
        if bus.is_connected:
            bus.disconnect(disable_torque=False)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Feetech 단일 모터의 ID를 변경합니다. 반드시 대상 모터 하나만 연결하세요."
    )
    parser.add_argument("--port", required=True, help="예: /dev/so101_left")
    parser.add_argument("--baudrate", type=int, default=1_000_000)
    parser.add_argument("--current-id", type=int, help="현재 ID를 알면 지정, 없으면 단일 모터 스캔")
    parser.add_argument("--new-id", type=int, required=True, help="변경할 새 ID")
    parser.add_argument("--yes", action="store_true", help="확인 프롬프트 생략")
    args = parser.parse_args()

    if not 0 <= args.new_id <= 253:
        raise SystemExit("--new-id 는 0~253 범위여야 합니다.")

    current_id = args.current_id
    if current_id is None:
        current_id = scan_single_motor_id(args.port, args.baudrate)
        print(f"[scan] 감지된 단일 모터 현재 ID: {current_id}")

    if current_id == args.new_id:
        print(f"[skip] 현재 ID와 새 ID가 같습니다: {current_id}")
        return 0

    print(f"[info] port={args.port} baudrate={args.baudrate}")
    print(f"[info] current_id={current_id} -> new_id={args.new_id}")
    print("[warn] 대상 모터 하나만 연결된 상태여야 합니다.")
    if not args.yes:
        answer = input("계속할까요? [y/N]: ").strip().lower()
        if answer != "y":
            print("취소했습니다.")
            return 1

    write_new_id(args.port, args.baudrate, current_id, args.new_id)
    print(f"[done] ID 변경 완료: {current_id} -> {args.new_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
