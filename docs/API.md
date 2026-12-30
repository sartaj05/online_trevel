# Roamly API quick reference

The API is intentionally small and readable for the academic project. JSON responses use the same destination records rendered by the website.

## Destinations

```text
GET /api/v1/destinations?q=valley&category=Adventure&limit=10&page=1
```

Useful response headers:

- `X-Total-Count` — number of matching destinations.
- `X-Page` — current page.
- `X-Per-Page` — requested page size.

PowerShell example:

```powershell
Invoke-RestMethod "http://127.0.0.1:5000/api/v1/destinations?category=Nature"
```

## Admin booking status

Admin endpoints require the `X-Admin-Token` header configured through `ROAMLY_ADMIN_TOKEN`.

```powershell
$headers = @{ "X-Admin-Token" = "your-local-token" }
$body = @{ status = "confirmed" } | ConvertTo-Json
Invoke-RestMethod "http://127.0.0.1:5000/api/admin/bookings/1/status" -Method Post -Headers $headers -ContentType "application/json" -Body $body
```

The dashboard and CSV export use the same token:

- `GET /admin/bookings`
- `GET /admin/bookings.csv`

## Discovery and readiness

- `GET /api/openapi.json`
- `GET /health`
- `GET /robots.txt`
- `GET /sitemap.xml`
