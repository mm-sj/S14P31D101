from fastapi import FastAPI

app = FastAPI()

@app.get("/")
def root():
    return {"message": "DeskMate Backend Server"}

@app.get("/health")
def health_check():
    return {"status": "ok"}