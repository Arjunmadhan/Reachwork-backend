"""Tenant-scoped messaging eligibility, immutable proposals and single-attempt execution."""
import hashlib,json,os,re
from datetime import datetime,timezone,timedelta
from uuid import UUID,uuid4
from pydantic import BaseModel,ConfigDict,Field,EmailStr
from psycopg.types.json import Jsonb
from app.database import connect
from app.mission import google
from . import providers

class Input(BaseModel):model_config=ConfigDict(extra='forbid')
class Proposal(Input):
 recipient_id:UUID
 thread_id:UUID|None=None
 subject:str=Field(default='',max_length=200,pattern=r'^[^\r\n]*$')
 body:str=Field(min_length=1,max_length=4000)
 template_id:str|None=Field(default=None,max_length=200)
 variables:list[str]=Field(default_factory=list,max_length=20)
 sensitive:bool=True

def policy(c,workspace_id):
 row=c.execute('SELECT * FROM reachwork_auth.channel_policies WHERE workspace_id=%s',(workspace_id,)).fetchone()
 return row or {'mode':'manual','daily_limit':25,'auto_replies':False,'sync_gmail':False,'version':0}

def connection(c,workspace_id,kind):
 row=c.execute('SELECT * FROM reachwork_auth.channel_connections WHERE workspace_id=%s AND kind=%s AND enabled',(workspace_id,kind)).fetchone()
 if not row or not row['verified'] or not row['webhook_ready']:raise providers.ChannelError('Finish connecting and verifying this channel first.')
 return row,providers.decrypt(row['credentials'])

def eligible(c,workspace_id,recipient,payload,automatic=False):
 if recipient['consent']=='suppressed':raise providers.ChannelError('This recipient opted out or is suppressed.')
 channel=recipient['channel']
 if channel=='telegram':
  if not recipient['started_chat']:raise providers.ChannelError('The recipient must first start a conversation with the Telegram bot.')
 elif channel=='whatsapp':
  if payload.get('template'):
   if recipient['consent']!='opted_in':raise providers.ChannelError('WhatsApp template outreach requires recorded opt-in.')
  elif not recipient['last_inbound'] or recipient['last_inbound']<datetime.now(timezone.utc)-timedelta(hours=24):raise providers.ChannelError('Use an approved template with opt-in outside the customer-service window.')
 elif channel=='gmail':
  if recipient['consent'] not in ('opted_in','existing_relationship','public_business'):raise providers.ChannelError('Record a valid contact basis before preparing email outreach.')
 if automatic and recipient['consent'] not in ('opted_in','existing_relationship'):raise providers.ChannelError('Automatic sending requires an opted-in or existing relationship.')

def build_payload(c,workspace_id,data,recipient):
 if recipient['channel']=='gmail' and not data.subject.strip():raise providers.ChannelError('Email requires a subject.')
 payload={'channel':recipient['channel'],'to':recipient['address'],'subject':data.subject,'body':data.body}
 if recipient['channel']=='gmail':
  sender=c.execute('SELECT email,updated_at FROM reachwork_auth.google_connections WHERE workspace_id=%s',(workspace_id,)).fetchone()
  if not sender:raise providers.ChannelError('Connect Gmail before preparing email delivery.')
  payload['sender']=sender['email'];payload['connection_version']=str(sender['updated_at'])
 else:
  sender,_=connection(c,workspace_id,recipient['channel'])
  payload['sender']=sender['identity'];payload['connection_version']=str(sender['updated_at'])
 if data.thread_id:
  thread=c.execute('SELECT * FROM reachwork_auth.channel_threads WHERE id=%s AND workspace_id=%s AND recipient_id=%s',(data.thread_id,workspace_id,data.recipient_id)).fetchone()
  if not thread:raise providers.ChannelError('The conversation does not match this recipient.')
  payload['thread_external_id']=thread['external_id']
 if data.template_id:
  template=c.execute("SELECT * FROM reachwork_auth.channel_templates WHERE workspace_id=%s AND template_id=%s AND status='APPROVED'",(workspace_id,data.template_id)).fetchone()
  if not template or recipient['channel']!='whatsapp':raise providers.ChannelError('Choose an approved WhatsApp template.')
  components=template['components'];body=next((x.get('text','') for x in components if x.get('type')=='BODY'),'')
  # Rich headers/buttons need dedicated reviewed parameters; never silently omit them.
  if any(x.get('type') not in ('BODY','FOOTER') for x in components):raise providers.ChannelError('This template needs rich components not supported by this composer. Choose a text-body template.')
  slots=sorted(set(int(n) for n in re.findall(r'\{\{(\d+)\}\}',body)))
  if slots!=list(range(1,len(data.variables)+1)) or any(not v.strip() or len(v)>1000 for v in data.variables):raise providers.ChannelError('Fill every template variable exactly once.')
  rendered=body
  for i,value in enumerate(data.variables,1):rendered=rendered.replace('{{'+str(i)+'}}',value)
  payload['body']=rendered
  payload['template']={'name':template['name'],'language':{'code':template['language']},'components':[{'type':'body','parameters':[{'type':'text','text':v} for v in data.variables]}] if data.variables else []}
  if '{{' in rendered:raise providers.ChannelError('This template requires unsupported named or unfilled variables.')
  payload['template_id']=data.template_id
  payload['template_snapshot']=hashlib.sha256(json.dumps(template['components'],sort_keys=True).encode()).hexdigest()
 return payload

