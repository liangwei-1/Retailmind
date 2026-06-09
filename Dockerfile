FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src

COPY requirements-ai.txt ./requirements-ai.txt
RUN pip install --no-cache-dir -r requirements-ai.txt

COPY app ./app
COPY data ./data
COPY src ./src
COPY README.md ./README.md

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "retailmind.api_fastapi:app", "--host", "0.0.0.0", "--port", "8000"]
