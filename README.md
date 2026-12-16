# Persu Backend

## Project Overview

Persu Backend is a Django REST Framework API for phone-based authentication,
authenticated user profiles, public sports-facility search, and paid sports-field
reservations. Users are identified by a normalized E.164 phone number and can
register, log in, refresh sessions, read their profile, and update their nickname
and avatar. Anyone can search facility listings by Persian or English name,
category, type, location, or description, and authenticated users can book a
facility in consecutive one-hour sessions paid through a server-verified payment
flow. Booking dates are accepted and returned in the Jalali calendar while all
timestamps are stored as timezone-aware UTC values.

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
apps/reservations/      Jalali dates, availability, reservations, payments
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

### 4b. Seed facility listings

The repository includes a catalogue of 9,052 scraped sports facilities. Import
it when the database is empty:

```bash
python manage.py import_scraped_facilities --if-empty
```

For a smaller, fully local demo catalogue, use the 26 realistic Persian mock
listings covering football and futsal pitches, swimming pools, tennis,
badminton, table tennis, gyms, yoga, basketball, volleyball, martial arts,
climbing, and a multi-sport hall:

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

The deployment startup script runs
`python manage.py import_scraped_facilities --if-empty` and then
`python manage.py seed_facilities --if-empty` after migrations. An empty
database is therefore populated with the scraped catalogue automatically; the
mock seed is a fallback if the fixture is unavailable. An older mock-only
database is updated with the current Persian listings and has retired English
mock rows removed, while a database that already contains real facilities is
left untouched. When running `runserver` directly, run the seed command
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

### Persistent SQLite deployment

The image is also deployable as a single container with SQLite. The database
must live on a persistent volume or disk; otherwise every new deploy starts
from an empty filesystem. In Docker, use the named volume in
`docker-compose.production.yml`:

```bash
docker compose --env-file .env.production -f docker-compose.production.yml pull
docker compose --env-file .env.production -f docker-compose.production.yml up -d
```

The volume is mounted at `/app/data`, and `SQLITE_PATH` points to
`/app/data/db.sqlite3`. On ArvanCloud Container, mount a persistent disk at
`/app/data` instead. See [DEPLOY_ARVAN.md](DEPLOY_ARVAN.md) for the full
ArvanCloud setup.

