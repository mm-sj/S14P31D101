import cv2
import os
import requests
import time
import threading
import argparse

# S14P31D101-307: BACKEND_HOST 환경변수로 default override 가능 (default 192.168.100.230)
_BACKEND_HOST = os.getenv("BACKEND_HOST", "192.168.100.230")

class VisionSender:
    def __init__(self, backend_url: str, camera_id: str, camera_index: int = 0):
        self.backend_url = f"{backend_url}/api/vision/upload/{camera_id}"
        self.camera_id = camera_id
        self.camera_index = camera_index
        self.is_running = False

    def start(self):
        self.is_running = True
        self.thread = threading.Thread(target=self._run)
        self.thread.daemon = True
        self.thread.start()
        print(f"🚀 [Sender] {self.camera_id} 카메라 송신 시작 (Index: {self.camera_index})")

    MAX_CAMERA_RETRIES = 10
    INITIAL_RETRY_DELAY = 1.0
    MAX_RETRY_DELAY = 10.0

    def _run(self):
        # 카메라 연결 (일반 웹캠 기준)
        cap = cv2.VideoCapture(self.camera_index)

        # 해상도 설정 (네트워크 부하를 줄이기 위해 640x480 권장)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        retry_delay = self.INITIAL_RETRY_DELAY
        retry_count = 0

        try:
            while self.is_running:
                ret, frame = cap.read()
                if not ret:
                    retry_count += 1
                    if retry_count > self.MAX_CAMERA_RETRIES:
                        print(f"[Sender] {self.camera_id} 카메라 재시도 {self.MAX_CAMERA_RETRIES}회 초과, 종료")
                        break
                    print(f"[Sender] {self.camera_id} 카메라 읽기 실패 ({retry_count}/{self.MAX_CAMERA_RETRIES}), {retry_delay:.1f}s 후 재시도")
                    time.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, self.MAX_RETRY_DELAY)
                    cap.release()
                    cap = cv2.VideoCapture(self.camera_index)
                    continue

                # 카메라 정상 → 재시도 카운터 초기화
                retry_count = 0
                retry_delay = self.INITIAL_RETRY_DELAY

                # 1. JPEG로 압축 (퀄리티 70 정도로 조절하여 속도 확보)
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])

                # 2. 백엔드로 POST 전송
                try:
                    files = {'file': (f'{self.camera_id}.jpg', buffer.tobytes(), 'image/jpeg')}
                    response = requests.post(self.backend_url, files=files, timeout=2.0)
                    # 너무 빨리 보내면 백엔드가 힘들 수 있으니 약간의 대기 (약 15~20fps)
                    time.sleep(0.05)
                except Exception as e:
                    print(f"[Sender] 전송 에러: {e}")
        finally:
            cap.release()

    def stop(self):
        self.is_running = False
        if hasattr(self, 'thread'):
            self.thread.join()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Jabis Vision Sender")
    parser.add_argument("--url", default=f"http://{_BACKEND_HOST}:8000",
                        help="Backend URL (env: BACKEND_HOST 으로 host override 가능)")
    parser.add_argument("--id", required=True, choices=["top", "front", "arm-left", "arm-right"], help="Camera ID")
    parser.add_argument("--idx", type=int, default=0, help="Camera Device Index")
    
    args = parser.parse_args()

    sender = VisionSender(args.url, args.id, args.idx)
    sender.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🛑 송신 중단")
        sender.stop()
