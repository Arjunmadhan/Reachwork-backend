import hashlib,hmac,json,os,re,secrets
from uuid import UUID,uuid4
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import Field,EmailStr
from psycopg.types.json import Jsonb
from app.database import connect
from app.accounts.security import admin_account,session_account
from app.mission import google,tools
from . import providers,service

router=APIRouter(prefix='/channels')
def account(c,request,permission='view_tools'):
 a=session_account(c,request)
 if not tools.permitted(a,permission) and not (permission=='view_tools' and any(tools.permitted(a,p) for p in ('draft_outreach','view_inbox','approve_outreach'))):raise HTTPException(403,'Your Admin can grant access to this channel feature.')
 return a
def fail(error):return HTTPException(409,str(error))
def callback_url(connection_id,kind):
 origin=os.getenv('PUBLIC_BACKEND_URL','').rstrip('/')
 if not origin.startswith('https://'):return None
 return origin+'/api/channels/hooks/'+kind+'/'+str(connection_id)

@router.get('')
def status(request:Request):
 with connect() as c:
  a=account(c,request);rows=c.execute('SELECT id,kind,identity,verified,webhook_ready,enabled,updated_at FROM reachwork_auth.channel_connections WHERE workspace_id=%s',(a['workspace_id'],)).fetchall()
  return {'connections':rows,'google':google.connection_status(a['workspace_id']),'policy':service.policy(c,a['workspace_id'])}

class Connect(service.Input):
 kind:str=Field(pattern='^(whatsapp|telegram)$')
 phone_number_id:str=Field(default='',max_length=40,pattern=r'^\d*$')
 business_account_id:str=Field(default='',max_length=40,pattern=r'^\d*$')
 access_token:str=Field(default='',max_length=4000)
 app_secret:str=Field(default='',max_length=200)
 bot_token:str=Field(default='',max_length=300)

@router.post('/connect')
def connect_channel(data:Connect,request:Request):
 with connect() as c:a=admin_account(c,request)
 values=data.model_dump();identity=''
 try:
  providers.cipher()
  if data.kind=='whatsapp':
   if not all([data.phone_number_id,data.business_account_id,data.access_token,data.app_secret]):raise providers.ChannelError('Complete the WhatsApp account credentials.')
   identity=providers.verify_whatsapp(values)
  else:
   if not re.fullmatch(r'\d{5,20}:[A-Za-z0-9_-]{20,200}',data.bot_token):raise providers.ChannelError('Enter a valid BotFather token.')
   bot=providers.telegram(data.bot_token,'getMe')['result']
   if not bot.get('is_bot'):raise providers.ChannelError('This token does not belong to a Telegram bot.')
   identity='@'+bot.get('username',str(bot['id']));values['bot_id']=str(bot['id'])
  with connect() as c:
   old=c.execute('SELECT id,credentials FROM reachwork_auth.channel_connections WHERE workspace_id=%s AND kind=%s',(a['workspace_id'],data.kind)).fetchone()
   cid=old['id'] if old else uuid4()
   if old:
    try:previous=providers.decrypt(old['credentials'])
    except providers.ChannelError:previous={}
    if data.kind=='telegram' and previous.get('bot_id')!=values.get('bot_id'):c.execute("UPDATE reachwork_auth.channel_recipients SET started_chat=false,last_inbound=NULL WHERE workspace_id=%s AND channel='telegram'",(a['workspace_id'],))
    if data.kind=='whatsapp' and previous.get('phone_number_id')!=values.get('phone_number_id'):c.execute("UPDATE reachwork_auth.channel_recipients SET consent=CASE WHEN consent='suppressed' THEN consent ELSE 'unknown' END,last_inbound=NULL WHERE workspace_id=%s AND channel='whatsapp'",(a['workspace_id'],))
   values['webhook_secret']=secrets.token_urlsafe(32);values['verify_token']=secrets.token_urlsafe(24)
   url=callback_url(cid,data.kind);ready=False
   if data.kind=='telegram' and url:
    providers.telegram(data.bot_token,'setWebhook',{'url':url,'secret_token':values['webhook_secret'],'allowed_updates':['message']});ready=True
   c.execute('''INSERT INTO reachwork_auth.channel_connections(id,workspace_id,kind,identity,credentials,verified,webhook_ready,created_by) VALUES(%s,%s,%s,%s,%s,true,%s,%s)
    ON CONFLICT(workspace_id,kind) DO UPDATE SET identity=EXCLUDED.identity,credentials=EXCLUDED.credentials,verified=true,webhook_ready=EXCLUDED.webhook_ready,enabled=true,updated_at=now()''',(cid,a['workspace_id'],data.kind,identity,providers.encrypt(values),ready,a['id']))
   return {'id':cid,'identity':identity,'verified':True,'webhook_ready':ready,'callback_url':url,'verify_token':values['verify_token'] if data.kind=='whatsapp' else None}
 except providers.ChannelError as e:raise fail(e)

