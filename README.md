# Reachwork accounts service

The service uses PostgreSQL for workspaces, accounts, team permissions, and sessions. On startup it applies the idempotent account schema in `db/001_accounts.sql`.

## Run locally

```powershell
cd C:\ReachWork\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Set `DATABASE_URL` in the ignored `.env` file or environment. Use `COOKIE_SECURE=true` when the frontend is served over HTTPS. The Next.js frontend proxies account requests to this loopback service.

Public signup creates the Admin of a new workspace. The Admin can add Managers and Staff, change their roles and access, and replace their passwords. Password replacement revokes existing sessions for that member.


## JWT sessions

Set `JWT_SECRET` to a randomly generated secret of at least 32 bytes in the ignored `.env` file. Keep the same value across backend restarts and instances.

Access JWTs expire after 15 minutes. The opaque refresh cookie remains valid for the eight-hour login session and issues new access JWTs through `POST /api/auth/refresh`. Both cookies are HttpOnly. The frontend retries authenticated requests once after a successful refresh.

Protected routes verify the JWT and check its session and current account in PostgreSQL. This makes logout, password reset and updated permissions effective immediately. Existing accounts can sign in with their current credentials. Sessions from the previous authentication format require a new sign-in.


Business details and customer requirements are shared per workspace and saved in PostgreSQL. Admins edit Business Details. Managers and Staff can read or edit requirements when granted the corresponding permissions in Team & Roles. Updates include a version to detect concurrent edits. Database schema files run under a transaction and advisory lock at startup.
