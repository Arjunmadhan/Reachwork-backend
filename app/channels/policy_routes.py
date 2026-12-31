"""Admin policy and approved content; tenant-bound conversation controls."""
import os,re
from uuid import UUID,uuid4
from fastapi import APIRouter,Request,HTTPException
from pydantic import Field,field_validator,model_validator
from psycopg.types.json import Jsonb
from app.database import connect
from app.accounts.security import admin_account
from app.mission import tools,google
from . import service,automation,providers
from .routes import account,fail

router=APIRouter(prefix='/channels')

class Policy(service.Input):
 version:int=Field(ge=0)
 mode:str=Field(pattern='^(manual|hybrid|autonomous)$')
 daily_limit:int=Field(ge=1,le=500)
 process_incoming:bool=False
 auto_replies:bool=False
 sync_gmail:bool=False
 gmail_interval:int=Field(default=120,ge=60,le=3600)
 reply_delay:int=Field(default=5,ge=0,le=300)
 thread_daily_limit:int=Field(default=5,ge=1,le=20)
 ai_hourly_limit:int=Field(default=30,ge=1,le=100)
 automatic_channels:list[str]=Field(default_factory=list,max_length=3)
 allowed_templates:list[str]=Field(default_factory=list,max_length=100)
 @field_validator('automatic_channels')
 @classmethod
 def valid_channels(cls,values):
  if not set(values)<=automation.CHANNELS:raise ValueError('Invalid channel')
  return sorted(set(values))
 @model_validator(mode='after')
 def valid_mode(self):
  if self.auto_replies and (self.mode=='manual' or not self.process_incoming):raise ValueError('Enable incoming assistance and Hybrid/Autonomous mode first.')
  return self

@router.get('/policy')
def get_policy(request:Request):
 with connect() as c:
  a=account(c,request);p=automation.settings(c,a['workspace_id'])
  return {'policy':p,'monitor':c.execute('SELECT next_sync,last_success,error FROM reachwork_auth.channel_monitoring WHERE workspace_id=%s',(a['workspace_id'],)).fetchone(),'jobs':c.execute('SELECT j.id,j.thread_id,j.status,j.error,j.updated_at,r.status AS run_status FROM reachwork_auth.channel_incoming_jobs j LEFT JOIN reachwork_auth.mission_runs r ON r.id=j.run_id WHERE j.workspace_id=%s ORDER BY j.created_at DESC LIMIT 30',(a['workspace_id'],)).fetchall()}

@router.put('/policy')
def save_policy(data:Policy,request:Request):
 with connect() as c:
  a=admin_account(c,request);w=a['workspace_id']
  c.execute('SELECT id FROM reachwork_auth.workspaces WHERE id=%s FOR UPDATE',(w,))
  old=automation.settings(c,w)
  if old['version']!=data.version:raise HTTPException(409,'Settings changed. Refresh before saving.')
  if data.sync_gmail:
   status=google.connection_status(w)
   if not status['connected'] or 'https://www.googleapis.com/auth/gmail.readonly' not in status.get('scopes',[]):raise HTTPException(409,'Reconnect Google with inbox read permission before enabling monitoring.')
  for kind in data.automatic_channels:
   try:
    if kind!='gmail':service.connection(c,w,kind)
    elif not google.connection_status(w)['connected']:raise providers.ChannelError('Connect Google first.')
   except providers.ChannelError as error:raise fail(error)
  c.execute('INSERT INTO reachwork_auth.channel_policies(workspace_id) VALUES(%s) ON CONFLICT DO NOTHING',(w,))
  values=data.model_dump(exclude={'version'});assignments=','.join(k+'=%s' for k in values)
  p=c.execute('UPDATE reachwork_auth.channel_policies SET '+assignments+",actor_id=%s,process_after=now(),queue_name=%s,version=version+1,updated_at=now() WHERE workspace_id=%s RETURNING *",(*values.values(),a['id'],os.getenv('REACHWORK_QUEUE_NAME','main'),w)).fetchone()
  c.execute("UPDATE reachwork_auth.channel_outbox SET status='blocked',error='Channel policy changed; prepare again',updated_at=now() WHERE workspace_id=%s AND status IN ('pending','approved')",(w,))
  c.execute("UPDATE reachwork_auth.channel_incoming_jobs SET status='cancelled',error='Channel policy changed' WHERE workspace_id=%s AND status='queued'",(w,))
  automation.audit(c,w,a['id'],'policy_updated',{'version':p['version'],'mode':p['mode']})
  return p

class Playbook(service.Input):
 kind:str=Field(pattern='^(reply|outreach)$')
 title:str=Field(min_length=3,max_length=160)
 question:str=Field(min_length=5,max_length=2000)
 subject:str=Field(default='',max_length=200,pattern=r'^[^\r\n]*$')
 body:str=Field(min_length=5,max_length=4000)
 channels:list[str]=Field(min_length=1,max_length=3)
 auto_allowed:bool=False
 active:bool=True
 version:int=Field(default=0,ge=0)
 @field_validator('channels')
 @classmethod
 def valid_channels(cls,values):return Policy.valid_channels(values)
 @model_validator(mode='after')
 def placeholders(self):
  for match in re.findall(r'\{\{.*?\}\}',self.body+self.subject):
   if match not in ('{{recipient_name}}','{{business_name}}'):raise ValueError('Use recipient_name or business_name placeholders only.')
  if self.auto_allowed and automation.SENSITIVE.search(self.body):raise ValueError('Pricing, financial commitments and meeting negotiations require review.')
  if 'gmail' in self.channels and not self.subject:raise ValueError('Email playbooks require a subject.')
  return self

