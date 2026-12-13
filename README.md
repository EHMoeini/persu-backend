# Persu Backend

## Project Overview

Persu Backend is a Django REST Framework API for phone-based authentication,
authenticated user profiles, and public sports-facility search. Users are
identified by a normalized E.164 phone number and can register, log in, refresh
sessions, read their profile, and update their nickname and avatar. Anyone can
search facility listings by Persian or English name, category, type, location,
or description.

Technologies used:

- Python 3.13
- Django 5.2 LTS
- Django REST Framework 3.16
- Argon2id password hashing
- HS256 access JWTs and opaque, rotating refresh tokens
- SQLite for local development, with PostgreSQL for deployment
- Redis-backed throttling for multi-worker deployments
- Gunicorn and WhiteNoise for production serving
- django-cors-headers for the browser-facing `/api/*` routes
- drf-spectacular for OpenAPI 3, Swagger UI, and ReDoc documentation

Project layout:

```text
config/                 Django project settings and root URL configuration
apps/accounts/          User model, phone normalization, tokens, auth API
apps/resources/         Facility search API, profile API, mock data seeder
apps/common/            Health endpoint and shared error handling
Dockerfile              Production image using Gunicorn and WhiteNoise
docker-compose.yml      PostgreSQL, Redis, and web services for test deployment
requirements-prod.txt   Production dependency alias (includes Gunicorn, PostgreSQL, Redis)
```

## Installation and Setup

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS/Linux
source .venv/bin/activate
```

### 2. Install dependencies

`requirements.txt` contains the full runtime, including Gunicorn, PostgreSQL,
and Redis support:

```bash
pip install -r requirements.txt
```

`requirements-prod.txt` is a production alias for the same set, kept for the
Dockerfile, `build.sh`, and existing deployment commands:

```bash
pip install -r requirements-prod.txt
```

### 3. Configure environment variables

The application ships with production-like test defaults in
`config/settings.py`, so it can start without any environment variables. The
signing keys and database password in that file are test-only placeholders, not
production secrets. Override them with environment variables for any shared
deployment.

Configuration is read from process environment variables. The project does not
load `.env` automatically. `.env.example` lists optional local overrides.

For local development, enable debug mode. Setting explicit secrets is
recommended when your environment is shared:

```powershell
$env:DJANGO_DEBUG = "true"
$env:DJANGO_SECRET_KEY = "replace-with-a-long-random-value"
$env:AUTH_JWT_SECRET = "replace-with-a-different-long-random-value"
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,testserver"
```

On macOS/Linux, use `export NAME=value` instead.

### 4. Set up the database

SQLite is the default and requires no external service:

```bash
python manage.py migrate
```

To use PostgreSQL, install `requirements-prod.txt` (which includes the driver)
or install the driver directly, then set the database variables:

```bash
pip install "psycopg[binary]"

export DB_ENGINE=postgresql
export DB_NAME=persu
export DB_USER=persu
export DB_PASSWORD=replace-me
export DB_HOST=127.0.0.1
export DB_PORT=5432

python manage.py migrate
```

If `DB_PASSWORD` is omitted, the test-only password from `config/settings.py`
is used. Always set a real password for a shared database.

### 4b. Seed optional mock facility listings

The search API starts with an empty database. Populate it with 26 realistic
Persian mock listings covering football and futsal pitches, swimming pools,
tennis, badminton, table tennis, gyms, yoga, basketball, volleyball, martial
arts, climbing, and a multi-sport hall:

```bash
python manage.py seed_facilities
```

The command is idempotent: each mock listing has a stable ID, so rerunning it
updates those rows instead of creating duplicates. It also removes mock rows
from retired catalogue versions, including the old English listings, while
never modifying facilities created by real users. To delete and recreate only
the current mock listings:

```bash
python manage.py seed_facilities --reset
```

The deployment startup script runs `python manage.py seed_facilities --if-empty`
after migrations, so an empty database is populated automatically, an older
mock-only database is updated with the current Persian listings and has retired
English mock rows removed, and a database that already contains real facilities
is left untouched. When running `runserver` directly, run the seed command
manually.

The mock definitions live in `apps/resources/mock_data.py`, so they are easy to
update or extend. Pictures use Wikimedia Commons placeholders; replace them with
production image URLs and confirm licensing or attribution before launch.

### 5. Run the development server

```bash
python manage.py runserver
```

The API is available at `http://127.0.0.1:8000`. The liveness endpoint is
`GET /healthz`.

