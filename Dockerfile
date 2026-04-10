FROM python:3.12-slim

# 작업 디렉토리 설정
WORKDIR /app

# uv 설치
RUN pip install uv

# 패키지 파일 먼저 복사 (캐시 활용)
COPY be/pyproject.toml be/uv.lock ./

# 패키지 설치
RUN uv sync --frozen

# 소스코드 복사
COPY be/ .

# 포트 오픈
EXPOSE 8000

# 서버 실행
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]