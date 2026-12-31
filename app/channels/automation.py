"""Server-enforced policy authority, approved content and durable inbox dispatch."""
import os,re,json,threading,logging
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from psycopg.types.json import Jsonb
from app.database import connect
from . import providers

CHANNELS={'gmail','whatsapp','telegram'}
SENSITIVE=re.compile(r'price|pricing|discount|refund|contract|guarantee|payment|invoice|quote|budget|meeting|appointment|reschedul|cancel|complaint|legal|விலை|பணம்|சந்திப்பு|தள்ளுபடி|कीमत|भुगतान|बैठक|قیمت|موعد|[₹$€£%]',re.I)
STOP=threading.Event();THREAD=None

def audit(c,workspace_id,actor_id,kind,detail):
 c.execute('INSERT INTO reachwork_auth.channel_audit(workspace_id,actor_id,kind,detail) VALUES(%s,%s,%s,%s)',(workspace_id,actor_id,kind,Jsonb(detail)))

def settings(c,workspace_id):
 from .service import policy
 return {**{'actor_id':None,'process_incoming':False,'process_after':None,'gmail_interval':120,'reply_delay':5,'thread_daily_limit':5,'ai_hourly_limit':30,'automatic_channels':[],'allowed_templates':[],'queue_name':'main'},**policy(c,workspace_id)}

def latest(c,workspace_id,thread_id):
 return c.execute("SELECT * FROM reachwork_auth.channel_messages WHERE workspace_id=%s AND thread_id=%s AND direction='inbound' ORDER BY created_at DESC,id DESC LIMIT 1",(workspace_id,thread_id)).fetchone()

def validate_task(c,account,task):
 from app.mission.tools import permitted
 thread=c.execute('SELECT t.*,r.consent FROM reachwork_auth.channel_threads t JOIN reachwork_auth.channel_recipients r ON r.id=t.recipient_id WHERE t.id=%s AND t.workspace_id=%s',(task['thread_id'],account['workspace_id'])).fetchone()
 if not thread or not permitted(account,'view_inbox') or not permitted(account,'draft_outreach'):raise providers.ChannelError('Conversation permission is no longer available.')
 if thread['control_version']!=task['control_version']:raise providers.ChannelError('Conversation control changed. This task was stopped.')
 current=latest(c,account['workspace_id'],thread['id'])
 if not current or str(current['id'])!=str(task['message_id']):raise providers.ChannelError('A newer message arrived; the earlier task was superseded.')
 if thread['consent']=='suppressed':raise providers.ChannelError('The recipient opted out.')
 p=settings(c,account['workspace_id'])
 if not task.get('draft_only'):
  if not p['process_incoming'] or p['version']!=task['policy_version'] or str(p['actor_id'])!=str(account['id']) or account['role']!='Admin' or thread['control']!='ai':raise providers.ChannelError('Automatic assistance is disabled or its authorization changed.')
 return thread,current,p

def render(body,recipient,profile):
 def name(value):return value.strip() if re.fullmatch(r"[\w .'-]{1,80}",value.strip(),re.UNICODE) else 'there'
 return body.replace('{{recipient_name}}',name(recipient['name'])).replace('{{business_name}}',name(profile.get('name','our business')))

def content(c,workspace_id,playbook_id,recipient):
 from app.business.routes import profile_result
 book=c.execute('SELECT * FROM reachwork_auth.channel_playbooks WHERE id=%s AND workspace_id=%s AND active',(playbook_id,workspace_id)).fetchone()
 if not book or recipient['channel'] not in book['channels']:raise providers.ChannelError('This approved answer is unavailable for the selected channel.')
 profile=profile_result(c,{'workspace_id':workspace_id})
 return book,render(book['body'],recipient,profile),render(book['subject'],recipient,profile)