Optional admin account:

```bash
python manage.py createsuperuser
```

### 6. Run checks and tests

```bash
python manage.py check
python manage.py test

pip install -r requirements-test.txt
pytest
```

For a complete local walkthrough of registration, login, token refresh, CORS,
and testing, see [LOCAL_USAGE.md](LOCAL_USAGE.md).

## Production-Ready Test Deployment

The repository includes a production-oriented stack: Gunicorn, WhiteNoise,
PostgreSQL, and Redis. The Docker setup is intended for a test or staging
environment; use HTTPS and a managed database for production.

### Docker Compose

The stack starts with the built-in test defaults:

```bash
docker compose up --build
```

The web container applies migrations and seeds mock listings only when there
are no real facilities (updating any older mock rows) before starting Gunicorn.

The API listens on `http://localhost:8000`. Check the service and create an
admin account:

```bash
curl http://localhost:8000/healthz
docker compose exec web python manage.py createsuperuser
```

For a shared test deployment, override the defaults with an environment file.
Copy the template, replace every placeholder, and generate independent secrets:

```bash
cp .env.production.example .env.production
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Set `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, and
`CSRF_TRUSTED_ORIGINS` to the test frontend/API origins, then start the stack:

```bash
docker compose --env-file .env.production up --build
```

When an environment file is used, pass it to the other Compose commands too:

```bash
docker compose --env-file .env.production exec web python manage.py createsuperuser
docker compose --env-file .env.production down
```

The API listens on `http://localhost:8000` by default. Change `WEB_PORT` in
`.env.production` if that port is already in use.

Use `down -v` only when you intentionally want to delete the PostgreSQL volume.

### Non-container deployment

The built-in test defaults work without an environment file. For a shared
deployment, set the environment variables first, then run:

```bash
pip install -r requirements-prod.txt
python manage.py migrate
python manage.py seed_facilities --if-empty
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
```

Run `python manage.py check --deploy` before exposing the service. With the
plain-HTTP test defaults it reports the expected HTTPS warnings. Terminate TLS
at a trusted reverse proxy or load balancer, then set
`DJANGO_BEHIND_PROXY=true`, `DJANGO_SECURE_SSL_REDIRECT=true`, and
`DJANGO_SECURE_HSTS_SECONDS=31536000`. The `/healthz` endpoint is exempt from
the HTTPS redirect so internal health checks work.

### Environment variables