@router.get('/{kind}/setup')
def setup(kind:str,request:Request):
 with connect() as c:
  a=admin_account(c,request);row=c.execute('SELECT id,credentials,webhook_ready FROM reachwork_auth.channel_connections WHERE workspace_id=%s AND kind=%s',(a['workspace_id'],kind)).fetchone()
  if not row:raise HTTPException(404,'Connect this channel first.')
  try:data=providers.decrypt(row['credentials'])
  except providers.ChannelError as e:raise fail(e)
  return {'callback_url':callback_url(row['id'],kind),'verify_token':data['verify_token'] if kind=='whatsapp' else None,'webhook_ready':row['webhook_ready']}

@router.post('/{kind}/disconnect')
def disconnect(kind:str,request:Request):
 with connect() as c:
  a=admin_account(c,request);row=c.execute('SELECT credentials FROM reachwork_auth.channel_connections WHERE workspace_id=%s AND kind=%s',(a['workspace_id'],kind)).fetchone()
  if row and kind=='telegram':
   try:providers.telegram(providers.decrypt(row['credentials'])['bot_token'],'deleteWebhook',{'drop_pending_updates':False})
   except providers.ChannelError as e:raise fail(e)
  c.execute('UPDATE reachwork_auth.channel_connections SET enabled=false,webhook_ready=false,credentials=%s,updated_at=now() WHERE workspace_id=%s AND kind=%s',('',a['workspace_id'],kind))
 return {'disconnected':True}

@router.get('/templates')
def templates(request:Request):
 with connect() as c:
  a=account(c,request);return c.execute('SELECT template_id,name,language,status,components,updated_at FROM reachwork_auth.channel_templates WHERE workspace_id=%s ORDER BY name',(a['workspace_id'],)).fetchall()

@router.post('/templates/sync')
def sync_templates(request:Request):
 try:
  with connect() as c:
   a=admin_account(c,request);row=c.execute("SELECT credentials FROM reachwork_auth.channel_connections WHERE workspace_id=%s AND kind='whatsapp' AND enabled AND verified",(a['workspace_id'],)).fetchone()
   if not row:raise providers.ChannelError('Verify the WhatsApp connection first.')
   cred=providers.decrypt(row['credentials']);items=[];after=None
   for _ in range(20):
    from urllib.parse import urlencode
    result=providers.graph(cred['business_account_id']+'/message_templates?'+urlencode({'limit':100,**({'after':after} if after else {})}),cred['access_token'])
    items.extend(result.get('data',[]));after=result.get('paging',{}).get('cursors',{}).get('after') if result.get('paging',{}).get('next') else None
    if not after:break
   if after:raise providers.ChannelError('Template catalogue exceeds the sync limit; no partial catalogue was saved.')
   # Mark unseen templates unavailable; never retain stale approved state.
   c.execute("UPDATE reachwork_auth.channel_templates SET status='NOT_IN_LATEST_SYNC' WHERE workspace_id=%s",(a['workspace_id'],))
   for t in items:c.execute('''INSERT INTO reachwork_auth.channel_templates(workspace_id,template_id,name,language,status,components) VALUES(%s,%s,%s,%s,%s,%s)
    ON CONFLICT(workspace_id,template_id) DO UPDATE SET name=EXCLUDED.name,language=EXCLUDED.language,status=EXCLUDED.status,components=EXCLUDED.components,updated_at=now()''',(a['workspace_id'],t['id'],t['name'],t['language'],t['status'],Jsonb(t.get('components',[]))))
   return {'synced':len(items),'more_available':False}
 except providers.ChannelError as e:raise fail(e)

