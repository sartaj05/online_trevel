# Roamly Public Deployment Guide

This guide explains how to move Roamly from the repository to a public HTTPS deployment. It is written for a small production or portfolio launch. The no-Docker native path is documented in `NATIVE_DEPLOYMENT.md`; the Docker path remains available below for teams that use containers.

## Current deployment shape

```text
Browser
  -> HTTPS / custom domain
  -> Hosting provider or reverse proxy
  -> Roamly Docker container
  -> FastAPI + Uvicorn
  -> SQLite database in /app/instance
```

The repository already includes:

- `NATIVE_DEPLOYMENT.md` for direct Python, Windows, and systemd deployment without Docker
- `Dockerfile` for the production container
- `compose.yaml` for a persistent local/VPS deployment
- `.env.production.example` for required configuration
- `/health/live` for process liveness
- `/health/ready` for database readiness
- `/health/providers` for optional provider configuration
- `/metrics` for dependency-free Prometheus-style process metrics
- `scripts/smoke.py` for post-deployment checks
- `scripts/monitor.py` for readiness polling and optional webhook alerts
- `scripts/backup_db.py` for consistent SQLite backups

## 1. Choose a hosting provider

Use a provider that supports all of the following:

- Dockerfile-based deployment
- Custom domains and managed HTTPS certificates
- Environment secrets
- Persistent storage mounted at `/app/instance`
- Health checks
- Application logs and restart policies

Before deploying, record these values:

```text
Provider: ______________________________
Service name: __________________________
Public URL: ____________________________
Database storage location: /app/instance
Deployment date: _______________________
```

For a portfolio/demo launch, SQLite with persistent storage is acceptable. For multiple application instances, high traffic, or business-critical bookings, use the PostgreSQL option described below before launch.

## 2. Configure the domain name

1. Register or choose a domain.
2. Add the DNS record requested by the hosting provider, usually an `A` or `CNAME` record.
3. Add the same hostnames to `ROAMLY_ALLOWED_HOSTS`.
4. Wait for DNS propagation.
5. Open the domain in a browser and confirm that it redirects or serves over HTTPS.

Example:

```env
ROAMLY_ALLOWED_HOSTS=roamly.example,www.roamly.example
```

Do not use `*` for `ROAMLY_ALLOWED_HOSTS` in production. The application intentionally rejects wildcard trusted hosts when `ROAMLY_ENV=production`.

## 3. Create production secrets

Never commit real secrets to Git, paste them into frontend JavaScript, or store them in `.env.example` files.

Required values:

```env
ROAMLY_ENV=production
SECRET_KEY=<random value with at least 32 characters>
ROAMLY_ADMIN_TOKEN=<private value with at least 16 characters>
ROAMLY_CONTACT_EMAIL=<real public contact address>
ROAMLY_ALLOWED_HOSTS=your-domain.example,www.your-domain.example
ROAMLY_SECURE_COOKIES=1
```

PowerShell example for generating values:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

Optional provider settings:

```env
ROAMLY_WEATHER_PROVIDER_ENABLED=1
ROAMLY_PROVIDER_TIMEOUT_SECONDS=5
ROAMLY_PROVIDER_CACHE_TTL_SECONDS=1800
OPENTRIPMAP_API_KEY=<server-side key only>
GOOGLE_PLACES_API_KEY=<server-side key only>
```

Add these values through the hosting provider's secret/environment settings. Do not commit the real `.env` file.

## 4. Enable HTTPS

Use the hosting provider's managed TLS certificate when available. If using your own VPS or reverse proxy:

- Terminate TLS at the reverse proxy.
- Forward requests to the container on its internal port.
- Redirect HTTP to HTTPS.
- Keep `ROAMLY_SECURE_COOKIES=1`.
- Verify that `/health/ready` works through the HTTPS domain.

The application already sends security headers including CSP, frame protection, content-type protection, referrer policy, and cross-origin restrictions.

For public booking and contact forms, enable Cloudflare Turnstile after creating a site key and secret key. The server performs the verification; the secret is never sent to browser code. The forms also include a hidden honeypot field as a lightweight fallback.

```env
ROAMLY_TURNSTILE_ENABLED=1
ROAMLY_TURNSTILE_SITE_KEY=<public site key>
ROAMLY_TURNSTILE_SECRET_KEY=<server-side secret key>
```

## 5. Configure the database and email workflow

### Database

The default database is SQLite at:

```text
/app/instance/travel.sqlite3
```

The directory must be a persistent volume. Without persistent storage, bookings, reviews, contact messages, saved trips, and provider cache can disappear when the container is recreated.

