# jetson-test 브랜치 통합 및 버그픽스 최종 보고서

`jetson-test` 브랜치에서 진행된 Jetson Orin Nano 하드웨어 통합 및 안정화 작업 결과 보고서입니다.

---

## 1. 비전 및 추론 최적화 (Vision & Inference Optimization)

### 1.1 Policy Daemon 도입 및 응답 속도 개선
- **문제:** ACT 정책 실행 시마다 모델 가중치를 새로 로드하여 약 35초의 지연시간 발생.
- **수정:** `policy_daemon.py`를 도입하여 모델을 메모리에 상주시키고 Unix Domain Socket을 통해 추론 요청을 처리.
- **결과:** 모드 전환(외출, 집중 등) 응답 속도가 **3-5초** 이내로 단축됨.

### 1.2 YOLO GPU 가속 활성화
- **문제:** YOLOv8 추론이 CPU 백엔드에서 실행되어 CPU 점유율이 97.5%에 달함.
- **수정:** `vision_detector.py`에서 `device=0`을 명시하여 Jetson GPU(CUDA)를 강제 사용.
- **결과:** 전체 시스템 부하가 정상 범위로 하락하고 추론 속도 향상.

### 1.3 비전 파이프라인 자가 회복 로직
- **문제:** USB 대역폭 및 전력 이슈로 인해 D405/D456 카메라에서 `USB EPIPE` 오류 발생 시 스트리밍이 영구 중단됨.
- **수정:** `vision_camera.py`(D456) 및 `vision_D405_camera.py`(D405)에 오류 카운터를 도입하고, 연속 실패 시 파이프라인을 자동으로 해제 후 재초기화하는 로직 추가.
- **참고:** 해당 로직은 퍼셉션/스트리밍 파이프라인에 적용되었으며, ACT 정책용 LeRobot 표준 카메라 모듈은 별도의 안전 패치(Baton-pass 등)를 통해 관리됨.

---

## 2. 하드웨어 점유 및 안정성 (Hardware Stability)

### 2.1 카메라 점유 충돌(EBUSY) 해결 (Baton-pass)
- **문제:** 상시 스트리밍 프로세스(`top_to_server.py`)가 카메라를 점유하고 있어 ACT 정책이 실행되지 못함.
- **수정:** `32_run_policy.sh`에서 정책 실행 전 스트리밍 프로세스에 SIGTERM을 보내 점유를 해제하고, 정책 종료 후 자동 재기동하는 Baton-pass 패턴 적용.

### 2.2 Jetson 2호기(j2) 디바이스 오인 점유 수정
- **문제:** `host.local.env` 미적용 시 정수 인덱스 fallback으로 인해 엉뚱한 디바이스(/dev/video9 등)를 점유.
- **수정:** `j2.sh` 구동 시 환경 변수를 강제 로드하여 `/dev/v4l/by-path/` 경로를 정확히 참조하도록 수정.

---

## 3. 자세 모니터링 시스템 (Posture Monitoring)

### 3.1 PostureEngine Jetson 활성화
- **문제:** 자세 분석 로직이 로컬 테스트용으로만 동작하고 실 기기(j1)에서 비활성 상태였음.
- **수정:** `vision/posture` 모듈을 Jetson 환경에 맞게 활성화하고 감지된 위험 상황을 `SystemLog`로 송출.

### 3.2 프론트엔드 측정 불가 상태 처리
- **문제:** 임베디드가 보낸 `yaw_invalid`, `distance_invalid` 상태값이 프론트엔드에 정의되지 않아 UI 크래시 발생.
- **수정:** `fe/src/types/robot.d.ts` 및 관련 대시보드 컴포넌트(`PosturePanel`, `PostureChart` 등)에 해당 상태 매핑 추가.

---

## 4. 시스템 동기화 및 제어 (System Sync & Control)

### 4.1 모드 제어 진입점 BE 통합
- **문제:** LCD 터치 제어가 백엔드(BE)를 거치지 않아 DB 기록 및 타 장치 상태 동기화가 누락됨.
- **수정:** LCD의 모든 제어 이벤트를 BE API(`/api/robot/mode`) 호출로 일원화.

### 4.2 E-Stop 페이로드 표준화
- **문제:** 음성/LCD 기반 비상 정지 시 프론트엔드 오버레이가 간헐적으로 누락됨.
- **수정:** `ws_publisher` 소스 단에서 `eStopped: true` 필드를 명시적으로 포함하여 브로드캐스트.

---

## 5. 환경 및 의존성 (Environment & Dependencies)

### 5.1 Jetson 전용 Torch Wheel 전환
- **문제:** 표준 Torch wheel이 Orin의 SM_87 아키텍처를 지원하지 않아 `cudaErrorNoKernelImageForDevice` 발생.
- **수정:** `pypi.jetson-ai-lab.io` 미러를 사용하도록 `pyproject.toml` 수정.

### 5.2 Python ABI 충돌 해결
- **문제:** `lerobot`이 요구하는 `numpy>=2`와 `mediapipe` 등이 요구하는 `numpy<2`가 충돌.
- **수정:** `uv`의 `override-dependencies`를 사용하여 1호기 환경에서는 `numpy<2`로 강제 고정 및 `opencv` 버전 하향 조정.

---

### 5.3 주요 라이브러리 확정 버전 (Jetson Orin 기준)

| 라이브러리 | 설정된 버전 범위 | 실제 설치 버전 | 비고 |
| :--- | :--- | :--- | :--- |
| **PyTorch (torch)** | `>=2.2.1, <2.11.0` | **`2.10.0`** | `jetson-ai-lab.io` 전용 빌드 |
| **Torchvision** | `>=0.21.0, <0.26.0` | **`0.25.0`** | SM_87 아키텍처 최적화 |
| **NumPy** | `>=1.26, <2.0` | **`1.26.x`** | ABI 충돌 방지용 고정 |
| **MediaPipe** | `==0.10.14` | **`0.10.14`** | Jetson 공식 지원 마지막 버전 |
| **Ultralytics (YOLO)**| `==8.4.34` | **`8.4.34`** | 추론 및 모델 호환성 고정 |
| **Protobuf** | `<4.0` | **`3.20.x`** | MediaPipe API 호환용 |
| **LeRobot** | `v0.4.4` | **`v0.4.4`** | HF 로봇 제어 프레임워크 |

---

## 공통 패턴 및 유지보수 가이드

1. **카메라 추가 시**: `host.local.env` 매핑 → `32_run_policy.sh` baton 블록 추가 → `record_with_safety.py` ID 매핑 3단계 필수.
2. **모드 추가 시**: BE `/api/robot/mode` 라우트와 `MODE_STEPS` 시퀀스 설정을 우선 확인.
3. **상태 게이트 필드**: 새로운 상태(e_stop 등) 도입 시 consumer(FE)가 아닌 source(Embedded)에서 필드명을 확정하여 송출 권장.
4. **의존성 관리**: `embedded` 디렉토리 내 라이브러리 추가 시 반드시 `uv.lock`을 통해 Jetson 전용 버전이 설치되었는지 교차 확인 필요.
