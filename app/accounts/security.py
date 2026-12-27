import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from fastapi import HTTPException, Request, Response
from pwdlib import PasswordHash

from .models import PERMISSIONS

ACCESS_COOKIE = "reachwork_access"
REFRESH_COOKIE = "reachwork_refresh"
LEGACY_COOKIE = "reachwork_session"
ACCESS_MINUTES = 15
SESSION_HOURS = 8
ISSUER = "reachwork-accounts"
AUDIENCE = "reachwork-web"
password_hasher = PasswordHash.recommended()
dummy_hash = password_hasher.hash(secrets.token_urlsafe(32))


def signing_key():
    key = os.getenv("JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes.")
    return key


def secure_cookie():
    return os.getenv("COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def access_claims(request, allow_expired=False):
    token = request.cookies.get(ACCESS_COOKIE, "")
    if not token or len(token) > 4096:
        return None
    try:
        claims = jwt.decode(
            token, signing_key(), algorithms=["HS256"],
            audience=AUDIENCE, issuer=ISSUER,
            options={
                "require": ["sub", "sid", "iat", "exp", "iss", "aud", "token_type"],
                "verify_exp": not allow_expired,
            },
        )
        UUID(claims["sub"])
        sid = claims["sid"]
        if claims["token_type"] != "access" or not isinstance(sid, str) or len(sid) != 64:
            return None
        int(sid, 16)
        return claims
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def account_for_session(connection, sid, user_id=None):
    return connection.execute(
        """SELECT u.id, u.workspace_id, u.name, u.email, u.role, u.permissions,
                  w.name AS business, s.expires_at
           FROM reachwork_auth.sessions s
           JOIN reachwork_auth.users u ON u.id = s.user_id
           JOIN reachwork_auth.workspaces w ON w.id = u.workspace_id
           WHERE s.token_hash = %s AND s.expires_at > now()
             AND (%s::uuid IS NULL OR u.id = %s::uuid)""",
        (sid, user_id, user_id),
    ).fetchone()


def session_account(connection, request):
    claims = access_claims(request)
    account = account_for_session(connection, claims["sid"], claims["sub"]) if claims else None
    if not account:
        raise HTTPException(401, "Sign in to continue.")
    return account


def admin_account(connection, request):
    account = session_account(connection, request)
    if account["role"] != "Admin":
        raise HTTPException(403, "Only the workspace Admin can manage team accounts.")
    return account


def public_account(row):
    return {
        "id": str(row["id"]),
        "workspaceId": str(row["workspace_id"]),
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "business": row["business"],
        "permissions": PERMISSIONS if row["role"] == "Admin" else row["permissions"],
    }


def refresh_account(connection, request):
    refresh = request.cookies.get(REFRESH_COOKIE, "")
    account = account_for_session(connection, token_hash(refresh)) if 32 <= len(refresh) <= 80 else None
    if not account:
        raise HTTPException(401, "Sign in to continue.")
    return account, token_hash(refresh)


def revoke_session(connection, request: Request):
    session_ids = set()
    for name in (REFRESH_COOKIE, LEGACY_COOKIE):
        value = request.cookies.get(name, "")
        if 32 <= len(value) <= 80:
            session_ids.add(token_hash(value))
    claims = access_claims(request, allow_expired=True)
    if claims:
        session_ids.add(claims["sid"])
    for sid in session_ids:
        connection.execute("DELETE FROM reachwork_auth.sessions WHERE token_hash = %s", (sid,))


def create_session(connection, request: Request, user_id):
    revoke_session(connection, request)
    connection.execute("DELETE FROM reachwork_auth.sessions WHERE user_id = %s AND expires_at <= now()", (user_id,))
    refresh = secrets.token_urlsafe(32)
    expiry = connection.execute(
        """INSERT INTO reachwork_auth.sessions (token_hash, user_id, expires_at)
           VALUES (%s, %s, now() + (%s * interval '1 hour')) RETURNING expires_at""",
        (token_hash(refresh), user_id, SESSION_HOURS),
    ).fetchone()["expires_at"]
    return refresh, user_id, expiry


def write_access(response: Response, user_id, sid, session_expiry):
    now = datetime.now(timezone.utc)
    expiry = min(now + timedelta(minutes=ACCESS_MINUTES), session_expiry)
    token = jwt.encode(
        {
            "sub": str(user_id), "sid": sid, "iat": now, "exp": expiry,
            "iss": ISSUER, "aud": AUDIENCE, "token_type": "access",
        },
        signing_key(), algorithm="HS256",
    )
    response.set_cookie(
        ACCESS_COOKIE, token, max_age=max(0, int((expiry - now).total_seconds())),
        httponly=True, secure=secure_cookie(), samesite="lax", path="/",
    )


def write_session(response: Response, session):
    refresh, user_id, expiry = session
    write_access(response, user_id, token_hash(refresh), expiry)
    response.set_cookie(
        REFRESH_COOKIE, refresh, max_age=SESSION_HOURS * 3600,
        httponly=True, secure=secure_cookie(), samesite="lax", path="/",
    )
    response.delete_cookie(LEGACY_COOKIE, path="/")


def clear_session(response: Response):
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, LEGACY_COOKIE):
        response.delete_cookie(name, httponly=True, secure=secure_cookie(), samesite="lax", path="/")