The values below are the defaults in `config/settings.py`. The committed
signing keys and database password are test-only placeholders; override them
for any shared deployment.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_DEBUG` | `false` | Production-like default; set `true` for local development. |
| `DJANGO_SECRET_KEY` | Test-only placeholder | Override for shared deployments; use at least 32 random characters. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated hostnames accepted by Django. |
| `DJANGO_SECURE_SSL_REDIRECT` | `false` | Redirect HTTP requests to HTTPS; enable once TLS is available. |
| `DJANGO_BEHIND_PROXY` | `false` | Trust `X-Forwarded-Proto` and `X-Forwarded-Host` from a proxy. |
| `DJANGO_SECURE_HSTS_SECONDS` | `0` | HSTS lifetime; set `31536000` behind HTTPS. |
| `DJANGO_SECURE_COOKIES` | Follows SSL redirect | Mark session and CSRF cookies as Secure. |
| `CSRF_TRUSTED_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Comma-separated trusted origins for Django admin and form posts. |
| `AUTH_JWT_SECRET` | Test-only placeholder | Override for shared deployments; must differ from `DJANGO_SECRET_KEY`. |
| `AUTH_JWT_ISSUER` | `http://localhost:8000` | JWT issuer claim. |
| `AUTH_JWT_AUDIENCE` | `http://localhost:3000` | JWT audience claim. |
| `AUTH_ACCESS_TOKEN_TTL_SECONDS` | `900` | Access-token lifetime in seconds. |
| `AUTH_REFRESH_TOKEN_TTL_SECONDS` | `2592000` | Refresh-token lifetime in seconds (30 days). |
| `AUTH_OTP_MOCK_CODE` | `123456` | Mock OTP code accepted by `/auth/otp/verify`. Tokens are real; only code validation is mocked. |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated browser origins allowed for `/api/*` and `/auth/*`. |
| `DB_ENGINE` | `sqlite` | Use `postgresql` for PostgreSQL. |
| `SQLITE_PATH` | `db.sqlite3` | SQLite database path when using SQLite. |
| `DB_NAME` | `persu` | PostgreSQL database name. |
| `DB_USER` | `persu` | PostgreSQL user. |
| `DB_PASSWORD` | Test-only placeholder | Override for shared or production databases. |
| `DB_HOST` | `127.0.0.1` | PostgreSQL host. |
| `DB_PORT` | `5432` | PostgreSQL port. |
| `DB_CONN_MAX_AGE` | `60` | Persistent database connection lifetime in seconds. |
| `REDIS_URL` | Empty (local memory) | Redis URL for shared throttling cache, for example `redis://redis:6379/1`. |
| `DJANGO_LOG_LEVEL` | `INFO` | Application and Django log level. |
| `WEB_PORT` | `8000` | Host port published by Docker Compose. |
| `WEB_CONCURRENCY` | Empty | Optional Gunicorn worker override; takes precedence over `GUNICORN_WORKERS`. Render sets this automatically. |
| `GUNICORN_WORKERS` | `3` | Fallback Gunicorn worker count when `WEB_CONCURRENCY` is unset. |
| `GUNICORN_TIMEOUT` | `60` | Gunicorn request timeout in seconds. |

## API Documentation

Interactive documentation is generated from the live DRF API with
drf-spectacular:

| URL | Purpose |
| --- | --- |
| `/api/schema/` | OpenAPI 3 schema (YAML by default, JSON via content negotiation). |
| `/api/docs/` | Swagger UI. |
| `/api/redoc/` | ReDoc. |
| `/`, `/docs/`, `/swagger/` | Redirect to Swagger UI. |
| `/redoc/` | Redirect to ReDoc. |

The documentation routes are public. Swagger UI and ReDoc assets are served
from this deployment's own static files, so the docs do not depend on an
external CDN. Protected operations use the Bearer access token: open Swagger UI,
click **Authorize**, and enter the `accessToken` returned
by `/auth/login` or `/auth/register` (not the refresh token). The schema uses
the relative server URL `/`, so it follows the host used to reach the API. When
TLS terminates at a proxy, set `DJANGO_BEHIND_PROXY=true` so Django trusts
`X-Forwarded-Proto`; Render sets the trusted host automatically.

Validate the generated schema with:

```bash
python manage.py spectacular --file schema.yml --validate
```

## API Endpoints

Paths are exact and have no trailing slash. The documentation routes above are
the exception. `/admin/` is the Django admin HTML interface and is not part of
the JSON API.

| Method | Endpoint | Description | Authentication |
| --- | --- | --- | --- |
| GET | `/healthz` | Liveness check; returns `{"status": "ok"}`. | None |
| POST | `/auth/check` | Checks whether a phone number is registered; returns `{"exists": true}` or `{"exists": false}`. | None; throttled at 10/min per normalized phone. |
| POST | `/auth/login` | Authenticates a phone number and password; returns an access token, refresh token, and user. | None; throttled at 5/min per normalized phone. |
| POST | `/auth/register` | Creates a user; returns `201` with an access token, refresh token, and user. | None; throttled at 5/min per normalized phone. |
| POST | `/auth/refresh` | Rotates a refresh token; returns a new access token and refresh token. | None; requires `refreshToken` in the body; throttled at 20/min per token. |
| POST | `/auth/logout` | Revokes the refresh-token family; returns `204` with an empty body. | None; requires `refreshToken` in the body; idempotent; throttled at 30/min per token. |
| GET | `/auth/session` | Returns the authenticated user. | Bearer access token; active user required. |
| POST | `/auth/otp/send` | OTP send stub; returns `{"success": true}` without sending an SMS. | None; throttled at 5/min per normalized phone. |
| POST | `/auth/otp/verify` | Validates the mock OTP code and returns a real access token, refresh token, and user. Creates the user if the phone is unknown. | None; requires `code` in the body; throttled at 10/min per normalized phone. |
| GET | `/api/me` | Returns the authenticated user's profile. | Bearer access token; active user required; CORS enabled. |
| PATCH | `/api/me` | Updates `nickName` and/or `avatar`; returns the updated user. | Bearer access token; active user required; CORS enabled. |
| GET | `/api/facilities` | Searches facility listings by partial Persian/English text; `q` is optional. Results are paginated. | None; CORS enabled. |