class Recipient(service.Input):
 channel:str=Field(pattern='^(gmail|whatsapp|telegram)$')
 address:str=Field(min_length=1,max_length=254)
 name:str=Field(min_length=1,max_length=200)
 consent:str=Field(pattern='^(unknown|opted_in|existing_relationship|public_business|suppressed)$')
 consent_note:str=Field(min_length=5,max_length=1000)

@router.get('/recipients')
def recipients(request:Request):
 with connect() as c:
  a=account(c,request,'draft_outreach');return c.execute('SELECT * FROM reachwork_auth.channel_recipients WHERE workspace_id=%s ORDER BY updated_at DESC LIMIT 500',(a['workspace_id'],)).fetchall()

@router.post('/recipients')
def save_recipient(data:Recipient,request:Request):
 with connect() as c:
  a=admin_account(c,request)
  if data.channel=='gmail':
   try:address=str(tools.Email(to=data.address,subject='Validation',body='Validation').to).lower()
   except ValueError:raise HTTPException(422,'Enter a valid email address.')
  elif data.channel=='whatsapp':
   normalized=tools.normalize([data.address],'IN')['contacts']
   if not normalized or '@' in normalized[0]:raise HTTPException(422,'Enter a valid phone number with country code.')
   address=normalized[0]
  else:
   if not re.fullmatch(r'-?\d{1,25}',data.address):raise HTTPException(422,'Telegram uses a chat identifier from an existing bot conversation.')
   address=data.address
  previous=c.execute('SELECT consent FROM reachwork_auth.channel_recipients WHERE workspace_id=%s AND channel=%s AND address=%s',(a['workspace_id'],data.channel,address)).fetchone()
  if previous and previous['consent']=='suppressed' and data.consent!='suppressed':raise HTTPException(409,'An opt-out cannot be cleared here. Obtain and record a fresh explicit re-subscription through the channel.')
  return c.execute('''INSERT INTO reachwork_auth.channel_recipients(id,workspace_id,channel,address,name,consent,consent_note) VALUES(%s,%s,%s,%s,%s,%s,%s)
   ON CONFLICT(workspace_id,channel,address) DO UPDATE SET name=EXCLUDED.name,consent=EXCLUDED.consent,consent_note=EXCLUDED.consent_note,updated_at=now() RETURNING id''',(uuid4(),a['workspace_id'],data.channel,address,data.name,data.consent,data.consent_note)).fetchone()

class Batch(service.Input):proposals:list[service.Proposal]=Field(min_length=1,max_length=25)
@router.post('/proposals')
def propose(data:Batch,request:Request):
 with connect() as c:a=account(c,request,'draft_outreach')
 result=[];errors=[]
 for proposal in data.proposals:
  try:result.append(service.propose(proposal,a))
  except providers.ChannelError as e:errors.append({'recipient_id':str(proposal.recipient_id),'error':str(e)})
 return {'proposals':result,'blocked':errors,'sent':False}

@router.get('/outbox')
def outbox(request:Request):
 with connect() as c:
  a=session_account(c,request)
  if not any(tools.permitted(a,p) for p in ('view_inbox','draft_outreach','approve_outreach')):raise HTTPException(403,'Inbox access is required.')
  return c.execute('SELECT id,recipient_id,thread_id,payload,status,error,external_id,created_at,authorization,source_run_id FROM reachwork_auth.channel_outbox WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100',(a['workspace_id'],)).fetchall()

