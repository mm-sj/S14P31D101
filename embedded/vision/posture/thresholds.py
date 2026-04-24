"""거북목/자세 감지 튜닝 상수.

모든 판정 임계값은 여기로 모은다. 값은 BJY/KKH 수집 CSV를 `analyze_posture.py`
로 분석한 결과에 기반. 조정 시 `docstring`의 데이터 근거를 함께 업데이트.

카메라: Intel RealSense **D405** (모니터 위 배치 확정). D405는 근거리(10~70cm)
에 강한 센서지만 사용자가 의자에 앉아 ~50~100cm 거리에서 동작하므로 유효
depth 범위를 0.20~1.20m로 확장해서 운용한다. 0.20m 미만은 코 가림, 1.20m
초과는 뒷배경으로 간주.
"""

# ── 임계값: forward_offset (기존 offset 기반 판정 — 참고 지표로만 유지) ──
THRESHOLD_M   = 0.025   # 2.5cm — forward_offset 거북목 판정 기준
WARN_M        = 0.015   # 1.5cm — forward_offset 경계 구간

# ── 임계값: 3D CVA (물리치료 표준) ─────────────────────────────────────
# CVA (Craniovertebral Angle): 귀-어깨 3D 벡터가 수평선과 이루는 각도.
#   정자세(귀가 어깨 바로 위) ≈ 80~90°
#   거북목(귀가 앞으로 돌출)  → 감소
# 카메라가 정면·수평으로 배치되어 카메라 Y축이 실제 수직과 일치한다고 가정
# (책상 47.5cm 높이 정면 배치). 기울어져 있으면 1회 캘리브레이션 필요.
CVA_THRESHOLD_DEG = 52.0   # 이 미만이면 거북목 (실측 기반, 거북목 최대값 54.9° 안전선)
CVA_WARN_DEG      = 56.0   # 경계 구간 (정상 최소값 56.2° 바로 아래)

# ── 임계값: MediaPipe head pose pitch (절대 기준, fallback용) ──────────
# baseline 캘리브레이션 전이나 측정 실패 시에만 쓰는 fallback 임계값.
# 평상시에는 delta 임계값이 메인.
PITCH_WARN_DEG      = 20.0
PITCH_THRESHOLD_DEG = 25.0

# ── Delta 임계값 (baseline 캘리브레이션 기반 — 메인) ───────────────────
# 데이터 분석 결과(BJY/KKH) 기반 공통 값. 개인 정자세 대비 변화량(delta).
# pitch: 값이 커지는 방향(앞으로 숙임)으로 delta 양수
# cva:   값이 작아지는 방향(목이 앞으로 나감)으로 delta 양수
PITCH_DELTA_WARN    = 5.0   # baseline 대비 5° 더 숙이면 경계
PITCH_DELTA_TURTLE  = 7.0
CVA_MP_DELTA_WARN   = 5.0   # baseline 대비 CVA 5° 떨어지면 경계
CVA_MP_DELTA_TURTLE = 8.0

# ── Baseline 캘리브레이션 설정 ────────────────────────────────────────
BASELINE_DURATION_SEC = 3.0   # 샘플링 길이

# ── Depth 유효 범위 (D405 + 의자 좌위 시나리오) ───────────────────────
# D405 기본 스펙은 근거리 10~70cm지만 사용자가 의자에 앉으면 카메라-사용자
# 거리가 50~100cm까지 벌어질 수 있어 상한을 1.20m로 확장. 하한은 카메라
# 모델 최소 감지 거리(~20cm)를 따른다.
DEPTH_MIN_M = 0.20
DEPTH_MAX_M = 1.20

# ── Trunk lean 감지 (가상 hip 기반 척추 축) ────────────────────────────
# baseline 시점 어깨 mid를 anchor로 잡고, 그 바로 아래 VIRTUAL_HIP_OFFSET_M
# 만큼에 가상 hip을 배치 → baseline 척추 벡터 정의. 매 프레임 어깨 mid 위치
# 변화로 척추가 카메라 쪽으로 기울어진 각도(lean_deg) 측정.
# trunk_lean이면 거북목 판정 보류 — 곧은 척추로 상체 숙임/거북목 분리 목적.
VIRTUAL_HIP_OFFSET_M = 0.30   # 좌위 어깨-허리 가정 거리 (카메라 +Y 축 = 아래)
LEAN_THRESHOLD_DEG   = 10.0   # 척추가 baseline 대비 이만큼 기울면 lean
LEAN_WARN_DEG        = 6.0    # 경계 (참고용, 현 우선순위 로직엔 미사용)

# ── Yaw 게이팅 (회전 시 lean + 거북목 모두 invalid — hard 게이팅) ──────
# 머리/어깨가 baseline 대비 회전했거나 어깨 폭이 baseline 대비 일정 비율
# 미만이면(=한쪽이 카메라에 가까워지는 sidelateral 회전) lean·거북목 모두
# 측정 신뢰 불가 → MAIN=YAW_INVALID. 회전 중 perspective shortening으로
# CVA가 떨어져 turtle_neck 오판하던 문제 차단.
YAW_GATE_DEG        = 15.0   # head/shoulder yaw delta 임계
YAW_GATE_DIST_RATIO = 0.75   # 어깨 폭 baseline 대비 이 비율 미만이면 회전

# ── 픽셀 폴백 안전장치 ─────────────────────────────────────────────────
# baseline 어깨 사이 거리(px)가 이 값 미만이면 사용자가 너무 멀리 있다는
# 뜻 → 픽셀 폴백 정확도 신뢰 불가 → lean 픽셀 폴백 비활성.
MIN_BASELINE_SHOULDER_DIST_PX = 50.0

# ── 거리 한계 invalid (카메라 인지 한계 + 의자 뒤로 기댐) ─────────────
# baseline 시점 어깨 z 대비 너무 멀어졌거나 절대 깊이가 일정 이상이면
# 모든 거북목/lean 판정 보류 (MAIN=DISTANCE_INVALID).
DISTANCE_INVALID_DELTA_Z_M = 0.15  # baseline 대비 +15cm 이상 멀어지면 invalid
DISTANCE_INVALID_MAX_Z_M   = 1.00  # 절대 깊이 1.0m 초과면 invalid (D405 권장 트래킹 안전선)