### Request fields

Phone-based endpoints are `POST /auth/check`, `/auth/login`, `/auth/register`,
`/auth/otp/send`, and `/auth/otp/verify`.

| Field | Required | Rules |
| --- | --- | --- |
| `countryCode` | Yes | String, max 8. ISO country code such as `US` or `IR`, or a dialing code such as `+1` or `+98`. |
| `phone` | Yes | String, max 32. Normalized to E.164 before lookup or storage. For example, `IR` + `09123456789` becomes `+989123456789`. |
| `password` | Login and register | String, max 128; whitespace-only values are rejected. |
| `fullName` | Register only, optional | String, max 64. Stored as the profile nickname and returned as `nickName`. |
| `code` | OTP verify only, required | String, max 16. Must match `AUTH_OTP_MOCK_CODE` (default `123456`). |

Token endpoints (`/auth/refresh` and `/auth/logout`) require:

| Field | Required | Rules |
| --- | --- | --- |
| `refreshToken` | Yes | String, max 512; whitespace-only values are rejected. |

`PATCH /api/me` accepts only these writable fields:

| Field | Required | Rules |
| --- | --- | --- |
| `nickName` | No | String, max 64; an empty string clears it. |
| `avatar` | No | URL string, max 500; an empty string clears it. |

Identity, phone, and password fields are read-only for this endpoint. Sending
`{}` is a valid no-op.

### Responses

Login and registration return:

```json
{
  "accessToken": "<access token>",
  "refreshToken": "<refresh token>",
  "user": {
    "id": "<uuid>",
    "phone": "+12024561111"
  }
}
```

`/auth/refresh` returns `accessToken` and `refreshToken` without `user`.
`/auth/session` and `/api/me` return `{"user": ...}`. The user object contains
`id`, `phone`, and, when set, `nickName` and `avatar`; empty optional fields are
omitted.

`/auth/logout` returns `204` with no body. `/auth/otp/send` returns
`{"success": true}`. `/auth/otp/verify` returns the same token-and-user shape as
login and registration; only code validation is mocked. Unknown paths return
`404`.

### Facility search

`GET /api/facilities` is public and accepts an optional `q` query parameter.
Search is partial, case-insensitive, and covers name, description, category,
type, and location. Persian/Arabic character variants, ZWNJ, extra spaces, and
small spelling mistakes are normalized. A missing or blank `q` matches every
listing. Results are ordered by relevance (or by name when `q` is blank) and
returned one page at a time. No matches return an empty `results` list.

### Pagination

All collection endpoints use page-number pagination with this envelope:

```json
{
  "count": 120,
  "next": "http://localhost:8000/api/facilities?page=2",
  "previous": null,
  "results": []
}
```

| Query parameter | Default | Rules |
| --- | --- | --- |
| `page` | `1` | 1-based page number. A page beyond the last one returns `404 not_found`. |
| `page_size` | `20` | Number of results per page. Values above the maximum are capped at `100`. |

The default page size is controlled by `API_PAGE_SIZE` and the maximum by
`API_MAX_PAGE_SIZE`. `next` and `previous` are absolute URLs that preserve the
current filters and page size.

Example requests:

```http
GET /api/facilities?q=swimming
GET /api/facilities?q=foot&page=2
GET /api/facilities?city=تهران&page_size=10
GET /api/facilities?q=artificial%20turf
GET /api/facilities?q=%D8%B4%D9%86%D8%A7
GET /api/facilities?q=helicopter
```