@router.post('/outbox/{proposal_id}/{decision}')
def review(proposal_id:UUID,decision:str,request:Request):
 if decision not in ('approve','reject'):raise HTTPException(404,'Unknown decision.')
 with connect() as c:
  a=account(c,request,'approve_outreach');row=c.execute('SELECT * FROM reachwork_auth.channel_outbox WHERE id=%s AND workspace_id=%s FOR UPDATE',(proposal_id,a['workspace_id'])).fetchone()
  if not row:raise HTTPException(404,'Proposal not found.')
  if row['status']!='pending':raise HTTPException(409,'Only pending proposals can be reviewed.')
  if decision=='approve':
   try:
    recipient=c.execute('SELECT * FROM reachwork_auth.channel_recipients WHERE id=%s AND workspace_id=%s',(row['recipient_id'],a['workspace_id'])).fetchone()
    service.eligible(c,a['workspace_id'],recipient,row['payload'])
    if recipient['channel']=='gmail':
     if not google.connection_status(a['workspace_id'])['connected']:raise providers.ChannelError('Connect Gmail before approving email delivery.')
    else:service.connection(c,a['workspace_id'],recipient['channel'])
   except providers.ChannelError as error:raise fail(error)
  c.execute('UPDATE reachwork_auth.channel_outbox SET status=%s,reviewed_by=%s,updated_at=now() WHERE id=%s',('approved' if decision=='approve' else 'rejected',a['id'],proposal_id))
 return {'status':'approved' if decision=='approve' else 'rejected'}

@router.get('/threads')
def threads(request:Request):
 with connect() as c:
  a=account(c,request,'view_inbox');return c.execute('''SELECT t.*,r.name,r.address,r.consent FROM reachwork_auth.channel_threads t JOIN reachwork_auth.channel_recipients r ON r.id=t.recipient_id
   WHERE t.workspace_id=%s ORDER BY t.updated_at DESC LIMIT 100''',(a['workspace_id'],)).fetchall()

@router.get('/threads/{thread_id}')
def thread(thread_id:UUID,request:Request):
 with connect() as c:
  a=account(c,request,'view_inbox');row=c.execute('SELECT * FROM reachwork_auth.channel_threads WHERE id=%s AND workspace_id=%s',(thread_id,a['workspace_id'])).fetchone()
  if not row:raise HTTPException(404,'Conversation not found.')
  return {**row,'messages':list(reversed(c.execute('SELECT id,direction,body,status,created_at FROM reachwork_auth.channel_messages WHERE thread_id=%s AND workspace_id=%s ORDER BY created_at DESC LIMIT 100',(thread_id,a['workspace_id'])).fetchall()))}

@router.post('/threads/{thread_id}/takeover')
def takeover(thread_id:UUID,request:Request):
 with connect() as c:
  a=account(c,request,'draft_outreach');row=c.execute("UPDATE reachwork_auth.channel_threads SET control='human',control_version=control_version+1,updated_at=now() WHERE id=%s AND workspace_id=%s RETURNING id",(thread_id,a['workspace_id'])).fetchone()
  if not row:raise HTTPException(404,'Conversation not found.')
  c.execute("UPDATE reachwork_auth.channel_outbox SET status='rejected',error='Human took over this conversation' WHERE thread_id=%s AND status IN ('pending','approved')",(thread_id,))
  c.execute("UPDATE reachwork_auth.channel_incoming_jobs SET status='cancelled',error='Human took over' WHERE thread_id=%s AND status='queued'",(thread_id,))
 return {'control':'human'}

