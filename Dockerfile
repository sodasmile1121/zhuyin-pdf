FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    ZHUYIN_ENV=production

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY zhuyin ./zhuyin
COPY static ./static

# Run as an unprivileged user
RUN useradd --system --uid 10001 zhuyin
USER zhuyin

# Cloud Run supplies $PORT. One process; concurrency is controlled by Cloud Run and ZHUYIN_CONCURRENCY.
# --no-access-log: uvicorn's access log would print client IPs into our own logs.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log
