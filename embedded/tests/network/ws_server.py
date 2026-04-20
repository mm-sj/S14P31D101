import asyncio
import websockets
import logging
import argparse

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("WSServer")

async def echo_handler(websocket):
    client_ip = websocket.remote_address[0]
    logger.info(f"Client connected: {client_ip}")
    try:
        async for message in websocket:
            # 즉시 에코 (받은 메시지를 그대로 반환)
            await websocket.send(message)
    except websockets.exceptions.ConnectionClosed as e:
        logger.info(f"Client disconnected: {client_ip} (code: {e.code})")
    except Exception as e:
        logger.error(f"Error handling client {client_ip}: {e}")

async def main(host, port):
    logger.info(f"Starting Echo Server on ws://{host}:{port}")
    async with websockets.serve(echo_handler, host, port):
        await asyncio.Future()  # run forever

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WebSocket Echo Server")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host ID to bind to")
    parser.add_argument("--port", type=int, default=9000, help="Port to bind to")
    args = parser.parse_args()
    
    try:
        asyncio.run(main(args.host, args.port))
    except KeyboardInterrupt:
        logger.info("Server stopped.")
