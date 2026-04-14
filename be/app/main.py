from fastapi import FastAPI
from app.api.reason import router as reason_router
from app.api.e_stop import router as e_stop_router

app = FastAPI()

app.include_router(reason_router)
app.include_router(e_stop_router)


@app.get("/")
def root():
    return {"message": "DeskMate Backend Server"}

@app.get("/health")
def health_check():
    return {"status": "ok"}