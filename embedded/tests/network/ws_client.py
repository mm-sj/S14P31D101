import asyncio
import websockets
import logging
import json
import time
import argparse

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("WSClient")

def generate_payload():
    # 실제 비전 파이프라인에서 전달할 JSON 데이터와 유사한 ~1KB 페이로드 생성
    data = {"type": "perception", "timestamp": time.time(), "objects": []}
    for i in range(10):  # 더미 오브젝트 10개 (크기 증가 목적)
        data["objects"].append({
            "object_id": f"obj_{i:03d}",
            "name": "dummy_object",
            "confidence": 0.99,
            "position_3d": {"x": 0.0, "y": 0.0, "z": 0.0},
            "is_displaced": False
        })
    data["posture"] = {"forward_offset_m": 0.0, "neck_duration_min": 0}
    data["drowsy"] = {"is_drowsy": False}
    data["person"] = {"detected": True, "absent_duration_min": 0, "focus_duration_min": 0}
    return json.dumps(data)

async def connect_and_test(uri, interval):
    reconnect_delay = 1.0  # 지수 백오프용 초기 대기 시간
    
    while True:
        try:
            logger.info(f"Connecting to {uri}...")
            async with websockets.connect(uri) as websocket:
                logger.info(f"Successfully connected! Starting RTT test...")
                reconnect_delay = 1.0  # 연결 성공 시 대기 시간 초기화
                
                rtt_list = []
                while True:
                    payload = generate_payload()
                    send_time = time.perf_counter()
                    
                    # 1. 메시지 전송
                    await websocket.send(payload)
                    
                    # 2. 에코 메시지 수신 대기
                    response = await websocket.recv()
                    
                    # 3. 수신 완료 후 시간 측정
                    recv_time = time.perf_counter()
                    
                    rtt_ms = (recv_time - send_time) * 1000.0
                    rtt_list.append(rtt_ms)
                    
                    # 최근 100건에 대한 통계 유지
                    if len(rtt_list) > 100:
                        rtt_list.pop(0)
                        
                    avg_rtt = sum(rtt_list) / len(rtt_list)
                    
                    # 로그 출력 (10ms 초과 시 경고 표시)
                    log_msg = f"RTT: {rtt_ms:.2f} ms | Avg(100): {avg_rtt:.2f} ms | Payload Size: {len(payload)} bytes"
                    if rtt_ms > 10.0:
                        logger.warning(f"{log_msg} (WARNING: Exceeded 10ms!)")
                    else:
                        logger.info(log_msg)
                        
                    await asyncio.sleep(interval) # 지정된 주기만큼 대기
                    
        except websockets.exceptions.ConnectionClosed as e:
            logger.warning(f"Connection closed (code: {e.code}). Reconnecting in {reconnect_delay}s...")
        except ConnectionRefusedError:
            logger.warning(f"Connection refused. Server down? Reconnecting in {reconnect_delay}s...")
        except Exception as e:
            logger.error(f"Unexpected Error: {e}")
            
        # 재연결 대기 및 백오프 증가 (최대 10초)
        await asyncio.sleep(reconnect_delay)
        reconnect_delay = min(reconnect_delay * 2, 10.0)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WebSocket Echo Client")
    parser.add_argument("--uri", type=str, default="ws://127.0.0.1:9000", help="Websocket Server URI")
    parser.add_argument("--interval", type=float, default=1.0, help="Interval between messages in seconds")
    args = parser.parse_args()

    try:
        asyncio.run(connect_and_test(args.uri, args.interval))
    except KeyboardInterrupt:
        logger.info("Client stopped.")
