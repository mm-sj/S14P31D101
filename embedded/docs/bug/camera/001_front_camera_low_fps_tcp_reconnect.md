# 001 — Front 카메라 대시보드 영상 거의 정지화면 문제

작성시간: 2026-05-19T16:45:00+09:00
상태: resolved

## 증상

- 대시보드 Front 카메라 피드가 거의 멈춘 것처럼 느리게 갱신됨.
- 실효 업로드 FPS가 약 4.5fps에 머물렀으며, 체감상 "거의 정지화면" 수준.

## 원인

`vision/be_uploader.py`에서 프레임을 BE로 업로드할 때 `requests.post()`를 매 요청마다 호출하고 있었음.

`requests.post()`는 호출할 때마다 새 TCP 연결을 맺고 끊는다. 로컬 네트워크라도 TCP 3-way handshake에 20~30ms가 소요되고, 이것이 실제 데이터 전송 시간(30~50ms)에 더해져 요청당 총 80ms 이상이 걸렸다.

업로드 워커가 단일 스레드이므로 이 레이턴시가 그대로 실효 FPS 상한이 되었다 (1000ms / 80ms ≈ 12fps 이론치, 실측 4.5fps).

추가로 `upload_interval = 0.2`(5fps)로 설정되어 있어 의도적으로도 낮은 상태였음.

## 수정

**`vision/be_uploader.py`**
- `requests.Session()` 도입 — 프로세스 내 TCP 연결을 keep-alive로 재사용.
- 이후 요청은 핸드셰이크 없이 데이터 전송만 수행하여 레이턴시 대폭 감소.

**`scripts/vision_to_server.py`**
- `upload_interval` 0.2s → 0.067s (5fps → 15fps 목표).

## 결과

수정 후 영상 갱신 속도 정상화 확인.
