"""거북목/자세 감지 엔진 패키지.

모듈 구성
---------
- thresholds : 튜닝 상수 (CVA/pitch/yaw/lean/depth/distance/baseline)
- geometry   : 순수 기하 계산 (CVA 3D/MP, shoulder, forward offset)  — Phase 2
- calibrator : BaselineCalibrator                                    — Phase 3
- classifier : status_from_delta, resolve_main_status                — Phase 4
- types      : PostureResult dataclass                                — Phase 5
- engine     : PostureEngine                                          — Phase 5
"""
