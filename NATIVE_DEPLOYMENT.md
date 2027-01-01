# Native Roamly deployment without Docker

This is the no-Docker deployment path for a small VPS or Windows server. It runs the checked-in FastAPI application directly from a Python virtual environment and keeps the application process behind a reverse proxy that terminates HTTPS.

## 1. Install the application

From the repository directory:

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For Linux, use the equivalent `.venv/bin/python` path. Do not install production dependencies into the operating system Python environment.

## 2. Configure the process environment

Copy `.env.production.example` to a location readable only by the service account. The application reads environment variables; it does not load a dotenv file automatically. Set those values in the service manager or shell environment.

The minimum native launch configuration is:

```text
ROAMLY_ENV=production
SECRET_KEY=<random secret, at least 32 characters>
ROAMLY_ADMIN_TOKEN=<private admin token, at least 16 characters>
ROAMLY_CONTACT_EMAIL=<real monitored contact address>
ROAMLY_ALLOWED_HOSTS=your-domain.example,www.your-domain.example
ROAMLY_SECURE_COOKIES=1
```

Keep the real values out of Git. Enable SMTP and Razorpay using the remaining variables in `.env.production.example` when those workflows are ready.

## 3. Start on Windows

Set the environment values in the service account's process environment, then validate without starting the server:

```powershell
$env:ROAMLY_ENV = "production"
$env:SECRET_KEY = "replace-with-a-real-32-character-secret"
$env:ROAMLY_ADMIN_TOKEN = "replace-with-a-private-admin-token"
$env:ROAMLY_CONTACT_EMAIL = "travel@yourdomain.example"
$env:ROAMLY_ALLOWED_HOSTS = "yourdomain.example,www.yourdomain.example"
$env:ROAMLY_SECURE_COOKIES = "1"

& .\scripts\run_native.ps1 -CheckOnly
```

Start the service in a controlled process manager such as Windows Service Manager, NSSM, or Task Scheduler. The process command is:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1
```

The checked-in helper can start the same process after validation:

```powershell
& .\scripts\run_native.ps1 -HostAddress 127.0.0.1 -Port 8000 -Workers 1
```

Run one worker with SQLite. Move to PostgreSQL before using multiple workers or multiple application instances.

## 4. Start on Linux with systemd

Create `/etc/roamly/roamly.env` with mode `0600`, containing the production variables. Create a service account and deploy the repository to `/opt/roamly`, then install this unit as `/etc/systemd/system/roamly.service`:

```ini
[Unit]
Description=Roamly travel application
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=roamly
Group=roamly
WorkingDirectory=/opt/roamly
EnvironmentFile=/etc/roamly/roamly.env
ExecStart=/opt/roamly/.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1
Restart=on-failure
RestartSec=5
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

Then enable and inspect it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now roamly
sudo systemctl status roamly
sudo journalctl -u roamly -n 100 --no-pager
```

## 5. Put HTTPS in front

Use Nginx, Caddy, IIS, or the VPS provider's reverse proxy to:

1. Serve the configured domain with a trusted certificate.
2. Redirect HTTP to HTTPS.
3. Proxy to `127.0.0.1:8000`.
4. Forward the original `Host` header.
5. Expose `/health/ready` for an external health check.

Do not expose Uvicorn directly to the public network. Verify the public URL with:

```powershell
python scripts/smoke.py --base-url https://your-domain.example
```

## 6. Persistence, updates, and rollback

For a SQLite launch, keep `instance/travel.sqlite3` on persistent disk and schedule `scripts/backup_db.py` daily. It creates a consistent, integrity-checked backup and a SHA-256 sidecar, then retains the newest seven backups by default. Test a backup without changing the live database, then restore only with an explicit confirmation:

```powershell
python scripts/backup_db.py --database instance/travel.sqlite3 --output backups --retention-count 7
python scripts/restore_db.py --backup backups\travel-<timestamp>.sqlite3 --database instance\restore-test.sqlite3 --check-only
python scripts/restore_db.py --backup backups\travel-<timestamp>.sqlite3 --database instance\travel.sqlite3 --confirm
```

For PostgreSQL, use `pg_dump` and `pg_restore` instead. Deploy a tagged commit, install dependencies, run the verification script, restart the service, and keep the previous commit available for rollback.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
```

This guide intentionally does not require Docker. Docker deployment remains documented separately for teams that prefer container operations.
