"""Fixed official API adapters; no credentials or raw errors returned to clients."""
import os,json
from urllib.parse import quote
import httpx
from cryptography.fernet import Fernet,InvalidToken
class ChannelError(Exception):pass
class OutcomeUnknown(ChannelError):pass

def cipher():
 value=os.getenv('INTEGRATION_ENCRYPTION_KEY') or os.getenv('GOOGLE_TOKEN_ENCRYPTION_KEY','')
 try:return Fernet(value.encode())
 except (ValueError,TypeError):raise ChannelError('Secure connection storage is not configured. Ask your administrator to finish setup.')
def encrypt(data):return cipher().encrypt(json.dumps(data).encode()).decode()
def decrypt(value):
 try:return json.loads(cipher().decrypt(value.encode()))
 except (InvalidToken,ValueError):raise ChannelError('This connection could not be unlocked. Reconnect the account.')

def request(url,method='GET',payload=None,headers=None):
 try:
  with httpx.Client(timeout=25,follow_redirects=False) as client:
   response=client.request(method,url,json=payload,headers=headers)
   if response.status_code>=400:raise ChannelError('The channel provider rejected the request. Check credentials, permissions and account status.')
   if len(response.content)>2_000_000:raise ChannelError('Provider response was too large.')
   data=response.json()
   if data.get('ok') is False or data.get('error'):raise ChannelError('The provider could not confirm the action.')
   return data
 except ChannelError:raise
 except (httpx.HTTPError,ValueError):raise OutcomeUnknown('The channel request could not be confirmed. Check its status before retrying.')

def graph(path,token,method='GET',payload=None):
 version=os.getenv('META_GRAPH_VERSION','v25.0')
 if version not in {'v23.0','v24.0','v25.0','v26.0'}:raise ChannelError('Unsupported Meta API version configuration.')
 return request('https://graph.facebook.com/'+version+'/'+path,method,payload,{'Authorization':'Bearer '+token})
def telegram(token,method,payload=None):
 return request('https://api.telegram.org/bot'+token+'/'+method,'POST',payload or {})

def verify_whatsapp(data):
 identity=graph(data['phone_number_id']+'?fields=id,display_phone_number,verified_name',data['access_token'])
 phones=graph(data['business_account_id']+'/phone_numbers?fields=id',data['access_token'])
 if str(identity.get('id'))!=data['phone_number_id'] or not any(str(p['id'])==data['phone_number_id'] for p in phones.get('data',[])):raise ChannelError('The phone number does not belong to this WhatsApp Business account.')
 return identity.get('display_phone_number',data['phone_number_id'])

def send(channel,credentials,address,payload):
 if channel=='telegram':
  result=telegram(credentials['bot_token'],'sendMessage',{'chat_id':address,'text':payload['body']})
  return 'telegram:'+address+':'+str(result['result']['message_id'])
 if channel=='whatsapp':
  message={'messaging_product':'whatsapp','to':address.lstrip('+')}
  if payload.get('template'):
   message.update(type='template',template=payload['template'])
  else:message.update(type='text',text={'body':payload['body']})
  result=graph(credentials['phone_number_id']+'/messages',credentials['access_token'],'POST',message)
  return result['messages'][0]['id']
 raise ChannelError('Unsupported channel.')