def authorization(c,account,recipient,payload,proof=None,book=None,template=False):
 from .service import eligible
 p=settings(c,account['workspace_id'])
 if p['mode']=='manual' or recipient['channel'] not in p['automatic_channels'] or not p['actor_id']:return 'human',None
 owner=c.execute('SELECT * FROM reachwork_auth.users WHERE id=%s AND workspace_id=%s',(p['actor_id'],account['workspace_id'])).fetchone()
 if not owner or owner['role']!='Admin':return 'human',None
 if proof:
  thread,message,p=validate_task(c,account,proof)
  if proof.get('draft_only') or not p['auto_replies'] or not book or book['kind']!='reply' or not book['auto_allowed']:return 'human',None
  if thread.get('intent') not in ('interested','requires_information','follow_up') or message['metadata'].get('automated_sender') or SENSITIVE.search(message['body']) or SENSITIVE.search(payload['body']):return 'human',None
  count=c.execute("SELECT count(*) AS n FROM reachwork_auth.channel_outbox WHERE workspace_id=%s AND thread_id=%s AND authorization='policy' AND created_at>=date_trunc('day',now()) AND status NOT IN ('rejected','blocked','superseded','checking')",(account['workspace_id'],thread['id'])).fetchone()['n']
  if count>=p['thread_daily_limit']:return 'human',None
  if c.execute("SELECT id FROM reachwork_auth.channel_outbox WHERE workspace_id=%s AND thread_id=%s AND playbook_id=%s AND authorization='policy' AND created_at>now()-interval '1 hour' AND status IN ('approved','sending','sent','delivered','read','unknown')",(account['workspace_id'],thread['id'],book['id'])).fetchone():return 'human',None
  eligible(c,account['workspace_id'],recipient,payload,automatic=False)
  return 'policy',owner['id']
 if payload.get('thread_external_id'):return 'human',None
 if p['mode']!='autonomous' or account['role']!='Admin' or str(account['id'])!=str(p['actor_id']):return 'human',None
 if book:
  if book['kind']!='outreach' or not book['auto_allowed']:return 'human',None
 elif not template or payload.get('template_id') not in p['allowed_templates']:return 'human',None
 eligible(c,account['workspace_id'],recipient,payload,automatic=True)
 return 'policy',owner['id']

def on_message(c,workspace_id,thread_id,message_id,stamp,automated_sender=False):
 p=settings(c,workspace_id)
 current=latest(c,workspace_id,thread_id)
 if not current or str(current['id'])!=str(message_id):return
 # Cancel stale drafts even when automated handling is disabled.
 c.execute("UPDATE reachwork_auth.channel_outbox SET status='superseded',error='A newer customer message arrived',updated_at=now() WHERE workspace_id=%s AND thread_id=%s AND basis_message_id IS NOT NULL AND basis_message_id<>%s AND status IN ('pending','approved')",(workspace_id,thread_id,message_id))
 c.execute("UPDATE reachwork_auth.channel_incoming_jobs SET status='superseded',error='A newer message arrived' WHERE workspace_id=%s AND thread_id=%s AND message_id<>%s AND status='queued'",(workspace_id,thread_id,message_id))
 if not p['process_incoming'] or not p['actor_id'] or automated_sender or not p['process_after'] or stamp<p['process_after']:return
 thread=c.execute('SELECT t.*,r.consent FROM reachwork_auth.channel_threads t JOIN reachwork_auth.channel_recipients r ON r.id=t.recipient_id WHERE t.id=%s AND t.workspace_id=%s',(thread_id,workspace_id)).fetchone()
 if not thread or thread['control']!='ai' or thread['consent']=='suppressed':return
 c.execute('''INSERT INTO reachwork_auth.channel_incoming_jobs(id,workspace_id,thread_id,message_id,actor_id,policy_version,control_version,due_at,queue_name)
  VALUES(%s,%s,%s,%s,%s,%s,%s,now()+(%s * interval '1 second'),%s) ON CONFLICT DO NOTHING''',(uuid4(),workspace_id,thread_id,message_id,p['actor_id'],p['version'],thread['control_version'],p['reply_delay'],p['queue_name']))

def enqueue_one():
 from app.mission.tools import live_account
 with connect() as c:
  job=c.execute("SELECT * FROM reachwork_auth.channel_incoming_jobs WHERE queue_name=%s AND status='queued' AND due_at<=now() ORDER BY due_at FOR UPDATE SKIP LOCKED LIMIT 1",(os.getenv('REACHWORK_QUEUE_NAME','main'),)).fetchone()
  if not job:return
  try:
   actor=live_account(job['actor_id'],job['workspace_id'])
   proof={k:str(job[k]) if k in ('thread_id','message_id') else job[k] for k in ('thread_id','message_id','policy_version','control_version','draft_only')}
   thread,message,p=validate_task(c,actor,proof)
   count=c.execute("SELECT count(*) AS n FROM reachwork_auth.channel_incoming_jobs WHERE workspace_id=%s AND run_id IS NOT NULL AND created_at>now()-interval '1 hour'",(job['workspace_id'],)).fetchone()['n']
   if count>=p['ai_hourly_limit']:raise providers.ChannelError('Hourly AI assistance limit reached. Review this conversation manually.')
   chat_id=uuid4();run_id=uuid4()
   c.execute('INSERT INTO reachwork_auth.mission_chats(id,workspace_id,user_id,title) VALUES(%s,%s,%s,%s)',(chat_id,job['workspace_id'],actor['id'],'Customer conversation assistance'))
   instruction='Review the supplied customer conversation. First classify the latest actual inbound intent using Listen. Use approved business knowledge and answer playbooks. For a matching approved answer, submit it through prepare_approved_channel_reply. Otherwise prepare a helpful draft for owner review using prepare_channel_outreach. Escalate pricing negotiations, commitments, meeting requests, opt-outs and unclear facts. Never contact anyone except this conversation recipient. Summarize what was prepared and whether policy authorized sending; do not invent delivery.'
   c.execute('''INSERT INTO reachwork_auth.mission_runs(id,workspace_id,user_id,chat_id,request_id,chat_version,message,queue_name,task_context) VALUES(%s,%s,%s,%s,%s,1,%s,%s,%s)''',(run_id,job['workspace_id'],actor['id'],chat_id,job['id'],instruction,job['queue_name'],Jsonb({'channel_task':proof})))
   c.execute("UPDATE reachwork_auth.channel_incoming_jobs SET status='running',run_id=%s,updated_at=now() WHERE id=%s",(run_id,job['id']))
   audit(c,job['workspace_id'],actor['id'],'incoming_dispatched',{'thread_id':str(thread['id']),'job_id':str(job['id'])})
  except (providers.ChannelError,ValueError,__import__('app.mission.tools',fromlist=['ToolError']).ToolError) as error:c.execute("UPDATE reachwork_auth.channel_incoming_jobs SET status='cancelled',error=%s,updated_at=now() WHERE id=%s",(str(error),job['id']))