Example response:

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "0d92ff6c-71c4-5b18-be83-d42db126cfe8",
      "name": "استخر المپیک تهران",
      "description": "استخر ۵۰ متری با هشت خط، سکوی شروع، استخر کودکان و نجات‌غریق.",
      "category": "Swimming",
      "type": "استخر المپیک",
      "location": "تهران، ونک",
      "price": 350000.0,
      "picture": "https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c3/Swimming_Pool_lanes_and_starting_blocks.jpg/960px-Swimming_Pool_lanes_and_starting_blocks.jpg",
      "rating": 4.7,
      "availability": true
    }
  ]
}
```

### Status codes

| Status | Meaning |
| --- | --- |
| 200 | Successful read, login, refresh, check, update, or OTP stub response. |
| 201 | Successful registration. |
| 204 | Successful logout. |
| 400 | Invalid request data (`validation_error`) or malformed JSON (`invalid_json`). |
| 401 | Missing or invalid access token, invalid login credentials, invalid/expired refresh token, or invalid OTP code. |
| 404 | Unknown route (`not_found`). |
| 405 | HTTP method not allowed for the route. |
| 409 | Phone number already registered (`phone_already_registered`). |
| 415 | Unsupported request media type. |
| 429 | Rate limit exceeded (`rate_limited`). |
| 500 | Unhandled server error (`internal_error`). |

Errors use a consistent envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Invalid request data."
  }
}
```

## Authentication and Authorization

The API uses Bearer access JWTs. Send the token in the request header:

```http
Authorization: Bearer <access token>
```

- Access tokens are HS256 JWTs with a default lifetime of 15 minutes.
- Refresh tokens are opaque values with a default lifetime of 30 days. Only
  their SHA-256 hashes are stored, and each successful refresh rotates the
  token.
- Login and registration create a new refresh-token family and revoke the
  user's previous refresh tokens. Presenting a revoked or reused refresh token
  revokes the whole family.
- Logout revokes the refresh-token family. Access tokens are stateless and
  remain valid until they expire, even after logout.
- `/auth/session`, `GET /api/me`, and `PATCH /api/me` require a valid Bearer
  access token for an active user.
- Public endpoints explicitly allow anonymous access.
- CORS is enabled for both `/api/*` and `/auth/*`. The default allowed origins
  are `http://localhost:3000` and `http://127.0.0.1:3000`; change them with
  `CORS_ALLOWED_ORIGINS`. Preflight allows `Authorization`, `Content-Type`, and
  the frontend headers `X-App-Version`, `x-platform`, `X-Client-Locale`, and
  `x-seconds-from-utc`.
- There are no role-specific API permissions. Any active authenticated user can
  read and update only their own profile.
- Missing, expired, malformed, or wrong-type tokens return `401` with an
  `unauthorized` error code.

## Git Workflow

The repository uses four branch types:

- `main`: production-ready code. It is updated only by intentional releases
  from `develop`.
- `develop`: integration branch for ongoing development.
- `feature/*`: individual features or development tasks, created from
  `develop` and merged back into `develop`.
- `fix/*`: bug fixes, created from `develop` and merged back into `develop`.
  A production hotfix may be branched from `main` and merged back into both
  `main` and `develop`.

Do not commit development work directly to `main`. Create a feature or fix
branch and merge it into `develop` through a pull request or a reviewed local
merge.

Start a new feature:

```bash
git switch develop
git pull --ff-only origin develop
git switch -c feature/my-feature
```

Make changes, then commit and push:

```bash
git add .
git commit -m "feat: describe the change"
git push -u origin feature/my-feature
```

Merge completed work into `develop`:

```bash
git switch develop
git pull --ff-only origin develop
git merge --no-ff feature/my-feature
git push origin develop
```

Start a bug fix the same way:

```bash
git switch develop
git pull --ff-only origin develop
git switch -c fix/my-bug
```

Publish a release by merging `develop` into `main`:

```bash
git switch main
git pull --ff-only origin main
git merge --no-ff develop
git push origin main
```

After a branch is merged, keep it until it is no longer needed; branch cleanup is
a separate, explicit decision.