def propose(data,account,automatic_candidate=False):
 from app.mission import tools
 if not tools.permitted(account,'draft_outreach'):raise providers.ChannelError('Outreach preparation permission is required.')
 with connect() as c:
  recipient=c.execute('SELECT * FROM reachwork_auth.channel_recipients WHERE id=%s AND workspace_id=%s',(data.recipient_id,account['workspace_id'])).fetchone()
  if not recipient:raise providers.ChannelError('Recipient not found.')
  payload=build_payload(c,account['workspace_id'],data,recipient);eligible(c,account['workspace_id'],recipient,payload)
  settings=policy(c,account['workspace_id'])
  fingerprint=hashlib.sha256(json.dumps({'recipient':str(data.recipient_id),'thread':str(data.thread_id),'payload':payload},sort_keys=True).encode()).hexdigest()
  # Policy alone never authorizes a technical model to mark an action routine.
  # Auto-eligible replies require a separate server-reviewed routine classification.
  status='pending'
  row=c.execute('''INSERT INTO reachwork_auth.channel_outbox(id,workspace_id,created_by,recipient_id,thread_id,payload,status,policy_version,fingerprint,queue_name)
   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(workspace_id,fingerprint) DO UPDATE SET fingerprint=EXCLUDED.fingerprint RETURNING id,status,payload''',
   (uuid4(),account['workspace_id'],account['id'],data.recipient_id,data.thread_id,Jsonb(payload),status,settings['version'],fingerprint,os.getenv('REACHWORK_QUEUE_NAME','main'))).fetchone()
  return row

