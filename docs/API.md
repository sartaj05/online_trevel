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

## Native FastAPI v2

The typed v2 surface is documented automatically at `http://127.0.0.1:8000/docs`:

- `GET /api/v2/destinations` returns a typed paginated response.
  It also returns `X-Total-Count`, `X-Page`, `X-Per-Page` and `X-Total-Pages` headers for clients that paginate without parsing the body.
  Supported filters are `q`, `category`, `min_price`, `max_price`, `sort`, `limit` and `page`.
- `GET /api/v2/destinations/{slug}` returns destination details and review summary.
- `GET /api/v2/destinations/{slug}/reviews` returns paginated approved reviews with the same pagination headers.
- `POST /api/v2/destinations/{slug}/reviews` creates a validated traveller review.
- `POST /api/v2/reviews/{id}/helpful` records an idempotent helpful vote per browser session.
- `POST /api/v2/reviews/{id}/report` records a validated moderation report.
- `GET /api/v2/destinations/{slug}/weather` returns a cached Open-Meteo forecast.
- `GET /api/v2/destinations/{slug}/attractions` returns optional nearby OpenTripMap places.
- `GET /api/v2/destinations/{slug}/news` returns recent headlines and a conservative safety signal (`clear`, `caution`, `restricted` or `unknown`).
- `GET /api/v2/news/search?q=Kashmir` checks recent headlines for an arbitrary place search.
- `GET /api/v2/destination-suggestions?q=valley` returns local fallback suggestions for the booking picker.
- `GET /api/v2/destination-search?q=valley` merges local catalogue matches with Google Places matches when a key is configured.
- `GET /api/v2/places/search?q=Shillong` searches Google Places from the backend when configured.
- `GET /api/v2/destinations/{slug}/insights` combines weather and nearby attractions for one UI request.
- `GET /api/v2/booking-rules` returns booking constraints.
- `GET /api/v2/booking-quote?destination_id=1&travelers=2` calculates a server-side starting estimate.
- `POST /api/v2/bookings` creates a validated booking request. Send an `Idempotency-Key` header to make retries safe.
- `GET /api/v2/availability?destination_id=1&departure_date=YYYY-MM-DD` reports configured capacity and remaining traveller slots; dates without an admin capacity row are unlimited.
- `PUT /api/v2/admin/availability` sets capacity for one destination/departure date and reserves slots for existing pending or confirmed bookings.
- `POST /api/v2/bookings/{id}/payment-order` creates or reuses a Razorpay order using the booking's current INR quote. Send the `payment_token` returned when the booking is created.
- `POST /api/v2/bookings/{id}/payment/verify` verifies Razorpay's checkout signature before recording a paid payment order.
- `POST /api/v2/bookings/{id}/payment/failure` records an incomplete or closed checkout so a later attempt can create a fresh order.
- `POST /api/v2/payments/razorpay/webhook` accepts a signed, idempotent Razorpay event and reconciles captured, failed, and refund states.
- `POST /api/v2/admin/payment-orders/{id}/refund` creates a full or partial Razorpay refund. The `amount` is supplied in rupees and converted to paise server-side.
- `GET /api/v2/admin/payments` lists payment orders and refunded amounts for reconciliation.
- `POST /api/v2/contact` validates and stores a contact message.
- `POST /api/v2/newsletter/subscribe` subscribes or reactivates an email address.
- `POST /api/v2/newsletter/unsubscribe` deactivates an email address.
- `POST /api/v2/bookings/{id}/cancellation` creates a cancellation request.
- `GET /api/v2/admin/bookings/{id}` uses the `X-Admin-Token` header.
- `PUT /api/v2/admin/destinations/{slug}` creates or updates a curated destination.
- `GET /api/v2/admin/destinations` lists managed destinations with optional `q` and `source` filters.
- `GET /api/v2/admin/provider-cache` reports cached provider response counts and timestamps.
- `POST /api/v2/admin/provider-cache/clear?provider=weather` invalidates all provider cache entries, or only one provider when supplied.
- `POST /api/v2/admin/destinations/bulk` creates or updates up to 100 managed destinations in one authenticated request.
- `GET /api/v2/admin/summary` returns dashboard metrics in one request.
- `GET /api/v2/admin/bookings` lists searchable, status-filtered booking requests.
- `POST /api/v2/admin/bookings/{id}/status` applies allowed booking state transitions and sends the traveller a status email when SMTP is enabled.
- `GET /api/v2/admin/contact-messages` lists searchable contact messages.
- `POST /api/v2/admin/contact-messages/{id}/read` marks a contact message as read.
- `GET /api/v2/admin/audit` lists filtered operational audit events.
- `GET /api/v2/admin/reviews` lists visible and hidden reviews for moderation.
- `GET /api/v2/admin/review-reports` lists searchable review reports.
- `POST /api/v2/admin/review-reports/{id}/status` resolves or dismisses a report.
- `GET /api/v2/admin/cancellations` lists cancellation requests.
- `POST /api/v2/admin/cancellations/{id}/status` updates cancellation status.
- `GET /api/v2/admin/newsletter-subscribers` lists active or inactive subscribers.
- `POST /api/v2/admin/provider-cache/prune?max_age_seconds=86400` removes stale provider responses by age.

All paginated v2 admin lists return `X-Total-Count`, `X-Page`, `X-Per-Page` and `X-Total-Pages` headers.

Provider responses are deliberately optional. Without external keys, destination suggestions and package data continue to come from SQLite; attractions report `configured: false`, weather returns a documented `503` response when disabled or unavailable, and news returns an `unknown` signal when the provider cannot respond.

News results use the public GDELT DOC article-list endpoint by default and are cached in SQLite. News keywords are only signals, not official travel advice; users should verify restrictions with local authorities before travelling.

All API responses include `X-Request-ID`, `X-Process-Time-Ms`, and rate-limit headers. Configure allowed browser origins with `ROAMLY_CORS_ORIGINS`, using comma-separated origins. The default API quota is 120 requests per minute per client/path and can be changed with `ROAMLY_RATE_LIMIT_PER_MINUTE`.

## Offline and installable UI

The frontend publishes `/static/manifest.webmanifest` and a versioned service worker. Static assets are cached for repeat visits, obsolete caches are removed during activation, and navigation falls back to the offline page when the network is unavailable. The service worker is enabled on HTTPS deployments and local development hosts.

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
- `GET /openapi.json`
- `GET /docs`
- `GET /health`
- `GET /health/live`
- `GET /health/ready`
- `GET /health/providers`
- `GET /robots.txt`
- `GET /sitemap.xml`
