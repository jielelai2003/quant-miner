FROM python:3.13-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src

RUN apt-get update \
    && apt-get install --yes --no-install-recommends build-essential cmake ninja-build \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY qm ./qm
COPY cpp ./cpp

RUN python -m pip wheel --wheel-dir /wheels ".[api]"


FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QM_DATA_ROOT=/data/lake

RUN useradd --create-home --uid 10001 quant-miner \
    && mkdir -p /data/lake \
    && chown quant-miner:quant-miner /data/lake

COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheels "quant-miner[api]" \
    && rm -rf /wheels \
    && python -c "from qm.execution import cpp_available; assert cpp_available()"

USER quant-miner
WORKDIR /home/quant-miner

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"

CMD ["uvicorn", "qm.service:app", "--host", "0.0.0.0", "--port", "8000"]