On the first start with an empty database, `start.sh` imports the bundled
catalogue of 9,052 scraped facilities. If that fixture is unavailable, it falls
back to the small mock catalogue. Existing databases are not overwritten on
later starts.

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
python manage.py import_scraped_facilities --if-empty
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
| `AUTH_OTP_MOCK_CODE` | `123456` | Fixed code used only when `SMS_PROVIDER=mock`; never use mock mode in production. |
| `AUTH_OTP_TTL_SECONDS` | `120` | OTP challenge lifetime. |
| `AUTH_OTP_MAX_ATTEMPTS` | `5` | Wrong attempts allowed before a challenge is consumed. |
| `SMS_PROVIDER` | `mock` | `mock` or `kavenegar`. Production must use `kavenegar` or another real adapter. |
| `KAVENEGAR_API_KEY` | Empty | Required when `SMS_PROVIDER=kavenegar`; never commit it. |
| `KAVENEGAR_SENDER` | Empty | Required Kavenegar sender line. |
| `KAVENEGAR_OTP_TEMPLATE` | Empty | Optional Kavenegar verify template; when empty the message fallback is used. |
| `KAVENEGAR_OTP_MESSAGE` | `کد ورود شما به Persu: {code}` | Message fallback; must contain `{code}` when no template is configured. |
| `SMS_REQUEST_TIMEOUT_SECONDS` | `10` | Provider request timeout. |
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
| `RESERVATION_TIMEZONE` | `Asia/Tehran` | Timezone used to interpret and render reservation `date`/`startTime` values. Internal timestamps remain UTC. |
| `RESERVATION_PAYMENT_TTL_MINUTES` | `15` | How long an unpaid reservation blocks its slots. |
| `RESERVATION_MAX_SESSIONS` | `12` | Safety cap on consecutive one-hour sessions per booking. |
| `RESERVATION_MAX_PLAYERS` | `100` | Safety cap on the `players` field; the existing data model has no per-facility player limit. |
| `RESERVATION_PAYMENT_REDIRECT_URL` | `http://localhost:3000/payment` | Frontend payment-result page; provider callbacks redirect here with the server-side `paymentId`, `reservationId`, and `status`. |
| `RESERVATION_PAYMENT_SECRET` | Falls back to `DJANGO_SECRET_KEY` | HMAC secret for the local/test mock callback only. Ignored by the Zarinpal adapter. |
| `PAYMENT_GATEWAY` | `mock` | `mock` for offline development/tests or `zarinpal` for the real gateway. Production should set `zarinpal`. |
| `PAYMENT_PUBLIC_BASE_URL` | `http://localhost:8000` | Public backend origin used to build backend-hosted mock checkout URLs. Set to `https://api.persu.fpna.ir` in production. |
| `PAYMENT_HTTP_TIMEOUT_SECONDS` | `15` | Timeout for provider initiation and server-to-server verification requests. |
| `ZARINPAL_MERCHANT_ID` | Empty | Required 36-character Zarinpal merchant id when `PAYMENT_GATEWAY=zarinpal`. Never expose it to the frontend. |
| `ZARINPAL_CALLBACK_URL` | Empty | Required public backend callback, e.g. `https://api.persu.fpna.ir/api/payments/callback`. Do not point this at the frontend. |
| `ZARINPAL_REQUEST_URL` | Zarinpal v4 request endpoint | Optional endpoint override for tests or a sandbox. |
| `ZARINPAL_VERIFY_URL` | Zarinpal v4 verify endpoint | Optional endpoint override for tests or a sandbox. |
| `ZARINPAL_START_PAY_URL` | `https://payment.zarinpal.com/pg/StartPay` | Optional StartPay base URL override. |
| `ZARINPAL_DESCRIPTION` | `Persu facility reservation` | Description sent to Zarinpal. |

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
| POST | `/auth/otp/send` | Creates a hashed, expiring, single-use challenge and dispatches it through the configured SMS provider; returns `{"success": true}`. | None; throttled at 5/min per normalized phone. |
| POST | `/auth/otp/verify` | Validates the latest unconsumed challenge and returns a real access token, refresh token, and user. Creates the user if the phone is unknown. | None; requires `code` in the body; throttled at 10/min per normalized phone. |
| GET | `/api/me` | Returns the authenticated user's profile. | Bearer access token; active user required; CORS enabled. |
| PATCH | `/api/me` | Updates `nickName` and/or `avatar`; returns the updated user. | Bearer access token; active user required; CORS enabled. |
| GET | `/api/facilities` | Searches facility listings; results are paginated. | None; CORS enabled. |
| GET | `/api/facilities/{facility_id}` | Returns full facility details. | None; CORS enabled. |
| GET | `/api/facilities/{facility_id}/availability` | Returns N-hour bookable slots and a price breakdown for a Jalali date. | None; CORS enabled. |
| GET | `/api/reservations` | Lists the authenticated user's reservations (staff see all); paginated. | Bearer access token; active user required. |
| POST | `/api/reservations` | Creates a pending reservation and initiates payment. | Bearer access token; active user required. |
| GET | `/api/reservations/{reservation_id}` | Returns reservation details. | Bearer; owner or staff. |
| POST | `/api/reservations/{reservation_id}/cancel` | Cancels a pending/confirmed reservation before it starts. | Bearer; owner or staff. |
| GET | `/api/payments/callback` | Browser return (`Authority`, `Status=OK\|NOK`); verifies successful Zarinpal payments server-to-server and handles mock-mode returns, then redirects to the frontend result page. | None; provider query params. |
| POST | `/api/payments/callback` | Signed mock-gateway JSON callback for local development and tests. | None; valid HMAC signature required. |
| GET | `/api/payments/mock-checkout` | Backend-hosted mock checkout page with Pay/Cancel controls. Available only when `PAYMENT_GATEWAY=mock`. | None; `authority` query parameter. |
| POST | `/api/payments/mock-checkout` | Applies the mock checkout `success`/`failed` choice and redirects to the frontend result page. | None; mock mode only. |
| POST | `/api/payments/initiate` | Idempotently resumes the existing payment session for a reservation. | Bearer; owner or staff. |
| GET | `/api/payments/{payment_id}` | Returns payment status. | Bearer; owner or staff. |
| POST | `/api/payments/{payment_id}/verify` | Reports server-side state, expires a stale hold, and (with Zarinpal) performs a server-to-server inquiry to recover a missed callback. | Bearer; owner or staff. |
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
| `code` | OTP verify only, required | String, max 16. Must match the latest unconsumed challenge; in mock mode send first and use `AUTH_OTP_MOCK_CODE` (default `123456`). |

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
`{"success": true}` after storing and dispatching a hashed, expiring,
single-use challenge. `/auth/otp/verify` returns the same token-and-user shape
as login and registration. In `SMS_PROVIDER=mock` mode, call send first and use
`AUTH_OTP_MOCK_CODE`; production uses Kavenegar (or another real adapter) and
never exposes the code in an API response. Unknown paths return `404`.

