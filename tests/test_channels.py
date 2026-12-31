"""Local API/storage integration. All channel providers are fake; no worker starts."""
import os,sys,json,time,hmac,hashlib
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from cryptography.fernet import Fernet
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.accounts.routes import router as auth_router
from app.channels.routes import router
from app.channels import service,providers,gmail
from app.database import connect,initialize
from app.mission import google

def run():
 workspaces=[];suffix=uuid4().hex;sent=[]
 def fake_request(url,method='GET',payload=None,headers=None):
  if '/getMe' in url:return {'ok':True,'result':{'id':123456,'is_bot':True,'username':'fixture_bot'}}
  if '/setWebhook' in url or '/deleteWebhook' in url:return {'ok':True,'result':True}
  if '/sendMessage' in url:sent.append(payload);return {'ok':True,'result':{'message_id':100+len(sent)}}
  if '/phone_numbers' in url:return {'data':[{'id':'111111'}]}
  if '/111111?' in url:return {'id':'111111','display_phone_number':'+14155552671'}
  if '/message_templates?' in url:return {'data':[{'id':'fixture-template','name':'catering_offer','language':'en','status':'APPROVED','components':[{'type':'BODY','text':'Hello {{1}}, would you like our catering menu?'}]}]}
  if '/fixture-template?' in url:return {'status':'APPROVED','components':[{'type':'BODY','text':'Hello {{1}}, would you like our catering menu?'}]}
  if '/messages' in url:sent.append(payload);return {'messages':[{'id':'fixture-wa-'+str(len(sent))}]}
  raise AssertionError('Unexpected fixture provider endpoint')
 env={'INTEGRATION_ENCRYPTION_KEY':Fernet.generate_key().decode(),'PUBLIC_BACKEND_URL':'https://fixture.example.test','REACHWORK_QUEUE_NAME':'fixture-channel-'+suffix}
 with patch.dict(os.environ,env),patch.object(providers,'request',side_effect=fake_request):
  initialize();app=FastAPI();app.include_router(auth_router,prefix='/api');app.include_router(router,prefix='/api')
  one=TestClient(app,base_url='http://localhost');two=TestClient(app,base_url='http://localhost')
  def api(client,path,method='GET',data=None,expected=200):
   response=client.request(method,'/api/'+path,json=data if method!='GET' else None)
   assert response.status_code==expected,(path,response.status_code,response.text)
   return response.json() if response.headers.get('content-type','').startswith('application/json') else response.text
  try:
   for label,client in [('one',one),('two',two)]:
    owner=api(client,'auth/signup','POST',{'name':'Channel Fixture','business':'Reachwork Channels Fixture '+suffix+' '+label,'email':suffix+label+'@example.com','password':'Channels-Fixture-21!'},201);workspaces.append(owner['workspaceId'])
   telegram=api(one,'channels/connect','POST',{'kind':'telegram','bot_token':'123456:abcdefghijklmnopqrstuvwxyz_123456'})
   assert telegram['verified'] and telegram['webhook_ready']
   with connect() as c:
    row=c.execute('SELECT credentials FROM reachwork_auth.channel_connections WHERE id=%s',(telegram['id'],)).fetchone();assert 'abcdefghijklmnopqrstuvwxyz' not in row['credentials'];credential=providers.decrypt(row['credentials'])
   hook='/api/channels/hooks/telegram/'+telegram['id'];body={'update_id':1,'message':{'date':int(time.time()),'chat':{'id':333,'type':'private','first_name':'Fixture Client'},'text':'/start'}}
   assert one.post(hook,json=body).status_code==403
   headers={'x-telegram-bot-api-secret-token':credential['webhook_secret']}
   assert one.post(hook,json=body,headers=headers).status_code==200;assert one.post(hook,json=body,headers=headers).status_code==200
   threads=api(one,'channels/threads');assert len(threads)==1
   messages=api(one,'channels/threads/'+threads[0]['id'])['messages'];assert len(messages)==1
   api(two,'channels/threads/'+threads[0]['id'],expected=404)
   recipients=api(one,'channels/recipients');recipient=recipients[0]
   payload={'proposals':[{'recipient_id':recipient['id'],'thread_id':threads[0]['id'],'body':'Here is the menu you requested.'}]}
   proposal=api(one,'channels/proposals','POST',payload);assert len(proposal['proposals'])==1 and not sent
   duplicate=api(one,'channels/proposals','POST',payload);assert duplicate['proposals'][0]['id']==proposal['proposals'][0]['id']
   pid=proposal['proposals'][0]['id'];api(two,'channels/outbox/'+pid+'/approve','POST',{},404)
   api(one,'channels/outbox/'+pid+'/approve','POST',{});service.tick();assert api(one,'channels/outbox')[0]['status']=='sent' and len(sent)==1
   api(one,'channels/outbox/'+pid+'/approve','POST',{},409)
   body['update_id']=2;body['message']['text']='Please unsubscribe me';one.post(hook,json=body,headers=headers)
   blocked=api(one,'channels/proposals','POST',{'proposals':[{'recipient_id':recipient['id'],'body':'A further offer'}]});assert blocked['blocked'] and not blocked['proposals']
   api(one,'channels/recipients','POST',{'channel':'telegram','address':'333','name':'Client','consent':'opted_in','consent_note':'Cannot silently override an opt-out'},409)
   body['update_id']=3;body['message']['text']='subscribe';one.post(hook,json=body,headers=headers)
   assert api(one,'channels/recipients')[0]['consent']=='opted_in'
   wa=api(one,'channels/connect','POST',{'kind':'whatsapp','phone_number_id':'111111','business_account_id':'222222','access_token':'fixture-access','app_secret':'fixture-app-secret'})
   assert wa['verified'] and not wa['webhook_ready']
   setup=api(one,'channels/whatsapp/setup');callback='/api/channels/hooks/whatsapp/'+wa['id']
   response=one.get(callback,params={'hub.mode':'subscribe','hub.verify_token':setup['verify_token'],'hub.challenge':'fixture-challenge'});assert response.status_code==200 and response.text=='fixture-challenge'
   api(one,'channels/templates/sync','POST',{});assert api(one,'channels/templates')[0]['status']=='APPROVED'
   saved=api(one,'channels/recipients','POST',{'channel':'whatsapp','address':'+14155552671','name':'Catering Fixture','consent':'opted_in','consent_note':'Fixture recipient explicitly opted in for catering offers'})
   approved=api(one,'channels/proposals','POST',{'proposals':[{'recipient_id':saved['id'],'body':'Preview','template_id':'fixture-template','variables':['Client']}]})
   assert approved['proposals'][0]['payload']['body']=='Hello Client, would you like our catering menu?'
   wid=approved['proposals'][0]['id'];api(one,'channels/outbox/'+wid+'/approve','POST',{});service.tick();assert len(sent)==2
   signed={'object':'whatsapp_business_account','entry':[{'id':'222222','changes':[{'value':{'metadata':{'phone_number_id':'111111'},'messages':[{'from':'14155552671','id':'fixture-inbound','timestamp':str(int(time.time())),'type':'text','text':{'body':'Can I see the menu?'}}]}}]}]}
   raw=json.dumps(signed).encode();signature='sha256='+hmac.new(b'fixture-app-secret',raw,hashlib.sha256).hexdigest()
   assert one.post(callback,content=raw,headers={'content-type':'application/json','x-hub-signature-256':'bad'}).status_code==403
   assert one.post(callback,content=raw,headers={'content-type':'application/json','x-hub-signature-256':signature}).status_code==200
   # Timeout outcome is never automatically replayed.
   next_proposal=api(one,'channels/proposals','POST',{'proposals':[{'recipient_id':saved['id'],'body':'Preview','template_id':'fixture-template','variables':['Customer']}]})['proposals'][0]
   api(one,'channels/outbox/'+next_proposal['id']+'/approve','POST',{})
   with patch.object(providers,'send',side_effect=providers.OutcomeUnknown('Fixture timeout')):service.tick()
   unknown=next(x for x in api(one,'channels/outbox') if x['id']==next_proposal['id']);assert unknown['status']=='unknown';service.tick();assert len(sent)==2
   print('Channel integration checks passed: encrypted verified connections, authenticated webhooks, replay deduplication, templates, exact review, fake sends, opt-outs, tenant isolation and uncertain-send protection. NO LIVE PROVIDER REQUESTS.',flush=True)
  finally:
   with connect() as c:
    for workspace in workspaces:
     row=c.execute('SELECT name FROM reachwork_auth.workspaces WHERE id=%s',(workspace,)).fetchone();assert row and row['name'].startswith('Reachwork Channels Fixture '+suffix)
     c.execute('DELETE FROM reachwork_auth.channel_outbox WHERE workspace_id=%s',(workspace,))
     c.execute('DELETE FROM reachwork_auth.users WHERE workspace_id=%s',(workspace,));c.execute('DELETE FROM reachwork_auth.workspaces WHERE id=%s',(workspace,))
if __name__=='__main__':run()
