FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen
COPY . .
CMD ["uv", "run", "--no-dev", "uvicorn", "src.interfaces.main:app", "--host", "0.0.0.0", "--port", "8000"]