@router.get('/hooks/whatsapp/{connection_id}')
def verify_hook(connection_id:UUID,request:Request):
 with connect() as c:
  row=c.execute("SELECT credentials FROM reachwork_auth.channel_connections WHERE id=%s AND kind='whatsapp' AND enabled",(connection_id,)).fetchone()
  if not row:raise HTTPException(404,'Connection not found.')
  credential=providers.decrypt(row['credentials'])
  if request.query_params.get('hub.mode')!='subscribe' or not hmac.compare_digest(request.query_params.get('hub.verify_token',''),credential['verify_token']):raise HTTPException(403,'Verification failed.')
  c.execute('UPDATE reachwork_auth.channel_connections SET webhook_ready=true WHERE id=%s',(connection_id,))
  return PlainTextResponse(request.query_params.get('hub.challenge',''))

@router.post('/hooks/{kind}/{connection_id}')
async def webhook(kind:str,connection_id:UUID,request:Request):
 if kind not in ('whatsapp','telegram'):raise HTTPException(404,'Unknown channel.')
 if int(request.headers.get('content-length','0'))>1_000_000:raise HTTPException(413,'Webhook too large.')
 chunks=[];size=0
 async for chunk in request.stream():
  size+=len(chunk)
  if size>1_000_000:raise HTTPException(413,'Webhook too large.')
  chunks.append(chunk)
 raw=b''.join(chunks)
 with connect() as c:
  row=c.execute('SELECT * FROM reachwork_auth.channel_connections WHERE id=%s AND kind=%s AND enabled',(connection_id,kind)).fetchone()
  if not row:raise HTTPException(404,'Connection not found.')
  credential=providers.decrypt(row['credentials'])
  if kind=='whatsapp':
   signature='sha256='+hmac.new(credential['app_secret'].encode(),raw,hashlib.sha256).hexdigest()
   if not hmac.compare_digest(signature,request.headers.get('x-hub-signature-256','')):raise HTTPException(403,'Signature rejected.')
  elif not hmac.compare_digest(credential['webhook_secret'],request.headers.get('x-telegram-bot-api-secret-token','')):raise HTTPException(403,'Webhook secret rejected.')
  try:data=json.loads(raw)
  except ValueError:raise HTTPException(400,'Invalid webhook.')
  if kind=='telegram':
   message=data.get('message',{});chat=message.get('chat',{})
   if message.get('text') and chat.get('type')=='private':service.ingest(c,connection_id,kind,str(chat['id']),chat.get('first_name','Telegram contact'),str(chat['id']),'telegram-update:'+credential.get('bot_id',str(connection_id))+':'+str(data['update_id']),message['text'],True,timestamp=message.get('date'))
  else:
   for entry in data.get('entry',[]):
    if str(entry.get('id'))!=credential['business_account_id']:continue
    for change in entry.get('changes',[]):
     value=change.get('value',{})
     if str(value.get('metadata',{}).get('phone_number_id'))!=credential['phone_number_id']:continue
     for m in value.get('messages',[]):
      address=m.get('from') or m.get('from_user_id')
      if address and m.get('type')=='text':service.ingest(c,connection_id,kind,address,'WhatsApp contact',address,m['id'],m['text']['body'],timestamp=float(m.get('timestamp','0')) or None)
     for status in value.get('statuses',[]):
      if status.get('status') in ('delivered','read','failed'):
       c.execute('INSERT INTO reachwork_auth.channel_delivery_events(workspace_id,external_id,status) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(row['workspace_id'],status['id'],status['status']))
       c.execute("UPDATE reachwork_auth.channel_outbox SET status=CASE WHEN status='read' THEN 'read' WHEN status='delivered' AND %s='failed' THEN status ELSE %s END,updated_at=now() WHERE workspace_id=%s AND external_id=%s",(status['status'],status['status'],row['workspace_id'],status['id']))
 return {'received':True}

@router.post('/gmail/sync')
def sync_gmail(request:Request):
 with connect() as c:a=admin_account(c,request)
 try:
  from .gmail import sync
  return sync(a['workspace_id'])
 except (providers.ChannelError,google.GoogleError) as e:raise fail(e)
