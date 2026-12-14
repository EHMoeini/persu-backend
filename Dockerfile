FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --no-create-home \
        --shell /usr/sbin/nologin app

COPY requirements.txt requirements-prod.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements-prod.txt

COPY --chown=app:app . .

# The data directory is the mount point for a persistent disk in production.
# Keeping the default inside /app/data also makes the image safe to run without
# an explicit SQLITE_PATH: startup will initialize the database there.
ENV SQLITE_PATH=/app/data/db.sqlite3

# Build-time secrets are placeholders; runtime values are supplied by the environment.
RUN mkdir -p /app/data \
    && DJANGO_DEBUG=false \
    DJANGO_SECRET_KEY=build-only-secret-key-0123456789abcdefghijklmnopqrstuvwxyz \
    AUTH_JWT_SECRET=build-only-jwt-secret-0123456789abcdefghijklmnopqrstuvwxyz \
    python manage.py collectstatic --noinput \
    && chown -R app:app /app

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=5)"

# Default container command: apply migrations, seed mock listings when no real
# facilities exist, then start Gunicorn. The script is idempotent and safe when
# a pre-deploy migration step has already run.
CMD ["sh", "start.sh"]
