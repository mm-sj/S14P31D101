import pyrealsense2 as rs
import numpy as np
import cv2
from ultralytics import YOLO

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

# ===== RGB 기준으로 Depth를 정합하는 도구
align = rs.align(rs.stream.color)
# ===== 마우스 클릭한 좌표 저장용 =====
click_point = [320, 240] # 기본값 :화면 중앙

# ===== 모드 전환용 =====
# False: 평소 모드 (detection), True: 자비스 모드 (segmentation)
jarvis_mode = False
# ===== YOLOv8 모델 로드 (시작은 detection) ======
model = YOLO('yolov8n.pt')


def mouse_callback(event, x, y, flags, param):
    """마우스를 클릭하면 그 좌표를 저장"""
    if event == cv2.EVENT_LBUTTONDOWN:
        click_point[0] = x
        click_point[1] = y
        
try:
    # ===== 마우스 콜백 등록 =====
    cv2.namedWindow('DeskMate Vision')
    cv2.setMouseCallback('DeskMate Vision', mouse_callback)


    while True:
        # ==== 3.프레임 받기
        # Frameset: RGB, Depth 등 프레임 묶음

        frames = pipeline.wait_for_frames()
        # ===== 변경: 정합 처리 추가 =====
        # 정합 전: RGB와 Depth의 픽셀 위치가 어긋남
        # 정합 후: RGB 픽셀 (x,y) = Depth 픽셀 (x,y) 일치
        aligned_frames = align.process(frames)

        color_frame = aligned_frames.get_color_frame()  
        depth_frame = aligned_frames.get_depth_frame()  
        
        # 프레임 드랍 시 스킵 (간헐적 USB 지연 등, 정상 상황)
        # 카메라 완전 연결 끊김은 wait_for_frames()에서 예외 발생 → finally로 이동
        if not color_frame or not depth_frame:
            continue
        

        # ===== 4. numpy 배열로 변환 → OpenCV로 화면 출력 =====
        color_image = np.asanyarray(color_frame.get_data())
        depth_colormap = np.asanyarray(colorizer.colorize(depth_frame).get_data())

        # ===== YOLOv8 추론 =====
        # color_image(numpy 배열)를 그대로 넣으면 됨
        # conf=0.5 → 신뢰도 50% 이상만 표시
        results = model(color_image, conf=0.5, verbose=False)

        # ===== 탐지 결과 그리기 ======
        # 자비스 모드면 빨간색, 평소면 초록색
        box_color = (0, 0, 255) if jarvis_mode else (0, 255, 0)

        for box in results[0].boxes:
            # 바운딩박스 좌표 (왼쪽위 x,y -> 오른쪽아래 x,y)
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            # 클래스 이름 (cup 등)
            cls_id = int(box.cls[0])
            label = model.names[cls_id]
            #신뢰도 (0~1)
            confidence = float(box.conf[0])

            # 바운딩박스 중심점의 depth 측정
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            distance = depth_frame.get_distance(cx, cy)
            distance_cm = distance * 100

            # 평소 모드일 때만 바운딩박스 그리기
            # 자비스 모드는 마스크가 윤곽을 보여주므로 박스 불필요
            if not jarvis_mode:
                cv2.rectangle(color_image, (x1, y1), (x2, y2), box_color, 2)

            # 라벨 + 거리는 두 모드 다 표시
            text = f"{label} {confidence:.0%} {distance_cm:.1f}cm"
            cv2.putText(color_image, text, (x1, y1 - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 2)

        # ===== 자비스 모드: 세그멘테이션 마스크 오버레이 =====
        # seg 모델일 때만 마스크가 존재함
        if jarvis_mode and results[0].masks is not None:
            for mask in results[0].masks.data:
                # 마스크를 원본 이미지 크기(640x480)로 변환
                mask_resized = cv2.resize(
                    mask.cpu().numpy(), (640, 480),
                    interpolation=cv2.INTER_NEAREST
                )
                # 마스크 영역을 반투명 빨간색으로 오버레이
                color_image[mask_resized > 0.5] = (
                    color_image[mask_resized > 0.5] * 0.5 +
                    np.array([0, 0, 128]) * 0.5
                ).astype(np.uint8)

        # ===== 현재 모드 화면에 표시 =====
        mode_text = "JARVIS MODE (seg)" if jarvis_mode else "NORMAL MODE (det)"
        mode_color = (0, 0, 255) if jarvis_mode else (0, 255, 0)
        cv2.putText(color_image, mode_text, (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, mode_color, 2)
        cv2.putText(color_image, "v: JARVIS | n: NORMAL | q: QUIT", (10, 465),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

        # ===== 클릭한 지점의 거리 측정 =====
        # get_distance()는 미터 단위로 변환
        # 클릭 좌표가 RGB 영역(0~639) 안에 있을 때만 거리 측정
        if 0 <= click_point[0] < 640 and 0 <= click_point[1] < 480:
            distance = depth_frame.get_distance(click_point[0], click_point[1])
            distance_cm = distance * 100 #cm로 변환

            cv2.circle(color_image, (click_point[0], click_point[1]), 5, (0,255,0), -1)
            cv2.putText(color_image, f"{distance_cm:.1f}cm",
                        (click_point[0] + 10, click_point[1] - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        # ===== 5. RGB + Depth 나란히 붙여서 출력 =====
        # hstack = 가로로 이어붙이기 (640 + 640 = 1280 너비)
        images = np.hstack((color_image, depth_colormap))
        cv2.imshow('DeskMate Vision', images)

        # ===== 키 입력 처리 =====
        key = cv2.waitKey(1) & 0xFF
        # q 누르면 종료
        if key == ord('q'):
            break
        # v 누르면 자비스 모드 ON → seg 모델로 교체
        elif key == ord('v'):
            jarvis_mode = True
            model = YOLO('yolov8n-seg.pt')
            print(">>> JARVIS MODE ON (segmentation)")
        # n 누르면 평소 모드 → detection 모델로 교체
        elif key == ord('n'):
            jarvis_mode = False
            model = YOLO('yolov8n.pt')
            print(">>> NORMAL MODE (detection)")

finally:
    # 스트리밍 종료 + 창 닫기
    pipeline.stop()
    cv2.destroyAllWindows()