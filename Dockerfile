FROM python:3.12-slim

# Prevent bytecode generation and enable unbuffered stdout
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# System deps for psycopg2, reportlab, and git repo cloning
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# Install Python deps
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY backend/. .

# Cloud Run sets PORT env var (default 8080)
ENV PORT=8080

# Expose port
EXPOSE ${PORT}

# Run with gunicorn + uvicorn workers for production
# Cloud Run sends SIGTERM → gunicorn handles graceful shutdown
CMD exec gunicorn app.main:app \
    --bind 0.0.0.0:${PORT} \
    --workers 2 \
    --worker-class uvicorn.workers.UvicornWorker \
    --timeout 120 \
    --graceful-timeout 30 \
    --access-logfile - \
    --error-logfile -