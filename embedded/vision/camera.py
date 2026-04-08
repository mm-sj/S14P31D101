import pyrealsense2 as rs
import numpy as np
import cv2

# ===== 1. 파이프라인 + 설정 =====
# Pipeline: 카메라에서 프레임을 받아오기
# Config: 어떤 스트림을 어떤 설정으로 받을지 지정

pipeline = rs.pipeline()
config = rs.config()

# ==RGB 스트림 활성화
config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)
# ==Depth 스트림 활성화
config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)

# ==== 2. 스트리밍시작 ====
pipeline.start(config)

#Depth 숫자 데이터를 컬러맵으로 변환해주는 도구
#없으면 회색 이미지로만 보임
colorizer = rs.colorizer()

try:
    while True:
        # ==== 3.프레임 받기
        # Frameset: RGB, Depth 등 프레임 묶음

        frames = pipeline.wait_for_frames()
        color_frame = frames.get_color_frame()
        depth_frame = frames.get_depth_frame()
        
        # 프레임 드랍 시 스킵 (간헐적 USB 지연 등, 정상 상황)
        # 카메라 완전 연결 끊김은 wait_for_frames()에서 예외 발생 → finally로 이동
        if not color_frame or not depth_frame:
            continue
        

        # ===== 4. numpy 배열로 변환 → OpenCV로 화면 출력 =====
        color_image = np.asanyarray(color_frame.get_data())
        depth_colormap = np.asanyarray(colorizer.colorize(depth_frame).get_data())

        # ===== 5. RGB + Depth 나란히 붙여서 출력 =====
        # hstack = 가로로 이어붙이기 (640 + 640 = 1280 너비)
        images = np.hstack((color_image, depth_colormap))

        cv2.imshow('RGB + Depth', images)

        # q 누르면 종료
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

finally:
    # 스트리밍 종료 + 창 닫기
    pipeline.stop()
    cv2.destroyAllWindows()