### Facility search

`GET /api/facilities` is public and accepts an optional `q` query parameter.
Search is partial, case-insensitive, and covers name, description, category,
type, and location. Persian/Arabic character variants, ZWNJ, extra spaces, and
small spelling mistakes are normalized. A missing or blank `q` matches every
listing. Results are ordered by relevance (or by name when `q` is blank) and
returned one page at a time. No matches return an empty `results` list.

Optional server-side filters are `city`, `type`, `category`, `sport`,
`min_rating`, `max_price`, and `available`; filters are applied before
pagination. `sport` accepts the frontend families `football`, `paddle`,
`basketball`, and `pool`, plus Persian names such as `فوتبال`, `تنیس`, and
`استخر`. `ordering` accepts `name`, `rating`, or `price`, with a leading `-` for
descending order. The detail response includes a deduplicated `images` gallery
and typed string arrays for `sports` and `amenities`.

Prices exposed by the API (`price`, `pricePerSession`, `totalPrice`, and
`Payment.amount`) are in **Toman**. The scraped fixture also exposes the
original source amount as `price_irr` in IRR; it is informational and is not
used to calculate reservations. The Zarinpal adapter converts Toman to IRR
(multiplying by 10) only inside the provider request; API and database values
remain Toman.

### Reservations and payments

#### Model and lifecycle

A reservation books the **entire facility** for one or more consecutive
one-hour sessions. The minimum is one session (one hour). The current safety cap
is 12 sessions and 100 players, configurable with `RESERVATION_MAX_SESSIONS` and
`RESERVATION_MAX_PLAYERS`; the existing facility data has no per-field player
limit. The backend calculates duration and price and never accepts a
client-supplied price.

Reservation status is separate from payment status:

| Reservation status | Meaning |
| --- | --- |
| `pending_payment` | Created with an active payment session; hourly slots block other bookings until `expires_at`. |
| `confirmed` | Payment was verified server-side; slots remain active. |
| `cancelled` | Cancelled by the owner/staff before start, or cancelled after a failed payment; slots are released. |
| `expired` | The unpaid hold deadline passed; slots are released. |
| `completed` | A confirmed reservation whose end time has passed. |

| Payment status | Meaning |
| --- | --- |
| `initiated` | Payment session exists; reservation is not confirmed. |
| `paid` | Provider payment was verified server-side and the reservation confirmed. |
| `failed` | Gateway reported failure; reservation is cancelled. |
| `cancelled` | Reservation was cancelled while payment was pending. |
| `expired` | Payment hold deadline passed. |

Only a verified provider callback (or a server-to-server provider inquiry from
the verify endpoint) can move a reservation to `confirmed`.