def ingest(c,connection_id,channel,address,name,external_thread,external_id,body,started=False,workspace_id=None,subject="",timestamp=None):
 if not workspace_id:
  row=c.execute('SELECT workspace_id FROM reachwork_auth.channel_connections WHERE id=%s AND enabled',(connection_id,)).fetchone()
  if not row:return
  workspace_id=row['workspace_id']
 c.execute('SELECT pg_advisory_xact_lock(1980331006,hashtext(%s))',(str(workspace_id)+'|'+channel+'|'+external_id,))
 if c.execute('SELECT id FROM reachwork_auth.channel_messages WHERE workspace_id=%s AND channel=%s AND external_id=%s',(workspace_id,channel,external_id)).fetchone():return
 stamp=datetime.fromtimestamp(min(timestamp or datetime.now(timezone.utc).timestamp(),datetime.now(timezone.utc).timestamp()),timezone.utc)
 # Opt-out is deterministic and precedes any AI processing.
 first_line=next((line.strip().casefold() for line in body.splitlines() if line.strip() and not line.lstrip().startswith('>')),'')
 suppressed=bool(re.fullmatch(r'(?:please[ ,]+)?(?:unsubscribe(?: me)?|opt[ -]?out|remove me(?: from .*)?|stop(?: (?:messaging|contacting|sending).*)?|நிறுத்து)[.! ]*',first_line))
 subscribed=first_line in {'subscribe','resubscribe','opt in'}
 recipient=c.execute('''INSERT INTO reachwork_auth.channel_recipients(id,workspace_id,channel,address,name,consent,consent_note,started_chat,last_inbound)
  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(workspace_id,channel,address) DO UPDATE SET last_inbound=GREATEST(channel_recipients.last_inbound,EXCLUDED.last_inbound),started_chat=channel_recipients.started_chat OR EXCLUDED.started_chat,
  consent=CASE WHEN EXCLUDED.consent='suppressed' THEN 'suppressed' WHEN EXCLUDED.consent='opted_in' THEN 'opted_in' ELSE channel_recipients.consent END,consent_note=CASE WHEN EXCLUDED.consent IN ('suppressed','opted_in') THEN EXCLUDED.consent_note ELSE channel_recipients.consent_note END,updated_at=now() RETURNING id''',
  (uuid4(),workspace_id,channel,address,name[:200],'suppressed' if suppressed else 'opted_in' if subscribed else 'unknown','Inbound opt-out' if suppressed else 'Explicit inbound subscription command' if subscribed else 'Inbound conversation; no marketing consent inferred',started,stamp)).fetchone()
 thread=c.execute('''INSERT INTO reachwork_auth.channel_threads(id,workspace_id,channel,recipient_id,external_id) VALUES(%s,%s,%s,%s,%s)
  ON CONFLICT(workspace_id,channel,external_id) DO UPDATE SET updated_at=now() RETURNING id''',(uuid4(),workspace_id,channel,recipient['id'],external_thread)).fetchone()
 if subject:c.execute('UPDATE reachwork_auth.channel_threads SET subject=%s WHERE id=%s',(subject,thread['id']))
 c.execute('''INSERT INTO reachwork_auth.channel_messages(id,workspace_id,thread_id,channel,external_id,direction,body,status) VALUES(%s,%s,%s,%s,%s,'inbound',%s,'received') ON CONFLICT DO NOTHING''',(uuid4(),workspace_id,thread['id'],channel,external_id,body[:20000]))
 if suppressed:c.execute("UPDATE reachwork_auth.channel_outbox SET status='blocked',error='Recipient opted out' WHERE workspace_id=%s AND recipient_id=%s AND status IN ('pending','approved')",(workspace_id,recipient['id']))
 if suppressed and channel=='gmail':c.execute("UPDATE reachwork_auth.mission_actions SET status='rejected',error='Recipient opted out',updated_at=now() WHERE workspace_id=%s AND kind='email' AND lower(payload->>'to')=%s AND status IN ('pending','approved','draft')",(workspace_id,address.lower()))

