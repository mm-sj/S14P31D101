from fastapi import FastAPI
from app.api.reason import router as reason_router
from app.api.e_stop import router as e_stop_router
from app.api.objects import router as objects_router
from app.api.robot import router as robot_router
from app.api.history import router as history_router
from app.core.database import create_db

app = FastAPI()

app.include_router(reason_router)
app.include_router(e_stop_router)
app.include_router(objects_router)
app.include_router(robot_router)
app.include_router(history_router)


@app.on_event("startup")
def on_startup():
    create_db()


@app.get("/")
def root():
    return {"message": "DeskMate Backend Server"}


@app.get("/health")
def health_check():
    return {"status": "ok"}