**Refund policy:** v1 does not implement an automatic PSP refund API.
Cancelling a paid reservation marks it cancelled but leaves the payment `paid`
for manual reconciliation. A successful provider charge that arrives after the
hold expired is recorded as `expired` with the provider reference in
`gateway_payload.late_success_reference`; staff must refund it through the
Zarinpal dashboard. This limitation is explicit and should be replaced with an
audited refund workflow before high-volume production use.

#### Availability rules

- `Facility.opening_hours` is parsed best-effort from the first
  `HH:MM - HH:MM` range. Overnight ranges such as `20:00 - 02:00` are supported,
  and `00:00` as a closing time means midnight. Blank or unparseable values fall
  back to 24/7.
- `Facility.availability = false` makes the facility non-bookable.
- Candidate starts are aligned to the opening minute (for example `07:30`,
  `08:30`, ...). A slot is valid only if the whole N-hour block fits before
  closing and starts in the future.
- Pending-payment holds and confirmed reservations both block slots. Expired
  holds are released lazily before availability/booking/list/detail/verify and
  by the `close_reservations` command.
- Availability is computed in `RESERVATION_TIMEZONE` (`Asia/Tehran` by default)
  and returned both as local `start`/`end` (`HH:MM`) and UTC
  `startAt`/`endAt`.

`GET /api/facilities/{facility_id}/availability?date=1405-09-22&sessions=2`
returns candidate blocks and marks each as available or taken:

```json
{
  "facility": {
    "id": "0d92ff6c-71c4-5b18-be83-d42db126cfe8",
    "name": "زمین فوتبال نمونه",
    "type": "فوتبال",
    "city": "تهران",
    "openingHours": "08:00 - 23:00",
    "price": 150000.0,
    "availability": true
  },
  "date": "1405-09-22",
  "gregorianDate": "2026-12-13",
  "timezone": "Asia/Tehran",
  "sessions": 2,
  "durationMinutes": 120,
  "pricePerSession": 150000.0,
  "totalPrice": 300000.0,
  "slots": [
    {
      "start": "10:00",
      "end": "12:00",
      "startAt": "2026-12-13T06:30:00Z",
      "endAt": "2026-12-13T08:30:00Z",
      "available": true
    }
  ]
}
```

#### Creating and managing reservations

`POST /api/reservations` requires a Bearer access token:

```json
{
  "facility": "0d92ff6c-71c4-5b18-be83-d42db126cfe8",
  "date": "1405-09-22",
  "startTime": "10:00",
  "sessions": 2,
  "players": 6
}
```

`date` is Jalali and `startTime` is local. The response is `201` with the pending
reservation, the initiated payment, and a frontend payment URL:

```json
{
  "reservation": {
    "id": "8d9a5b2e-6e8b-4f7a-9c3e-2b1a8f0d4c11",
    "status": "pending_payment",
    "statusDisplay": "Pending payment",
    "facility": {"id": "...", "name": "...", "type": "...", "city": "...", "picture": "", "price": 150000.0},
    "date": "1405-09-22",
    "gregorianDate": "2026-12-13",
    "startTime": "10:00",
    "endTime": "12:00",
    "startAt": "2026-12-13T06:30:00Z",
    "endAt": "2026-12-13T08:30:00Z",
    "sessions": 2,
    "players": 6,
    "pricePerSession": 150000.0,
    "totalPrice": 300000.0,
    "paymentStatus": "initiated",
    "paymentId": "...",
    "canCancel": true,
    "createdAt": "...",
    "confirmedAt": null,
    "cancelledAt": null,
    "cancellationReason": ""
  },
  "payment": {
    "id": "...",
    "gateway": "mock",
    "authority": "mock-...",
    "amount": 300000.0,
    "status": "initiated",
    "reference": "",
    "createdAt": "...",
    "paidAt": null
  },
  "paymentUrl": "http://localhost:8000/api/payments/mock-checkout?authority=mock-..."
}
```

Price is `Facility.price` per one-hour session multiplied by `sessions`, and the
facility price is snapshotted on the reservation. A client-submitted `price`,
`totalPrice`, or unknown field is ignored. The exact availability, opening-hours,
future-time, and overlap checks are repeated on the server during creation.