def execute_one(row):
 from app.mission import tools
 try:
  creator=tools.live_account(row['created_by'],row['workspace_id']);reviewer=tools.live_account(row['reviewed_by'],row['workspace_id'])
  if not tools.permitted(creator,'draft_outreach') or not tools.permitted(reviewer,'approve_outreach'):raise providers.ChannelError('Required permission was revoked.')
  with connect() as c:
   c.execute('SELECT id FROM reachwork_auth.workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],))
   recipient=c.execute('SELECT * FROM reachwork_auth.channel_recipients WHERE id=%s AND workspace_id=%s',(row['recipient_id'],row['workspace_id'])).fetchone()
   eligible(c,row['workspace_id'],recipient,row['payload']);settings=policy(c,row['workspace_id'])
   if settings['version']!=row['policy_version']:raise providers.ChannelError('Channel policy changed. Prepare and review a new proposal.')
   count=c.execute("SELECT count(*) AS n FROM reachwork_auth.channel_outbox WHERE workspace_id=%s AND status IN ('sent','sending','unknown','delivered','read','failed') AND submitted_at>=date_trunc('day',now())",(row['workspace_id'],)).fetchone()['n']
   if count>settings['daily_limit']:raise providers.ChannelError('Daily channel limit reached.')
   if recipient['channel']=='gmail':
    credentials=None;sender=c.execute('SELECT email,updated_at FROM reachwork_auth.google_connections WHERE workspace_id=%s',(row['workspace_id'],)).fetchone()
    if not sender or sender['email']!=row['payload'].get('sender') or str(sender['updated_at'])!=row['payload'].get('connection_version'):raise providers.ChannelError('Sending account changed after review. Prepare a new proposal.')
   else:
    sender,credentials=connection(c,row['workspace_id'],recipient['channel'])
    if sender['identity']!=row['payload'].get('sender') or str(sender['updated_at'])!=row['payload'].get('connection_version'):raise providers.ChannelError('Channel connection changed after review. Prepare a new proposal.')
   if row['payload'].get('template_id') and not c.execute("SELECT template_id FROM reachwork_auth.channel_templates WHERE workspace_id=%s AND template_id=%s AND status='APPROVED'",(row['workspace_id'],row['payload']['template_id'])).fetchone():raise providers.ChannelError('Template is no longer approved.')
  if row['payload'].get('template_id'):
   current=providers.graph(row['payload']['template_id']+'?fields=status,components',credentials['access_token'])
   if current.get('status')!='APPROVED' or hashlib.sha256(json.dumps(current.get('components',[]),sort_keys=True).encode()).hexdigest()!=row['payload'].get('template_snapshot'):raise providers.ChannelError('Template changed after review. Prepare a new proposal.')
  if recipient['channel']=='gmail':
   from app.mission.leads import outreach_guard
   outreach_guard(recipient['address'],{'workspace_id':row['workspace_id']},creator)
   result=google.send_email(row['workspace_id'],row['payload']);external_id=result['id']
  else:external_id=providers.send(recipient['channel'],credentials,recipient['address'],row['payload'])
  with connect() as c:
   delivery=c.execute("SELECT status FROM reachwork_auth.channel_delivery_events WHERE workspace_id=%s AND external_id=%s ORDER BY CASE status WHEN 'read' THEN 3 WHEN 'delivered' THEN 2 ELSE 1 END DESC LIMIT 1",(row['workspace_id'],external_id)).fetchone()
   c.execute("UPDATE reachwork_auth.channel_outbox SET status=%s,external_id=%s,updated_at=now() WHERE id=%s",(delivery['status'] if delivery else 'sent',external_id,row['id']))
   if row['thread_id']:c.execute("INSERT INTO reachwork_auth.channel_messages(id,workspace_id,thread_id,channel,external_id,direction,body,status) VALUES(%s,%s,%s,%s,%s,'outbound',%s,'sent') ON CONFLICT DO NOTHING",(uuid4(),row['workspace_id'],row['thread_id'],recipient['channel'],external_id,row['payload']['body']))
 except providers.OutcomeUnknown:
  with connect() as c:c.execute("UPDATE reachwork_auth.channel_outbox SET status='unknown',error='Provider outcome uncertain. Verify externally; automatic retry disabled.',updated_at=now() WHERE id=%s",(row['id'],))
 except providers.ChannelError as error:
  with connect() as c:c.execute("UPDATE reachwork_auth.channel_outbox SET status='blocked',error=%s,updated_at=now() WHERE id=%s",(str(error),row['id']))
 except Exception:
  # Network failures after send can have succeeded: never retry automatically.
  with connect() as c:c.execute("UPDATE reachwork_auth.channel_outbox SET status='unknown',error='Delivery outcome is uncertain. Verify the provider before any further action.',updated_at=now() WHERE id=%s",(row['id'],))

def tick():
 with connect() as c:
  c.execute("UPDATE reachwork_auth.channel_outbox SET status='unknown',error='Sender stopped before confirmation. Verify externally; automatic retry disabled.' WHERE queue_name=%s AND status='sending' AND updated_at<now()-interval '3 minutes'",(os.getenv('REACHWORK_QUEUE_NAME','main'),))
  row=c.execute("SELECT * FROM reachwork_auth.channel_outbox WHERE queue_name=%s AND status='approved' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1",(os.getenv('REACHWORK_QUEUE_NAME','main'),)).fetchone()
  if row:
   c.execute('SELECT id FROM reachwork_auth.workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],))
   settings=policy(c,row['workspace_id'])
   count=c.execute("SELECT count(*) AS n FROM reachwork_auth.channel_outbox WHERE workspace_id=%s AND submitted_at>=date_trunc('day',now())",(row['workspace_id'],)).fetchone()['n']
   if count>=settings['daily_limit']:
    c.execute("UPDATE reachwork_auth.channel_outbox SET status='blocked',error='Daily channel limit reached' WHERE id=%s",(row['id'],));row=None
   else:c.execute("UPDATE reachwork_auth.channel_outbox SET status='sending',submitted_at=now(),updated_at=now() WHERE id=%s",(row['id'],))
 if row:execute_one(row)
