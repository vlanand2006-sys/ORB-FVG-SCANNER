# Python 3.12 container for Vercel Daemons (and Docker Compose)
# Build context is repository root (configured via vercel.json daemons.*.root = ".")
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/app /app/backend/app
COPY backend/main.py /app/backend/main.py
COPY worker/worker.py /app/worker/worker.py

CMD ["python", "/app/worker/worker.py"]
