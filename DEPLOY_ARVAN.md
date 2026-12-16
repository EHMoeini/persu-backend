# Deploying on ArvanCloud Container

This backend can run as a single container with SQLite, or with PostgreSQL. For
the current production setup, SQLite is kept on an ArvanCloud **persistent
disk** so a new image deploy does not erase the database.

## 1. Build and publish the image

Pushing to `main` builds and publishes:

```text
ghcr.io/ehmoeini/persu-backend:latest
```

The image's default command is `sh start.sh`. Startup:

1. creates/uses the SQLite directory;
2. applies migrations;
3. imports the bundled catalogue of 9,052 scraped facilities only when the
   facilities table is empty;
4. seeds the small mock catalogue only if the scraped import did not create
   facilities;
5. starts Gunicorn.

Steps 3 and 4 are skipped on later restarts, so an existing database is not
rewritten on every deploy.

## 2. Create the application

In **ArvanCloud Container → New Application → Container Image**, use:

| Setting | Value |
| --- | --- |
| Image | `ghcr.io/ehmoeini/persu-backend:latest` |
| Port | `8000` |
| Health check path | `/healthz` |
| Command | leave empty so the image's `sh start.sh` is used |

If the GHCR package is private, add the registry credentials in ArvanCloud or
make the package readable by the deployment.

## 3. Add the persistent disk

In the application's **Disk** section, add a disk and mount it at:

```text
/app/data
```

Do **not** mount it at `/app`; that would hide the application files. The
container writes:

```text
/app/data/db.sqlite3
```

The image creates `/app/data` with the `app` user as owner. If the platform
mounts the disk as root and the container cannot write to it, adjust the disk
ownership or run the container with the platform's supported UID.

## 4. Environment variables

Copy `.env.production.example` and replace every placeholder. At minimum, the
application needs:

```env
DJANGO_DEBUG=false
DJANGO_BEHIND_PROXY=true
DJANGO_ALLOWED_HOSTS=api.persu.fpna.ir,persu.fpna.ir,backend,localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=https://persu.fpna.ir
CSRF_TRUSTED_ORIGINS=https://persu.fpna.ir,https://api.persu.fpna.ir

AUTH_JWT_ISSUER=https://api.persu.fpna.ir
AUTH_JWT_AUDIENCE=https://persu.fpna.ir

DB_ENGINE=sqlite
SQLITE_PATH=/app/data/db.sqlite3

RESERVATION_TIMEZONE=Asia/Tehran
RESERVATION_PAYMENT_REDIRECT_URL=https://persu.fpna.ir/payment
PAYMENT_PUBLIC_BASE_URL=https://api.persu.fpna.ir

REDIS_URL=redis://<redis-host>:6379/1
```

Keep `DJANGO_SECRET_KEY`, `AUTH_JWT_SECRET`, and
`RESERVATION_PAYMENT_SECRET` in the platform's environment settings or a
secret manager. Never commit them or print them in logs.

The chatbot should use:

```env
PERSU_BACKEND_URL=https://api.persu.fpna.ir
```

## 5. Verify the deployment

After the application starts, check the API from outside:

```bash
curl -s https://api.persu.fpna.ir/healthz
curl -s 'https://api.persu.fpna.ir/api/facilities?page_size=5'
```

The facilities response must have `count > 0`. Then verify a facility and a
Jalali availability date:

```bash
curl -s 'https://api.persu.fpna.ir/api/facilities/<facility-id>'
curl -s 'https://api.persu.fpna.ir/api/facilities/<facility-id>/availability?date=1405-09-30'
```

Verify that the configured redirect is the production frontend, not localhost:

```text
https://persu.fpna.ir/payment
```

You can also run the same checks from the application console:

```bash
python manage.py showmigrations
python manage.py shell -c "from apps.resources.models import Facility; print(Facility.objects.count())"
```

## 6. Docker Compose alternative

For a Docker host, use the production compose file. The `persu_sqlite` named
volume is outside the container lifecycle and survives replacement deploys:

```bash
docker compose --env-file .env.production -f docker-compose.production.yml pull
docker compose --env-file .env.production -f docker-compose.production.yml up -d
```

The compose file starts Redis for backend throttling. If Redis is managed
separately, remove the `redis` service and set `REDIS_URL` to the external URL.

## 7. Backups

ArvanCloud supports disk snapshots. For an application-level SQLite backup,
run:

```bash
python -c "import sqlite3; src=sqlite3.connect('/app/data/db.sqlite3'); dst=sqlite3.connect('/app/data/db.sqlite3.backup'); src.backup(dst); dst.close(); src.close()"
```

Never use `docker compose down -v` or delete the persistent disk unless you
intend to erase the database.
