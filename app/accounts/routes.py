from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.errors import UniqueViolation

from app.database import connect
from .models import Access, Credentials, NewMember, PasswordReset, Signup
from .security import (
    admin_account, clear_session, create_session, dummy_hash, password_hasher,
    public_account, revoke_session, session_account, write_session, refresh_account, write_access,
)

router = APIRouter()
MEMBER_COLUMNS = "id, name, email, role, permissions, created_at"


@router.post("/auth/signup", status_code=201)
def signup(data: Signup, request: Request, response: Response):
    email = str(data.email).lower()
    user_id, workspace_id = uuid4(), uuid4()
    password_hash = password_hasher.hash(data.password)
    try:
        with connect() as connection:
            connection.execute(
                "INSERT INTO reachwork_auth.workspaces (id, name) VALUES (%s, %s)",
                (workspace_id, data.business),
            )
            connection.execute(
                """INSERT INTO reachwork_auth.users
                   (id, workspace_id, name, email, password_hash, role)
                   VALUES (%s, %s, %s, %s, %s, 'Admin')""",
                (user_id, workspace_id, data.name, email, password_hash),
            )
            token = create_session(connection, request, user_id)
    except UniqueViolation:
        raise HTTPException(409, "An account already uses this email. Sign in or contact your Admin.") from None
    write_session(response, token)
    return public_account(dict(id=user_id, workspace_id=workspace_id, name=data.name,
                               email=email, business=data.business, role="Admin"))


@router.post("/auth/sign-in")
def sign_in(data: Credentials, request: Request, response: Response):
    email = str(data.email).lower()
    with connect() as connection:
        connection.execute(
            """INSERT INTO reachwork_auth.login_attempts (email) VALUES (%s)
               ON CONFLICT (email) DO NOTHING""", (email,),
        )
        attempt = connection.execute(
            """SELECT failures, window_started > now() - interval '15 minutes' AS active
               FROM reachwork_auth.login_attempts WHERE email = %s FOR UPDATE""",
            (email,),
        ).fetchone()
        if attempt["active"] and attempt["failures"] >= 8:
            raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
        account = connection.execute(
            """SELECT u.id, u.workspace_id, u.name, u.email, u.role, u.permissions,
                      u.password_hash, w.name AS business
               FROM reachwork_auth.users u JOIN reachwork_auth.workspaces w ON w.id = u.workspace_id
               WHERE u.email = %s FOR UPDATE OF u""", (email,),
        ).fetchone()
        valid = password_hasher.verify(data.password, account["password_hash"] if account else dummy_hash)
        if valid and account:
            connection.execute("DELETE FROM reachwork_auth.login_attempts WHERE email = %s", (email,))
            token = create_session(connection, request, account["id"])
        else:
            connection.execute(
                """UPDATE reachwork_auth.login_attempts SET
                       failures = CASE WHEN %s THEN failures + 1 ELSE 1 END,
                       window_started = CASE WHEN %s THEN window_started ELSE now() END
                   WHERE email = %s""",
                (attempt["active"], attempt["active"], email),
            )
            token = None
    if token is None:
        raise HTTPException(401, "Email or password is incorrect.")
    write_session(response, token)
    return public_account(account)


@router.get("/auth/session")
def get_session(request: Request):
    with connect() as connection:
        return public_account(session_account(connection, request))


@router.post("/auth/refresh")
def refresh(request: Request, response: Response):
    with connect() as connection:
        account, sid = refresh_account(connection, request)
        write_access(response, account["id"], sid, account["expires_at"])
        return public_account(account)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    with connect() as connection:
        revoke_session(connection, request)
    response.status_code = 204
    clear_session(response)
    return response


@router.get("/team")
def get_team(request: Request):
    with connect() as connection:
        admin = admin_account(connection, request)
        return connection.execute(
            f"""SELECT {MEMBER_COLUMNS} FROM reachwork_auth.users WHERE workspace_id = %s
                ORDER BY CASE WHEN role = 'Admin' THEN 0 ELSE 1 END, created_at, id""",
            (admin["workspace_id"],),
        ).fetchall()


@router.post("/team", status_code=201)
def add_member(data: NewMember, request: Request):
    try:
        with connect() as connection:
            admin = admin_account(connection, request)
            return connection.execute(
                f"""INSERT INTO reachwork_auth.users
                    (id, workspace_id, name, email, password_hash, role, permissions)
                    VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {MEMBER_COLUMNS}""",
                (uuid4(), admin["workspace_id"], data.name, str(data.email).lower(),
                 password_hasher.hash(data.password), data.role, sorted(set(data.permissions))),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "An account already uses this email.") from None


@router.patch("/team/{member_id}/access")
def update_access(member_id: UUID, data: Access, request: Request):
    with connect() as connection:
        admin = admin_account(connection, request)
        member = connection.execute(
            f"""UPDATE reachwork_auth.users SET role = %s, permissions = %s
                WHERE id = %s AND workspace_id = %s AND role <> 'Admin'
                RETURNING {MEMBER_COLUMNS}""",
            (data.role, sorted(set(data.permissions)), member_id, admin["workspace_id"]),
        ).fetchone()
        if not member:
            raise HTTPException(404, "Team member not found.")
        return member


@router.post("/team/{member_id}/password", status_code=204)
def reset_password(member_id: UUID, data: PasswordReset, request: Request):
    with connect() as connection:
        admin = admin_account(connection, request)
        target = connection.execute(
            """SELECT email FROM reachwork_auth.users
               WHERE id = %s AND workspace_id = %s AND role <> 'Admin'""",
            (member_id, admin["workspace_id"]),
        ).fetchone()
        if not target:
            raise HTTPException(404, "Team member not found.")
        # Sign-in locks the email's attempt row before locking the user.
        connection.execute(
            """INSERT INTO reachwork_auth.login_attempts (email) VALUES (%s)
               ON CONFLICT (email) DO NOTHING""", (target["email"],),
        )
        connection.execute(
            "SELECT email FROM reachwork_auth.login_attempts WHERE email = %s FOR UPDATE",
            (target["email"],),
        )
        member = connection.execute(
            """UPDATE reachwork_auth.users SET password_hash = %s
               WHERE id = %s AND workspace_id = %s AND role <> 'Admin'
               RETURNING email""",
            (password_hasher.hash(data.password), member_id, admin["workspace_id"]),
        ).fetchone()
        if not member:
            raise HTTPException(404, "Team member not found.")
        connection.execute("DELETE FROM reachwork_auth.sessions WHERE user_id = %s", (member_id,))
        connection.execute("DELETE FROM reachwork_auth.login_attempts WHERE email = %s", (target["email"],))
    return Response(status_code=204)