@router.get('/playbooks')
def list_playbooks(request:Request):
 with connect() as c:
  a=account(c,request);return c.execute('SELECT * FROM reachwork_auth.channel_playbooks WHERE workspace_id=%s ORDER BY title',(a['workspace_id'],)).fetchall()

@router.post('/playbooks')
def create_playbook(data:Playbook,request:Request):return persist_book(data,request)

@router.put('/playbooks/{book_id}')
def update_playbook(book_id:UUID,data:Playbook,request:Request):return persist_book(data,request,book_id)

def persist_book(data,request,book_id=None):
 with connect() as c:
  a=admin_account(c,request);w=a['workspace_id']
  if book_id:
   current=c.execute('SELECT version FROM reachwork_auth.channel_playbooks WHERE id=%s AND workspace_id=%s FOR UPDATE',(book_id,w)).fetchone()
   if not current:raise HTTPException(404,'Approved content not found.')
   if current['version']!=data.version:raise HTTPException(409,'Content changed. Refresh before saving.')
   row=c.execute('UPDATE reachwork_auth.channel_playbooks SET kind=%s,title=%s,question=%s,subject=%s,body=%s,channels=%s,auto_allowed=%s,active=%s,version=version+1,updated_at=now() WHERE id=%s RETURNING *',(data.kind,data.title,data.question,data.subject,data.body,data.channels,data.auto_allowed,data.active,book_id)).fetchone()
   c.execute("UPDATE reachwork_auth.channel_outbox SET status='blocked',error='Approved content changed' WHERE playbook_id=%s AND status IN ('pending','approved')",(book_id,))
  else:
   row=c.execute('INSERT INTO reachwork_auth.channel_playbooks(id,workspace_id,kind,title,question,subject,body,channels,auto_allowed,active) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(uuid4(),w,data.kind,data.title,data.question,data.subject,data.body,data.channels,data.auto_allowed,data.active)).fetchone()
  automation.audit(c,w,a['id'],'playbook_saved',{'id':str(row['id']),'version':row['version'],'auto_allowed':row['auto_allowed']})
  return row

@router.post('/threads/{thread_id}/resume-ai')
def resume_ai(thread_id:UUID,request:Request):
 with connect() as c:
  a=account(c,request,'draft_outreach');p=automation.settings(c,a['workspace_id'])
  if not p['process_incoming']:raise HTTPException(409,'Your Admin must enable incoming assistance first.')
  row=c.execute("UPDATE reachwork_auth.channel_threads SET control='ai',control_version=control_version+1,updated_at=now() WHERE id=%s AND workspace_id=%s RETURNING *",(thread_id,a['workspace_id'])).fetchone()
  if not row:raise HTTPException(404,'Conversation not found.')
  automation.audit(c,a['workspace_id'],a['id'],'ai_resumed',{'thread_id':str(thread_id)})
  return {'control':'ai','notice':'AI will handle new incoming messages. Use Ask my AI team to draft a reply to the current message.'}

@router.post('/threads/{thread_id}/assist')
def assist(thread_id:UUID,request:Request):
 with connect() as c:
  a=account(c,request,'draft_outreach')
  if not tools.permitted(a,'view_inbox'):raise HTTPException(403,'Inbox permission is required.')
  thread=c.execute('SELECT * FROM reachwork_auth.channel_threads WHERE id=%s AND workspace_id=%s',(thread_id,a['workspace_id'])).fetchone()
  if not thread:raise HTTPException(404,'Conversation not found.')
  message=automation.latest(c,a['workspace_id'],thread_id)
  if not message:raise HTTPException(409,'No incoming message is available.')
  p=automation.settings(c,a['workspace_id'])
  row=c.execute("""INSERT INTO reachwork_auth.channel_incoming_jobs(id,workspace_id,thread_id,message_id,actor_id,policy_version,control_version,draft_only,queue_name)
   VALUES(%s,%s,%s,%s,%s,%s,%s,true,%s) ON CONFLICT(thread_id,message_id,draft_only) DO UPDATE SET due_at=now(),status=CASE WHEN channel_incoming_jobs.status IN ('failed','cancelled','superseded') THEN 'queued' ELSE channel_incoming_jobs.status END,actor_id=EXCLUDED.actor_id,control_version=EXCLUDED.control_version RETURNING id,status""",(uuid4(),a['workspace_id'],thread_id,message['id'],a['id'],p['version'],thread['control_version'],os.getenv('REACHWORK_QUEUE_NAME','main'))).fetchone()
  return row

@router.post('/outbox/{proposal_id}/reprepare')
def reprepare(proposal_id:UUID,request:Request):
 with connect() as c:
  a=account(c,request,'draft_outreach');old=c.execute('SELECT * FROM reachwork_auth.channel_outbox WHERE id=%s AND workspace_id=%s',(proposal_id,a['workspace_id'])).fetchone()
  if not old:raise HTTPException(404,'Proposal not found.')
  if old['status'] not in ('blocked','rejected','superseded'):raise HTTPException(409,'Only definitively unsent proposals can be prepared again. Uncertain sends must be checked externally.')
  p=old['payload']
  variables=[x['text'] for part in p.get('template',{}).get('components',[]) if part['type']=='body' for x in part.get('parameters',[])]
  data=service.Proposal(recipient_id=old['recipient_id'],thread_id=old['thread_id'],subject=p.get('subject',''),body=p['body'],template_id=p.get('template_id'),variables=variables)
 try:return service.propose(data,a,reprepare_nonce=str(uuid4()))
 except providers.ChannelError as error:raise fail(error)

@router.get('/audit')
def get_audit(request:Request):
 with connect() as c:
  a=admin_account(c,request);return c.execute('SELECT kind,detail,created_at FROM reachwork_auth.channel_audit WHERE workspace_id=%s ORDER BY id DESC LIMIT 100',(a['workspace_id'],)).fetchall()