Use SQLite for a small single-instance portfolio deployment. Set `ROAMLY_DATABASE_URL` for PostgreSQL when you need concurrent workers, horizontal scaling, managed database backups, or stronger operational guarantees. The application uses the same API and schema on either backend.

To migrate an existing SQLite database into PostgreSQL, install the dependencies from `requirements.txt`, create an empty PostgreSQL database, and run:

```powershell
python scripts/migrate_sqlite_to_postgres.py --sqlite instance/travel.sqlite3 --postgres-url "postgresql://roamly:<password>@<host>:5432/roamly"
```

The migration preserves primary keys and resets PostgreSQL sequences. It refuses to write into a non-empty target. After checking the migration, configure `ROAMLY_DATABASE_URL` in the native service environment and restart the application. Do not run SQLite backup commands against the PostgreSQL database; use `pg_dump` and `pg_restore` for PostgreSQL backups.

### Email

The application can send booking and contact notifications through a provider-neutral SMTP configuration. Set `ROAMLY_EMAIL_ENABLED=1` and provide the SMTP values in the deployment secret manager before launch.

Before using it as a real business workflow, verify the server-side email integration for:

- Booking request confirmation
- Admin notification for a new booking
- Traveller notification when an admin confirms, cancels, or completes a booking
- Contact-message notification and acknowledgement
- Cancellation request notification
- Newsletter subscription confirmation, if required

Keep SMTP credentials or email-provider API keys in the deployment secret manager. Never expose them to browser JavaScript.

### Razorpay payments

Razorpay checkout is disabled by default. To enable it, create a Razorpay account and add the server-side credentials through the deployment secret manager:

```env
ROAMLY_RAZORPAY_ENABLED=1
ROAMLY_RAZORPAY_KEY_ID=<Razorpay key ID>
ROAMLY_RAZORPAY_KEY_SECRET=<Razorpay key secret>
ROAMLY_RAZORPAY_WEBHOOK_ENABLED=1
ROAMLY_RAZORPAY_WEBHOOK_SECRET=<separate Razorpay webhook secret>
ROAMLY_RAZORPAY_API_BASE_URL=https://api.razorpay.com/v1
ROAMLY_RAZORPAY_CURRENCY=INR
ROAMLY_RAZORPAY_TIMEOUT_SECONDS=10
```

The booking confirmation page creates a Razorpay order from the current booking quote in paise, opens Razorpay Checkout, and verifies the returned signature on the server before marking the payment order as paid. The webhook endpoint is `/api/v2/payments/razorpay/webhook`; configure it in Razorpay Dashboard with the separate webhook secret. The booking remains `pending` until an administrator confirms it. Only the public key ID is sent to the browser; the key secret stays server-side. Use Razorpay test keys for staging and live keys only after completing the provider's account and webhook/payment operations setup.

For each launch environment, verify a successful payment, a failed payment, and a closed checkout. Refunds and reconciliation remain an operational workflow to complete before a business-critical launch.

## 6. Deploy natively without Docker

Follow [`NATIVE_DEPLOYMENT.md`](NATIVE_DEPLOYMENT.md) for the supported native path. It covers virtual-environment installation, required production environment variables, Windows process startup, a Linux systemd unit, reverse-proxy HTTPS, persistent storage, and rollback.

The Windows validation/start helper is:

```powershell
& .\scripts\run_native.ps1 -CheckOnly
& .\scripts\run_native.ps1 -HostAddress 127.0.0.1 -Port 8000 -Workers 1
```

Use one worker with SQLite. Configure PostgreSQL before adding workers or running more than one application instance.

## 7. Deploy with Docker Compose

For a local machine or VPS with Docker Compose:

```powershell
Copy-Item .env.production.example .env
# Edit .env and replace every placeholder with real deployment values.

docker compose up --build -d
docker compose ps
docker compose logs --tail=100 roamly
```

The Compose file:

- Runs Roamly in production mode
- Publishes port `8000` by default
- Requires production secrets
- Mounts a named volume at `/app/instance`
- Restarts the service after failure
- Uses `/health/ready` as the container health check

## Managed platform deployment

For a managed Docker platform:

1. Connect the Git repository.
2. Select Dockerfile/container deployment.
3. Use the platform-provided `PORT` environment variable.
4. Set the variables from `.env.production.example` in the platform secret manager.
5. Configure a persistent disk mounted at `/app/instance`.
6. Set the health-check path to `/health/ready`.
7. Attach the custom domain and enable HTTPS.
8. Run the smoke test against the public URL.

The container command already supports a platform `PORT` value:

