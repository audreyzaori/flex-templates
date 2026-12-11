FROM python:3.12-slim

WORKDIR /app

# The package is built from src/, so the source must be present before pip install
COPY . .
RUN pip install --no-cache-dir ".[scheduler,redis]" \
    && pip install --no-cache-dir "psycopg[binary]"

ENV PYTHONPATH=/app
ENV API_ONLY=true

# Run as non-root
RUN useradd -m appuser
USER appuser

EXPOSE 8080

CMD ["python", "main.py"]
