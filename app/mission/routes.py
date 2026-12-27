from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb

from app.accounts.security import session_account
from app.business.models import RequirementInput
from app.business.routes import profile_result, requirement_result
from app.database import connect
from .agents import catalog
from .orchestration import orchestrate
from .models import ApplyPlan, CreateChat, MessageInput
from .providers import ModelRefusal, ModelUnavailable, answer, status

router = APIRouter(prefix="/mission")


def mission_account(connection, request):
    account = session_account(connection, request)
    if account["role"] != "Admin" and "discover_leads" not in account["permissions"]:
        raise HTTPException(403, "Your Admin can grant access to Mission Studio.")
    return account


def chat_result(row):
    return {key: row[key] for key in ("id", "title", "requirement_id", "messages", "plan", "provider", "model", "version", "plan_basis_version", "saved_version", "saved_requirement_id", "saved_mode", "updated_at")}


def own_chat(connection, account, chat_id):
    row = connection.execute(
        "SELECT * FROM reachwork_auth.mission_chats WHERE id = %s AND workspace_id = %s AND user_id = %s",
        (chat_id, account["workspace_id"], account["id"]),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")
    return row


def selected_requirement(connection, account, requirement_id):
    if not requirement_id:
        return None
    row = connection.execute("SELECT * FROM reachwork_auth.customer_requirements WHERE id = %s AND workspace_id = %s",
                             (requirement_id, account["workspace_id"])).fetchone()
    if not row or row["details"]["status"] == "Archived":
        raise HTTPException(409, "The linked requirement is unavailable or archived. Start a new conversation.")
    return requirement_result(row)


def lock_chat(connection, chat_id):
    locked = connection.execute("SELECT pg_try_advisory_xact_lock(1980331002, hashtext(%s)) AS locked", (str(chat_id),)).fetchone()["locked"]
    if not locked:
        raise HTTPException(409, "A reply or save is already in progress. Reload this conversation shortly.")


def charge_request(account):
    # Committed separately: failed upstream calls still count towards the limit.
    with connect() as connection:
        row = connection.execute("""INSERT INTO reachwork_auth.mission_ai_usage(user_id, requests) VALUES (%s, 1)
            ON CONFLICT(user_id) DO UPDATE SET
              requests = CASE WHEN mission_ai_usage.window_started < now() - interval '15 minutes' THEN 1 ELSE mission_ai_usage.requests + 1 END,
              window_started = CASE WHEN mission_ai_usage.window_started < now() - interval '15 minutes' THEN now() ELSE mission_ai_usage.window_started END
            RETURNING requests""", (account["id"],)).fetchone()
    if row["requests"] > 30:
        raise HTTPException(429, "You have reached 30 AI requests in 15 minutes. Please try again later.")


@router.get("/status")
def readiness(request: Request):
    with connect() as connection:
        account = session_account(connection, request)
        if account["role"] != "Admin" and not {"discover_leads", "view_tools"}.intersection(account["permissions"]):
            raise HTTPException(403, "Your Admin can grant access to AI setup status.")
    return {**status(), "execution_ready": True,
            "execution_note": "Specialists can use permitted internal tools. Live research and Google actions require configured connections; outbound actions require review."}


@router.get("/chats")
def chats(request: Request):
    with connect() as connection:
        account = mission_account(connection, request)
        return connection.execute("""SELECT id, title, requirement_id, updated_at FROM reachwork_auth.mission_chats
            WHERE workspace_id = %s AND user_id = %s ORDER BY updated_at DESC LIMIT 40""",
            (account["workspace_id"], account["id"])).fetchall()


@router.post("/chats", status_code=201)
def create_chat(data: CreateChat, request: Request):
    with connect() as connection:
        account = mission_account(connection, request)
        requirement = selected_requirement(connection, account, data.requirement_id)
        row = connection.execute("""INSERT INTO reachwork_auth.mission_chats(id,workspace_id,user_id,requirement_id,title)
            VALUES (%s,%s,%s,%s,%s) RETURNING *""",
            (uuid4(), account["workspace_id"], account["id"], data.requirement_id, requirement["name"] if requirement else "New mission")).fetchone()
        return chat_result(row)


@router.get("/chats/{chat_id}")
def get_chat(chat_id: UUID, request: Request):
    with connect() as connection:
        return chat_result(own_chat(connection, mission_account(connection, request), chat_id))


@router.post("/chats/{chat_id}/messages")
def message(chat_id: UUID, data: MessageInput, request: Request):
    with connect() as connection:
        account = mission_account(connection, request)
        row = own_chat(connection, account, chat_id)
        lock_chat(connection, chat_id)
        row = own_chat(connection, account, chat_id)
        if row["version"] != data.version:
            raise HTTPException(409, "Conversation changed in another tab. Reload it before continuing.")
        if connection.execute("SELECT id FROM reachwork_auth.mission_runs WHERE chat_id=%s AND status IN ('queued','running','waiting_approval')", (chat_id,)).fetchone():
            raise HTTPException(409, "A background mission is active in this chat. Review or cancel it first.")
        if len(row["messages"]) >= 100:
            raise HTTPException(422, "This conversation has reached 50 replies. Start a new mission.")
        if not status()["ready"]:
            raise HTTPException(503, "AI is not configured. Your Admin can add a Gemini API key and model to the backend .env. Your message has not been sent.")
        requirement = selected_requirement(connection, account, row["requirement_id"])
        profile = profile_result(connection, account)
        # Only business context needed for planning, not business contact details.
        business = {key: profile.get(key) for key in ("name", "industry", "offer", "region", "service_areas", "pricing_notes", "capacity_notes", "instructions")}
        history = [{"role": item["role"], "content": item["content"]} for item in row["messages"][-16:]]
        history.append({"role": "user", "content": data.message})
        charge_request(account)
        try:
            plan, provider, model, trace = orchestrate(history, {"business": business, "requirement": requirement, "previous_proposal": row["plan"], "tools_connected": False, "specialist_instructions": catalog(connection, account["workspace_id"])})
        except ModelRefusal:
            raise HTTPException(422, "The AI could not help with that request. Rephrase your business goal. This message was not saved.")
        except ModelUnavailable as error:
            raise HTTPException(503, str(error))
        messages = [*row["messages"], {"role": "user", "content": data.message},
                    {"role": "assistant", "content": plan.reply, "provider": provider, "model": model, "agents": trace}]
        updated = connection.execute("""UPDATE reachwork_auth.mission_chats SET messages=%s,plan=%s,provider=%s,model=%s,
            plan_basis_version=%s,title=%s,version=version+1,updated_at=now() WHERE id=%s RETURNING *""",
            (Jsonb(messages), Jsonb(plan.model_dump(mode="json")), provider, model, requirement["version"] if requirement else None,
             plan.draft.name if plan.draft else row["title"], chat_id)).fetchone()
        return chat_result(updated)


@router.post("/chats/{chat_id}/apply")
def apply(chat_id: UUID, data: ApplyPlan, request: Request):
    with connect() as connection:
        account = mission_account(connection, request)
        if account["role"] != "Admin" and "manage_requirements" not in account["permissions"]:
            raise HTTPException(403, "Your Admin can grant permission to save customer requirements.")
        own_chat(connection, account, chat_id)
        lock_chat(connection, chat_id)
        row = own_chat(connection, account, chat_id)
        if row["version"] != data.version:
            raise HTTPException(409, "Conversation changed. Reload before saving the proposal.")
        if row["saved_version"] == row["version"] and row["saved_mode"] == data.mode:
            saved = connection.execute("SELECT * FROM reachwork_auth.customer_requirements WHERE id=%s AND workspace_id=%s",
                                        (row["saved_requirement_id"], account["workspace_id"])).fetchone()
            if saved:
                return requirement_result(saved)
        if not row["plan"] or not row["plan"].get("draft"):
            raise HTTPException(422, "Describe your goal and target customers before saving a requirement.")
        base = None
        if data.mode == "update":
            # Lock the requirement while checking its version and replacing it.
            connection.execute("SELECT id FROM reachwork_auth.customer_requirements WHERE id=%s AND workspace_id=%s FOR UPDATE",
                               (row["requirement_id"], account["workspace_id"]))
            base = selected_requirement(connection, account, row["requirement_id"])
            if not base or base["version"] != data.requirement_version or base["version"] != row["plan_basis_version"]:
                raise HTTPException(409, "The requirement changed since this proposal. Send a new chat message to refresh it before updating.")
        proposal = {**row["plan"]["draft"], "version": base["version"] if base else 0,
                    "channel": base["channel"] if base else "Email", "approval": base["approval"] if base else "Review before sending",
                    "send_limit": base["send_limit"] if base else 25, "status": base["status"] if base else "Draft"}
        details = RequirementInput.model_validate(proposal).model_dump(mode="json", exclude={"version"})
        if base:
            saved = connection.execute("""UPDATE reachwork_auth.customer_requirements SET details=%s,version=version+1,updated_at=now()
                WHERE id=%s AND workspace_id=%s RETURNING *""", (Jsonb(details), row["requirement_id"], account["workspace_id"])).fetchone()
        else:
            saved = connection.execute("""INSERT INTO reachwork_auth.customer_requirements(id,workspace_id,details)
                VALUES (%s,%s,%s) RETURNING *""", (uuid4(), account["workspace_id"], Jsonb(details))).fetchone()
        connection.execute("""UPDATE reachwork_auth.mission_chats SET saved_version=version,saved_requirement_id=%s,saved_mode=%s
            WHERE id=%s""", (saved["id"], data.mode, chat_id))
        return requirement_result(saved)
