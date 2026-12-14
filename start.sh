#!/bin/sh
# Start step: prepare the persistent SQLite location, apply migrations,
# bootstrap the local facility catalogue when the database is empty, then
# run Gunicorn.
set -eu

if [ -n "${SQLITE_PATH:-}" ]; then
    data_dir=$(dirname "$SQLITE_PATH")
    mkdir -p "$data_dir"
    if [ ! -w "$data_dir" ]; then
        echo "SQLite data directory is not writable: $data_dir" >&2
        exit 1
    fi
fi

python manage.py migrate --noinput
python manage.py import_scraped_facilities --if-empty
python manage.py seed_facilities --if-empty

exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-${GUNICORN_WORKERS:-2}}" \
  --timeout "${GUNICORN_TIMEOUT:-60}" \
  --access-logfile - \
  --error-logfile -