- `GET /api/reservations` returns the standard paginated envelope. Non-staff
  users see only their own reservations; staff see all. Optional filters:
  `status`, `facility`, `date` (Jalali).
- `GET /api/reservations/{id}` is owner-or-staff.
- `POST /api/reservations/{id}/cancel` is owner-or-staff and only works before
  the start time. It releases all hourly slots and marks an initiated payment
  `cancelled`.

#### Payment workflow and security

`apps/reservations/gateways.py` has two adapters behind one server-side
boundary:

- `PAYMENT_GATEWAY=mock` (default): offline adapter for local development and
  tests. Its `paymentUrl` points to a backend-hosted checkout page, not the
  frontend result page.
- `PAYMENT_GATEWAY=zarinpal`: Zarinpal REST v4 adapter. It sends the amount in
  IRR (API/database values stay in Toman), returns the provider StartPay URL,
  and verifies successful browser returns with the Zarinpal verify endpoint.

Reservation creation initiates one payment and stores a unique provider
authority. The frontend must open the server-provided `paymentUrl`; it must
never construct a provider URL itself.

##### Mock flow

1. With `PAYMENT_GATEWAY=mock`, `POST /api/reservations` and
   `POST /api/payments/initiate` return a backend-hosted URL built from
   `PAYMENT_PUBLIC_BASE_URL`:
   `GET /api/payments/mock-checkout?authority=mock-...`.
2. Opening that URL renders a simple backend checkout page with **Pay now** and
   **Cancel payment** buttons. It never exposes `RESERVATION_PAYMENT_SECRET`
   and does not require frontend signing.
3. **Pay now** posts to `POST /api/payments/mock-checkout` with
   `result=success`, confirms the payment and reservation server-side, and
   redirects to `RESERVATION_PAYMENT_REDIRECT_URL` with `paymentId`,
   `reservationId`, and `status=paid`.
4. **Cancel payment** posts with `result=failed`, marks the payment `failed`,
   cancels the reservation, releases slots, and redirects with `status=failed`.
5. `GET /api/payments/callback?Authority=...&Status=OK|NOK` also works in mock
   mode without frontend signing, and duplicate success callbacks remain
   idempotent. The signed `POST /api/payments/callback` remains available for
   tests and backward compatibility.
6. `POST /api/payments/{id}/verify` never completes a mock payment by itself;
   only the mock checkout/callback does.

##### Zarinpal flow

1. `POST /api/reservations` creates the pending reservation and calls
   Zarinpal `request.json` with the IRR amount, merchant id, and the configured
   backend callback URL.
2. The response stores the authority and returns `paymentUrl` (Zarinpal
   StartPay). A provider failure rolls back the reservation and returns `502`
   `payment_gateway_unavailable`.
3. After payment, Zarinpal redirects the browser to
   `GET /api/payments/callback?Authority=...&Status=OK|NOK`.
4. For `Status=OK`, the backend calls Zarinpal `verify.json` server-to-server,
   checks the authority/amount, and only then confirms the payment and
   reservation in one transaction. The browser query string is never trusted.
5. The backend redirects to `RESERVATION_PAYMENT_REDIRECT_URL` with
   `paymentId`, `reservationId`, and `status`. The frontend then calls
   `GET /api/payments/{id}` or `POST /api/payments/{id}/verify` for canonical
   server state. The verify endpoint also performs a provider inquiry to recover
   a missed callback.

For `Status=NOK`, the pending reservation is cancelled and its slots are
released. The mock POST callback remains available for tests and requires a
valid HMAC-SHA256 signature over `f"{authority}:{amount}:{status}"` using
`RESERVATION_PAYMENT_SECRET`.

- A redirect or frontend success message is never trusted.
- Invalid signatures, unknown authorities, amount mismatches, expired holds, and
  callbacks for cancelled reservations are rejected.
- Duplicate successful callbacks are idempotent and do not re-confirm or create
  a second payment.
