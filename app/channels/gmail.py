import base64,json,time
from datetime import datetime,timezone
from email.utils import parseaddr
from urllib.parse import urlencode
from app.database import connect
from app.mission import google,tools
from . import service,providers
READ_SCOPE='https://www.googleapis.com/auth/gmail.readonly'

def text(payload):
 if payload.get('mimeType')=='text/plain' and payload.get('body',{}).get('data'):
  value=payload['body']['data'];return base64.urlsafe_b64decode(value+'='*((-len(value))%4)).decode('utf-8',errors='replace')[:20000]
 children='\n'.join(text(p) for p in payload.get('parts',[]))
 if children.strip():return children[:20000]
 if payload.get('mimeType')=='text/html' and payload.get('body',{}).get('data'):
  value=payload['body']['data'];parser=tools.TextParser();parser.feed(base64.urlsafe_b64decode(value+'='*((-len(value))%4)).decode('utf-8',errors='replace'));return ' '.join(parser.parts)[:20000]
 return ''

def sync(workspace_id):
 token=google.access_token(workspace_id,READ_SCOPE);headers={'Authorization':'Bearer '+token}
 with connect() as c:
  c.execute('SELECT pg_advisory_xact_lock(1980331005,hashtext(%s))',(str(workspace_id),))
  previous=c.execute('SELECT * FROM reachwork_auth.channel_sync WHERE workspace_id=%s',(workspace_id,)).fetchone()
  cursor=json.loads(previous['cursor']) if previous and previous['cursor'] else {}
  query=cursor.get('query') or 'in:inbox after:'+str(int(previous['last_sync'].timestamp())-120 if previous and previous['last_sync'] else int(time.time())-7*86400)
  params={'q':query,'maxResults':25}
  if cursor.get('page'):params['pageToken']=cursor['page']
  response=google.request_json('https://gmail.googleapis.com/gmail/v1/users/me/messages?'+urlencode(params),headers=headers)
  count=0
  for item in response.get('messages',[]):
   message=google.request_json('https://gmail.googleapis.com/gmail/v1/users/me/messages/'+item['id']+'?format=full',headers=headers)
   payload=message.get('payload',{});values={h['name'].lower():h['value'] for h in payload.get('headers',[])}
   name,address=parseaddr(values.get('from',''))
   try:address=str(tools.Email(to=address,subject='Validation',body='Validation').to).lower()
   except ValueError:continue
   service.ingest(c,None,'gmail',address,name or address,message['threadId'],message['id'],text(payload) or message.get('snippet',''),workspace_id=workspace_id,subject=values.get('subject','')[:200],timestamp=int(message.get('internalDate',str(int(time.time()*1000))))/1000)
   count+=1
  next_page=response.get('nextPageToken');saved={'query':query,'page':next_page} if next_page else {}
  c.execute('''INSERT INTO reachwork_auth.channel_sync(workspace_id,cursor,last_sync,error) VALUES(%s,%s,now(),NULL)
   ON CONFLICT(workspace_id) DO UPDATE SET cursor=EXCLUDED.cursor,last_sync=CASE WHEN %s THEN channel_sync.last_sync ELSE now() END,error=NULL''',(workspace_id,json.dumps(saved),bool(next_page)))
  return {'messages_processed':count,'more_available':bool(next_page)}