def reconcile():
 with connect() as c:
  c.execute("UPDATE reachwork_auth.channel_outbox o SET status='blocked',error='The originating AI task stopped before delivery' FROM reachwork_auth.mission_runs r WHERE o.source_run_id=r.id AND o.queue_name=%s AND o.status='approved' AND (r.cancel_requested OR r.status IN ('failed','cancelled','waiting_input'))",(os.getenv('REACHWORK_QUEUE_NAME','main'),))
  c.execute("""UPDATE reachwork_auth.channel_incoming_jobs j SET status=CASE WHEN r.status IN ('completed','waiting_input','waiting_approval') THEN 'completed' ELSE r.status END,error=r.error,updated_at=now()
  FROM reachwork_auth.mission_runs r WHERE j.run_id=r.id AND j.queue_name=%s AND j.status='running' AND r.status IN ('completed','waiting_input','waiting_approval','failed','cancelled')""",(os.getenv('REACHWORK_QUEUE_NAME','main'),))

def monitor_one():
 with connect() as c:
  p=c.execute('''SELECT p.* FROM reachwork_auth.channel_policies p LEFT JOIN reachwork_auth.channel_monitoring m ON m.workspace_id=p.workspace_id
   WHERE p.sync_gmail AND p.queue_name=%s AND (m.next_sync IS NULL OR m.next_sync<=now()) AND (m.lease_until IS NULL OR m.lease_until<now()) ORDER BY m.next_sync NULLS FIRST FOR UPDATE OF p SKIP LOCKED LIMIT 1''',(os.getenv('REACHWORK_QUEUE_NAME','main'),)).fetchone()
  if not p:return
  c.execute('''INSERT INTO reachwork_auth.channel_monitoring(workspace_id,next_sync,lease_until) VALUES(%s,now()+(%s*interval '1 second'),now()+interval '15 minutes')
    ON CONFLICT(workspace_id) DO UPDATE SET next_sync=EXCLUDED.next_sync,lease_until=EXCLUDED.lease_until''',(p['workspace_id'],p['gmail_interval']))
 try:
  from app.mission.tools import live_account
  actor=live_account(p['actor_id'],p['workspace_id'])
  if actor['role']!='Admin':raise providers.ChannelError('The authorizing Admin is unavailable.')
  from .gmail import sync
  sync(p['workspace_id'])
  with connect() as c:c.execute('UPDATE reachwork_auth.channel_monitoring SET last_success=now(),error=NULL,lease_until=NULL WHERE workspace_id=%s',(p['workspace_id'],))
 except Exception as error:
  # Never log upstream text, mailbox contents or credentials.
  message=str(error) if isinstance(error,providers.ChannelError) else 'Inbox monitoring could not sync. Check Gmail permissions and connection.'
  with connect() as c:c.execute('UPDATE reachwork_auth.channel_monitoring SET error=%s,lease_until=NULL WHERE workspace_id=%s',(message[:500],p['workspace_id']))

def start_worker():
 global THREAD
 STOP.clear()
 def loop():
  while not STOP.is_set():
   try:monitor_one();enqueue_one();reconcile()
   except Exception:logging.getLogger(__name__).exception('Channel automation iteration stopped')
   STOP.wait(2)
 THREAD=threading.Thread(target=loop,name='reachwork-channel-monitor',daemon=True);THREAD.start()
def stop_worker():
 STOP.set()
 if THREAD:THREAD.join(timeout=2)
