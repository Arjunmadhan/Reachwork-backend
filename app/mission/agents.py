import json
from pathlib import Path
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.database import connect
from app.accounts.security import session_account

router=APIRouter(prefix="/agents")
SEEDS=json.loads(Path(__file__).with_name("agent-seeds.json").read_text(encoding="utf-8"))

def catalog(connection,workspace_id):
    rows=connection.execute("SELECT agent_id,system_prompt,knowledge,version FROM reachwork_auth.agent_settings WHERE workspace_id=%s",(workspace_id,)).fetchall()
    saved={row["agent_id"]:row for row in rows}
    return [{**seed,"version":0,**saved.get(seed["id"],{})} for seed in SEEDS]

class Settings(BaseModel):
    model_config=ConfigDict(extra="forbid")
    system_prompt:str=Field(min_length=1,max_length=6000)
    knowledge:str=Field(default="",max_length=6000)
    version:int=Field(ge=0)

@router.get("")
def list_agents(request:Request):
    with connect() as connection:
        account=session_account(connection,request)
        return catalog(connection,account["workspace_id"])

@router.put("/{agent_id}")
def save_agent(agent_id:str,data:Settings,request:Request):
    if not any(seed["id"]==agent_id for seed in SEEDS):
        raise HTTPException(404,"Seeded agent not found.")
    if not data.system_prompt.strip():
        raise HTTPException(422,"Enter an agent instruction.")
    with connect() as connection:
        account=session_account(connection,request)
        if account["role"]!="Admin" and "manage_agents" not in account["permissions"]:
            raise HTTPException(403,"Your Admin can grant permission to teach agents.")
        connection.execute("SELECT id FROM reachwork_auth.workspaces WHERE id=%s FOR UPDATE",(account["workspace_id"],))
        current=next(item for item in catalog(connection,account["workspace_id"]) if item["id"]==agent_id)
        if current["version"]!=data.version:
            raise HTTPException(409,"Agent instructions changed elsewhere. Reload before saving.")
        connection.execute("""INSERT INTO reachwork_auth.agent_settings(workspace_id,agent_id,system_prompt,knowledge) VALUES (%s,%s,%s,%s)
            ON CONFLICT(workspace_id,agent_id) DO UPDATE SET system_prompt=EXCLUDED.system_prompt,knowledge=EXCLUDED.knowledge,version=agent_settings.version+1,updated_at=now()""",
            (account["workspace_id"],agent_id,data.system_prompt.strip(),data.knowledge.strip()))
        return next(item for item in catalog(connection,account["workspace_id"]) if item["id"]==agent_id)
