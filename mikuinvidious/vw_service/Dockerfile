FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

ARG PIP_INDEX_URL=https://pypi.org/simple

RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} \
    vowpalwabbit \
    fastapi \
    uvicorn[standard]

RUN mkdir -p /data/vw_models

COPY server.py /app/server.py

EXPOSE 8090

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "1"]
