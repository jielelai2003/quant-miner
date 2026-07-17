FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QM_DATA_ROOT=/data/lake

WORKDIR /app

COPY pyproject.toml README.md ./
COPY qm ./qm
RUN pip install --no-cache-dir ".[api]"

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"

CMD ["uvicorn", "qm.service:app", "--host", "0.0.0.0", "--port", "8000"]
