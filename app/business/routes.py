from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb

from app.accounts.security import admin_account, session_account
from app.database import connect
from .models import BusinessInput, RequirementInput

router = APIRouter()


def requirement_account(connection, request, write=False):
    account = session_account(connection, request)
    allowed = {"manage_requirements"} if write else {"view_requirements", "manage_requirements", "discover_leads"}
    if account["role"] != "Admin" and not allowed.intersection(account["permissions"]):
        raise HTTPException(403, "Your Admin can grant access to customer requirements.")
    return account


def profile_result(connection, account):
    row = connection.execute(
        """SELECT w.name, p.details, COALESCE(p.version, 0) AS version, p.updated_at
           FROM reachwork_auth.workspaces w
           LEFT JOIN reachwork_auth.business_profiles p ON p.workspace_id = w.id WHERE w.id = %s""",
        (account["workspace_id"],),
    ).fetchone()
    return {**(row["details"] or {}), "name": row["name"], "version": row["version"], "updated_at": row["updated_at"]}


def requirement_result(row):
    return {**row["details"], "id": str(row["id"]), "version": row["version"],
            "created_at": row["created_at"], "updated_at": row["updated_at"]}


@router.get("/business")
def business(request: Request):
    with connect() as connection:
        return profile_result(connection, session_account(connection, request))


@router.put("/business")
def save_business(data: BusinessInput, request: Request):
    with connect() as connection:
        account = admin_account(connection, request)
        connection.execute("SELECT id FROM reachwork_auth.workspaces WHERE id = %s FOR UPDATE", (account["workspace_id"],))
        previous = profile_result(connection, account)
        if previous["version"] != data.version:
            raise HTTPException(409, "Business details changed elsewhere. Reload the latest details before saving.")
        details = data.model_dump(mode="json", exclude={"version"})
        connection.execute(
            """INSERT INTO reachwork_auth.business_profiles (workspace_id, details) VALUES (%s, %s)
               ON CONFLICT (workspace_id) DO UPDATE SET details = EXCLUDED.details,
                   version = business_profiles.version + 1, updated_at = now()""",
            (account["workspace_id"], Jsonb(details)),
        )
        connection.execute("UPDATE reachwork_auth.workspaces SET name = %s WHERE id = %s", (data.name, account["workspace_id"]))
        return profile_result(connection, account)


@router.get("/requirements")
def requirements(request: Request):
    with connect() as connection:
        account = requirement_account(connection, request)
        rows = connection.execute(
            """SELECT id, details, version, created_at, updated_at FROM reachwork_auth.customer_requirements
               WHERE workspace_id = %s ORDER BY created_at DESC, id""", (account["workspace_id"],),
        ).fetchall()
        return [requirement_result(row) for row in rows]


@router.get("/requirements/{requirement_id}")
def get_requirement(requirement_id: UUID, request: Request):
    with connect() as connection:
        account = requirement_account(connection, request)
        row = connection.execute(
            """SELECT id, details, version, created_at, updated_at FROM reachwork_auth.customer_requirements
               WHERE workspace_id = %s AND id = %s""", (account["workspace_id"], requirement_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Requirement not found.")
        return requirement_result(row)


@router.post("/requirements", status_code=201)
def create_requirement(data: RequirementInput, request: Request):
    with connect() as connection:
        account = requirement_account(connection, request, write=True)
        if data.version != 0:
            raise HTTPException(409, "A new requirement must start at version zero.")
        row = connection.execute(
            """INSERT INTO reachwork_auth.customer_requirements (id, workspace_id, details)
               VALUES (%s, %s, %s) RETURNING id, details, version, created_at, updated_at""",
            (uuid4(), account["workspace_id"], Jsonb(data.model_dump(mode="json", exclude={"version"}))),
        ).fetchone()
        return requirement_result(row)


@router.put("/requirements/{requirement_id}")
def update_requirement(requirement_id: UUID, data: RequirementInput, request: Request):
    with connect() as connection:
        account = requirement_account(connection, request, write=True)
        previous = connection.execute(
            """SELECT version FROM reachwork_auth.customer_requirements
               WHERE workspace_id = %s AND id = %s FOR UPDATE""", (account["workspace_id"], requirement_id),
        ).fetchone()
        if not previous:
            raise HTTPException(404, "Requirement not found.")
        if previous["version"] != data.version:
            raise HTTPException(409, "This requirement changed elsewhere. Reload it before saving.")
        row = connection.execute(
            """UPDATE reachwork_auth.customer_requirements SET details = %s, version = version + 1, updated_at = now()
               WHERE workspace_id = %s AND id = %s RETURNING id, details, version, created_at, updated_at""",
            (Jsonb(data.model_dump(mode="json", exclude={"version"})), account["workspace_id"], requirement_id),
        ).fetchone()
        return requirement_result(row)
