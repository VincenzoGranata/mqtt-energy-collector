FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . && useradd --create-home --uid 1000 collector \
    && mkdir -p /data && chown collector /data

USER collector
VOLUME ["/data"]
ENV EC_STORAGE__SQLITE_PATH=/data/energy.db

ENTRYPOINT ["energy-collector"]
