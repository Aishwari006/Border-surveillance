# Operator login setup

The dashboard now requires one of the two backend-configured operator accounts. The browser receives a signed, HTTP-only session cookie; passwords and the signing secret are never sent to the frontend.

## 1. Configure the repository-root `.env`

Merge the variables from `.env.auth.example` into the existing `.env` at the repository root. Do not replace or remove your existing database settings or `API_INTERNAL_KEY`.

Generate a session signing secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set the two account pairs on the backend host:

```dotenv
AUTH_SESSION_SECRET=<generated-random-secret>
AUTH_USER_1=<first-private-username>
AUTH_PASSWORD_1=<first-strong-password>
AUTH_USER_2=<second-private-username>
AUTH_PASSWORD_2=<second-strong-password>
AUTH_SESSION_TTL_SECONDS=43200
AUTH_COOKIE_NAME=border_surveillance_session
AUTH_COOKIE_SECURE=true
```

Use different, long passwords. These values must be configured as backend environment variables in production (or in the backend's private `.env` for local development). Never use `VITE_` prefixes and never commit the real `.env`.

`AUTH_COOKIE_SECURE=true` is required when the site is served over HTTPS. For local plain-HTTP development only, use `false`.

## 2. Deploy both updated packages

Deploy the updated frontend build and updated FastAPI backend together. The frontend expects `/api/v1/...` requests to be reverse-proxied to the backend on the same site origin, as in the existing API client setup. Keep that same-origin proxy/rewrite in place so the browser session cookie is sent automatically.

Set `API_CORS_ORIGINS` to the exact frontend origin(s) if browser requests are cross-origin. The current frontend API client is designed for same-origin `/api` routing; do not expose the backend's internal API key in frontend code.

## 3. Keep the GPU worker working

Do not remove or rotate `API_INTERNAL_KEY` unless you also update the worker's environment. The existing `border-ai-engine/worker_client.py` continues to authenticate using `X-API-Key`. Backend dashboard endpoints accept either a valid operator session cookie or this trusted internal key, preserving the existing worker integration.

## 4. Access behaviour

- Visiting `/` or any dashboard route without a valid session redirects to `/login`.
- A successful login creates an HTTP-only, signed session cookie.
- The session lasts for `AUTH_SESSION_TTL_SECONDS` (12 hours by default).
- Signing out clears the cookie.
- Backend dashboard API routes reject unauthenticated requests independently of the frontend route guard.
- `/health` remains public for hosting health checks. `/health/db` requires authentication.
- There is no public registration, password reset, Google login, or other login method.

If `AUTH_SESSION_SECRET` or both operator accounts are not configured, login is unavailable by design. Configure these values before deploying the updated backend.