```text
uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}
```

## Post-deployment verification

Run this from a machine that can reach the public URL:

```powershell
python scripts/smoke.py --base-url https://your-domain.example --expect-production
```

The non-destructive launch smoke test also checks the legal pages, metrics, required security headers, HTML CSRF rejection, JSON validation rejection, and admin authentication. See `LAUNCH_CHECKLIST.md` for the full handoff checklist.

Then manually verify:

- Homepage loads over HTTPS.
- `/docs` opens only if public API documentation is acceptable for your launch.
- Destination search and filters work.
- A booking request creates a reference.
- Booking status lookup works with the reference and matching email.
- Contact form submits successfully.
- Newsletter subscription returns feedback.
- Saved trips survive a page refresh.
- Admin endpoints reject requests without `X-Admin-Token`.
- `/health/ready` reports `status=ok` and `database=ok`.

## Backups and recovery

Create a consistent, integrity-checked SQLite backup before maintenance:

```powershell
python scripts/backup_db.py --database instance/travel.sqlite3 --output backups --retention-count 7
```

Each backup includes a SHA-256 sidecar. Verify a backup without modifying the live database with:

```powershell
python scripts/restore_db.py --backup backups\travel-<timestamp>.sqlite3 --database instance\restore-test.sqlite3 --check-only
```

Restore a verified backup only after confirming the target explicitly:

```powershell
python scripts/restore_db.py --backup backups\travel-<timestamp>.sqlite3 --database instance\travel.sqlite3 --confirm
```

For Compose, run the backup inside the container or mount/copy the persistent volume to a secure backup location. Store backups outside the application container, encrypt them where appropriate, and periodically test restoring one.

Minimum backup policy:

- Daily automated backup
- One retained weekly backup
- At least one backup outside the primary host
- Restore test at least once per month
- Never commit backup files to Git

## Monitoring and operations

Monitor these signals:

- HTTP 5xx rate
- Response latency
- Container restarts
- Disk usage for `/app/instance`
- Failed readiness checks
- Rate-limit responses (`429`)
- Provider failures from `/health/providers`
- Booking and contact-message counts in the admin dashboard

The application emits one-line structured JSON logs in production by default. Set `ROAMLY_LOG_FORMAT=text` for local-readable logs or `ROAMLY_LOG_LEVEL=DEBUG` temporarily while diagnosing a controlled environment. The `/metrics` endpoint exposes request totals, 5xx totals, and average duration without application secrets.

Run a one-shot readiness monitor from a scheduler:

```powershell
python scripts/monitor.py --base-url https://your-domain.example
```

For a long-running monitor, use `--watch`. Set `ROAMLY_ALERT_WEBHOOK_URL` or pass `--alert-webhook` to send JSON `down` and `recovered` notifications to a provider-neutral webhook endpoint. Keep the monitor outside the application host when possible.

Keep the request ID from response headers when investigating a failure:

```text
X-Request-ID: <request identifier>
```

## Rollback checklist

If a deployment fails:

1. Check the container logs.
2. Check `/health/ready`.
3. Confirm all required environment variables are present.
4. Roll back to the previous image or Git commit.
5. Keep the persistent database volume intact.
6. Run the smoke test again.
7. Restore the latest verified database backup only if data corruption occurred.

Do not delete the persistent database volume as a first troubleshooting step.

## Interview explanation

Use this short explanation in a two-year-experience interview:

> Roamly is a production-oriented FastAPI travel platform. I built typed v2 APIs, server-side validation, booking and cancellation workflows, provider integrations with caching and fallbacks, admin operations, responsive frontend interactions, security headers, rate limiting, Docker deployment, health checks, CI validation, smoke tests, and SQLite backup tooling. The application is ready to deploy publicly once hosting, domain, secrets, email, and production database decisions are configured.

## Final go-live checklist

- [ ] Hosting provider selected
- [ ] Persistent storage configured at `/app/instance`
- [ ] Domain DNS configured
- [ ] HTTPS active
- [ ] `ROAMLY_ENV=production`
- [ ] Strong `SECRET_KEY` configured
- [ ] Private `ROAMLY_ADMIN_TOKEN` configured
- [ ] Explicit `ROAMLY_ALLOWED_HOSTS` configured
- [ ] `ROAMLY_SECURE_COOKIES=1`
- [ ] Provider keys stored as server-side secrets, if used
- [ ] Email notification plan completed
- [ ] Database backup schedule configured
- [ ] Monitoring and logs configured
- [ ] Smoke test passed against the public URL
- [ ] Booking, contact, newsletter, and admin workflows manually verified

