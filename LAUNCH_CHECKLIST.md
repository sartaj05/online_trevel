# Roamly launch checklist

Run the automated verification before deploying a tagged commit:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
python scripts/smoke.py --base-url https://your-domain.example --expect-production
```

The smoke test is non-destructive. It checks the public pages, legal pages, health probes, v2 metadata and destination APIs, metrics, security headers, CSRF rejection on HTML forms, validation rejection on the contact API, and admin authentication. Add `--admin-token` only when you intentionally want to verify an authenticated admin page.

Before launch, confirm:

- [ ] Domain DNS points to the native service or reverse proxy.
- [ ] HTTPS redirects from HTTP and the certificate is trusted.
- [ ] `ROAMLY_ENV=production` and secure cookies are enabled.
- [ ] Real contact email, admin token, allowed hosts, and provider secrets are configured outside Git.
- [ ] SMTP booking/contact notifications have been manually received.
- [ ] Razorpay test payment, failure, webhook, refund, and reconciliation flows have been manually verified.
- [ ] Availability capacity and date-conflict rules have been tested for the launch destinations.
- [ ] SQLite backup/restore or PostgreSQL backup/restore has a recent successful test.
- [ ] Monitoring is running from outside the application host.
- [ ] Privacy, Terms, and Cancellation Policy text has been reviewed by the project owner.
- [ ] A real booking, cancellation request, contact message, and admin status change have been checked in staging.
