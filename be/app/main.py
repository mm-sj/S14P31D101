from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.reason import router as reason_router
from app.api.e_stop import router as e_stop_router
from app.api.objects import router as objects_router
from app.api.robot import router as robot_router
from app.api.history import router as history_router
from app.api.vision import router as vision_router
from app.api.brain import router as brain_router
from app.api.posture import router as posture_router
from app.api.test import router as test_router
from app.api.system import router as system_router
from app.api import ws as ws_module
from app.core.config import is_mock_mode
from app.core.database import create_db

app = FastAPI()

# Vercel FE → Jetson BE 크로스 도메인 허용
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(reason_router)
app.include_router(e_stop_router)
app.include_router(objects_router)
app.include_router(robot_router)
app.include_router(history_router)
app.include_router(vision_router)
app.include_router(brain_router)
app.include_router(posture_router)
# /api/test 는 PC mock 실행(m.sh)에서만 마운트 — j1/j2.sh 운영에선 가짜 페이로드 송출 차단.
if is_mock_mode():
    app.include_router(test_router)
app.include_router(system_router)
app.include_router(ws_module.router)

# 브릿지 + heartbeat 백그라운드 태스크 등록
ws_module.setup(app)


@app.on_event("startup")
def on_startup():
    create_db()


@app.get("/")
def root():
    return {"message": "DeskMate Backend Server"}


@app.get("/health")
def health_check():
    return {"status": "ok"}