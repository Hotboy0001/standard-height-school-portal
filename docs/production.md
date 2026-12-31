# Production deployment

Use fictional data until HTTPS, permissions, audit review and a restored off-instance backup have been verified. No infrastructure is created by this configuration.

Install requirements-production.txt in a virtual environment on Linux. Set DJANGO_SETTINGS_MODULE=school.settings_production, SHIS_SECRET_KEY to a new random secret of at least 50 characters, SHIS_PUBLIC_HOST to the exact DNS hostname, and SHIS_DATA_DIR to an existing absolute directory owned by the service account with mode 0700. Keep the secret in a restricted service environment file. The database and private uploads live under that directory. Set SHIS_HSTS_SECONDS to a small positive value after confirming HTTPS works. Increase it only after testing. The default is zero.

Run migrations after checking the data with python manage.py audit_portal_data. Back up before migration. Run python manage.py check --deploy and collectstatic. Serve with Gunicorn bound to 127.0.0.1, initially two workers. Monitor memory and SQLite locks. Do not expose Gunicorn directly. Nginx must overwrite X-Real-IP with the client address. Enable SHIS_TRUST_HTTPS_PROXY=1 only when the trusted Nginx gateway overwrites X-Forwarded-Proto and is the sole ingress.

Example Nginx location settings for the TLS server block

    client_max_body_size 6m;
    proxy_request_buffering on;
    location /static/ {
        alias /PRIVATE_DATA_DIR/staticfiles/;
    }
    location / {
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_pass http://127.0.0.1:8000;
    }

Replace the static path with the actual collected static directory. Never serve the database, private uploads or secrets from Nginx. Configure certificates and HTTP-to-HTTPS redirects before enabling real accounts. Route limits in Django supplement the gateway limit. Configure stricter Nginx limits per location if needed.

Use SQLite's online backup API for a consistent database copy, and back up private files and configuration securely to an authorized off-instance location. Encrypt backups, restrict access and test restoration into an isolated directory. Verify report snapshots and access controls on the restored copy. Confirm AWS compute, storage, IPv4, transfer and CPU credit charges before enabling resources.

## Existing data review

Run audit_portal_data before migration and review findings manually. Check historical enrollment edits and admission access-code resets against available audit logs. Existing published reports remain frozen. Review affected cohorts and use the authorized correction workflow if needed. No historical records are rewritten automatically.

## Dependency review

The Pillow advisory GHSA-rr9w-vmjp-9cg9 concerns ImageMath integer division and modulo. The portal uses PNG/JPEG decoding and re-encoding with size and pixel limits, and does not call ImageMath. Review pip-audit output regularly and update the pin when a compatible patched release is available. The CI advisory step is informational until the existing advisory is resolved.