- Failed callbacks cancel the reservation and release its slots.
- `POST /api/payments/initiate` with `{"reservationId": "..."}` returns the
  existing session for a pending reservation. It does not create a second
  payment. It returns a `paymentUrl` only while the payment is still
  `initiated`; after confirmation it reports the paid state with an empty URL.
- Unpaid reservations remain `pending_payment` and are never treated as
  confirmed bookings.

**Production note:** set `PAYMENT_GATEWAY=zarinpal`, a real 36-character
`ZARINPAL_MERCHANT_ID`, a public `ZARINPAL_CALLBACK_URL` pointing at
`https://api.persu.fpna.ir/api/payments/callback`, and
`PAYMENT_PUBLIC_BASE_URL=https://api.persu.fpna.ir`. Keep the merchant id and
any provider credentials server-side. `RESERVATION_PAYMENT_REDIRECT_URL` must
point at the real frontend result page (`https://persu.fpna.ir/payment`), not
localhost. Test with a small live transaction before enabling real bookings;
the repository tests use a fake transport and never charge a real card.

#### Scheduled cleanup

Run this command on a schedule (for example every minute) in production:

```bash
python manage.py close_reservations
```

It expires unpaid holds past `expires_at` and marks confirmed reservations whose
end time has passed as `completed`. The same expiration is applied lazily before
availability, booking, list, detail, and verify requests, so abandoned payments
cannot block slots indefinitely even if the scheduler is down.

#### Permissions and error codes

- Facility search, facility detail, and availability are public.
- Reservation list/create/detail/cancel require an active Bearer user.
- Reservation detail/cancel and payment initiate/detail/verify are owner-or-staff.
- Staff can list and inspect all reservations.
- Reservation-specific errors: `invalid_booking`, `facility_unavailable`,
  `slot_unavailable`, `reservation_not_cancellable`,
  `invalid_payment_callback`, `payment_amount_mismatch`, `payment_expired`, and
  `payment_not_payable`.
- The standard error envelope is used, for example:

```json
{"error": {"code": "slot_unavailable", "message": "The requested time slot is no longer available."}}
```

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
GET /api/facilities?sport=pool&city=تهران&available=true
GET /api/facilities?category=Football&min_rating=4.5&ordering=-price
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
| 200 | Successful read, login, refresh, check, update, OTP send/verify, availability, cancellation, or payment-verify response. |
| 201 | Successful registration or reservation creation. |
| 204 | Successful logout. |
| 400 | Invalid request data (`validation_error`), malformed JSON (`invalid_json`), invalid booking (`invalid_booking`), or invalid payment callback (`invalid_payment_callback` / `payment_amount_mismatch`). |
| 401 | Missing or invalid access token, invalid login credentials, invalid/expired refresh token, or invalid OTP code. |
| 403 | Authenticated but not the reservation/payment owner and not staff (`forbidden`). |
| 404 | Unknown route, reservation, payment, or facility (`not_found`). |
| 405 | HTTP method not allowed for the route. |
| 409 | Phone number already registered (`phone_already_registered`), unavailable facility/slot (`facility_unavailable` / `slot_unavailable`), non-cancellable reservation (`reservation_not_cancellable`), or expired/non-payable payment (`payment_expired` / `payment_not_payable`). |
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
- Public endpoints explicitly allow anonymous access: health, registration,
  login, token refresh/logout, OTP challenges, facility search/detail, availability,
  and the verified provider payment callback.
- Reservation endpoints require a Bearer token. Owners can access and cancel
  their own reservations; staff can list and manage all reservations. Payment
  initiate/detail/verify follow the same owner-or-staff rule.
- CORS is enabled for both `/api/*` and `/auth/*`. The default allowed origins
  are `http://localhost:3000` and `http://127.0.0.1:3000`; change them with
  `CORS_ALLOWED_ORIGINS`. Preflight allows `Authorization`, `Content-Type`, and
  the frontend headers `X-App-Version`, `x-platform`, `X-Client-Locale`, and
  `x-seconds-from-utc`.
- There are no role-specific profile permissions. Any active authenticated user
  can read and update only their own profile. Staff additionally have read and
  management access to reservations and payments, as described above.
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
