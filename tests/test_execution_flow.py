import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import orchestration as o
from app.mission import google,tools
from app.mission.providers import ModelUnavailable
failures=set()

def fake_model(messages,context,response_type,prompt):
    task=messages[-1]['content']
    if response_type is o.Routing:
        ids=['agent-9','agent-7'] if 'extract' in task else ['agent-13','agent-21'] if 'email' in task else ['agent-3'] if 'meeting' in task else ['agent-20']
        return o.Routing(assignments=[o.Assignment(agent_id=i,task='Complete the assigned business task') for i in ids]),'gemini','fixture-model'
    if response_type is o.ToolStep:
        agent=context['specialist']['id'];results=context['tool_results']
        if 'fail once' in task and agent=='agent-7' and task not in failures:
            failures.add(task);raise ModelUnavailable('Fixture transient failure')
        name='';arguments={}
        if agent=='agent-9':
            if not results:name='list_uploaded_files'
            elif len(results)==1:name='extract_contacts';arguments={'document_id':str(results[0]['result'][0]['id']),'country':'IN'}
        elif agent=='agent-13' and not results:name='create_outreach_draft';arguments={'to':'fixture-recipient@example.com','subject':'Fixture Uncertain' if 'uncertain' in task else 'Review our services','body':'This is an isolated test draft.'}
        elif agent=='agent-3' and not results:name='propose_meeting';arguments={'to':'fixture-recipient@example.com','title':'Test meeting','start':'2027-01-15T10:00:00+05:30','end':'2027-01-15T10:30:00+05:30'}
        elif agent=='agent-21' and not results:name='check_action_policy'
        elif agent=='agent-20' and not results:name='get_business_profile'
        contribution=None if name else o.Contribution(status='completed',summary='Completed assigned test task using tool results',findings=['Tool results were reviewed'],missing_information=[])
        return o.ToolStep(tool_name=name,arguments_json=json.dumps(arguments),contribution=contribution),'gemini','fixture-model'
    if response_type is o.Plan:
        return o.Plan(reply='The team processed the task. Review any pending actions in Inbox.',draft=None,opportunities=[],research=[],questions=[]),'gemini','fixture-model'
    return o.Contribution(status='completed',summary='Completed fixture task',findings=[],missing_information=[]),'gemini','fixture-model'

def fake_google(url,method='GET',data=None,headers=None,form=False):
    if 'oauth2.googleapis.com/token' in url:return {'access_token':'fixture-access','refresh_token':'fixture-refresh','scope':' '.join(google.SCOPES),'expires_in':3600}
    if 'userinfo' in url:return {'email':'fixture-business@example.com','email_verified':True}
    if 'revoke' in url:return {}
    if 'freeBusy' in url:return {'calendars':{'primary':{'busy':[]}}}
    if '/events/' in url:raise google.GoogleError('Google returned HTTP 404.')
    if '/events?' in url:return {'id':data['id'],'hangoutLink':'https://meet.google.com/fixture-link'}
    if 'messages/send' in url:
        if 'Fixture Uncertain' in base64.urlsafe_b64decode(data['raw']).decode():raise google.GoogleError('Fixture timeout')
        return {'id':'fixture-message-id'}
    raise AssertionError('Unexpected network request '+url)

def server(port):
    os.environ['REACHWORK_QUEUE_NAME']='fixture-'+str(port)
    os.environ.update(GOOGLE_CLIENT_ID='fixture-client',GOOGLE_CLIENT_SECRET='fixture-secret',GOOGLE_REDIRECT_URI='http://localhost:3000/api/accounts/google/callback')
    from cryptography.fernet import Fernet
    os.environ['GOOGLE_TOKEN_ENCRYPTION_KEY']=Fernet.generate_key().decode()
    from app.main import app
    import uvicorn
    o.structured_answer=fake_model
    from app.mission import providers
    providers.post=lambda *args,**kwargs: (_ for _ in ()).throw(AssertionError('Live model HTTP is forbidden in fixture tests'))
    google.request_json=fake_google
    uvicorn.run(app,host='127.0.0.1',port=port,log_level='warning')

def check():
    port=21000+os.getpid()%1000;base='http://127.0.0.1:'+str(port)
    process=subprocess.Popen([sys.executable,__file__,'--server',str(port)],stdout=subprocess.DEVNULL)
    workspaces=[];suffix=str(uuid4());password='Execution-Test-92!'
    def api(path,method='GET',body=None,cookies=None,expected=200):
        request=Request(base+'/api/'+path,method=method,headers={'content-type':'application/json','Cookie':'; '.join(k+'='+v for k,v in (cookies or {}).items())},data=None if method=='GET' else json.dumps(body or {}).encode())
        # Keep redirects local in this test; callback success is verified separately.
        try:response=urlopen(request,timeout=15)
        except HTTPError as error:response=error
        result=json.load(response) if response.status!=204 else None
        assert response.status==expected,(path,response.status,result,expected)
        jar={}
        for value in response.headers.get_all('Set-Cookie',[]):
            key,value=value.split(';',1)[0].split('=',1)
            if value:jar[key]=value
        return result,jar
    def signup(label):
        value,cookies=api('auth/signup','POST',{'name':'Execution test','business':'Reachwork Execution Test '+label,'email':'reachwork-test-'+suffix+'-'+label+'@example.com','password':password},expected=201)
        workspaces.append(value['workspaceId']);return value,cookies
    def wait(run_id,cookies,statuses):
        for _ in range(150):
            run,_=api('execution/runs/'+run_id,cookies=cookies)
            if run['status'] in statuses:return run
            time.sleep(.1)
        raise AssertionError(('Run did not reach state',statuses,run))
    def start(cookies,message):
        chat,_=api('mission/chats','POST',{},cookies,201)
        body={'chat_id':chat['id'],'version':chat['version'],'request_id':str(uuid4()),'message':message}
        run,_=api('execution/runs','POST',body,cookies,202)
        duplicate,_=api('execution/runs','POST',body,cookies,202)
        assert duplicate['id']==run['id']
        return run,chat
    try:
        for _ in range(100):
            try:
                if urlopen(base+'/health',timeout=1).status==200:break
            except OSError:time.sleep(.1)
        admin,cookies=signup('one');other,outsider=signup('two')
        files,_=api('execution/documents','POST',{'name':'customers.csv','content_base64':base64.b64encode(b'Name,Phone,Email\nExample,+14155552671,client@example.com\nDuplicate,+14155552671,client@example.com').decode()},cookies,201)
        api('execution/documents','POST',{'name':'not-supported.exe','content_base64':base64.b64encode(b'x').decode()},cookies,422)
        run,chat=start(cookies,'extract phone numbers fail once '+suffix)
        api('execution/runs/'+run['id'],cookies=outsider,expected=404)
        failed=wait(run['id'],cookies,{'failed'});assert failed['error']=='Fixture transient failure'
        api('execution/runs/'+run['id']+'/retry','POST',{},cookies)
        done=wait(run['id'],cookies,{'completed'})
        ledger=[event for event in done['events'] if event['kind']=='agent_finished' and event['detail'].get('name')=='Ledger']
        assert len(ledger)==1,'Completed checkpoint must not rerun Ledger'
        saved,_=api('mission/chats/'+chat['id'],cookies=cookies);assert len(saved['messages'])==2 and saved['messages'][-1]['agents']
        # Review and action execution use a fake Google connection and fake endpoints.
        from cryptography.fernet import Fernet
        # The child key cannot be accessed here; use the actual OAuth callback route
        # through a no-redirect opener to establish the encrypted connection.
        connect,_=api('google/connect','POST',{},cookies)
        from urllib.parse import urlsplit,parse_qs
        state=parse_qs(urlsplit(connect['url']).query)['state'][0]
        from urllib.request import build_opener,HTTPRedirectHandler
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=build_opener(NoRedirect())
        req=Request(base+'/api/google/callback?state='+state+'&code=fixture-code',headers={'Cookie':'; '.join(k+'='+v for k,v in cookies.items())})
        try:opener.open(req)
        except HTTPError as response:
            assert response.code==303 and response.headers['location'].endswith('google=connected')
        state_result,_=api('google/status',cookies=cookies);assert state_result['connected'] and state_result['email']=='fixture-business@example.com'
        email_run,_=start(cookies,'prepare email')
        wait(email_run['id'],cookies,{'waiting_approval'})
        actions,_=api('execution/actions',cookies=cookies);action=next(a for a in actions if a['run_id']==email_run['id'])
        api('execution/actions/'+action['id']+'/approve','POST',{},outsider,404)
        api('execution/actions/'+action['id']+'/approve','POST',{},cookies)
        wait(email_run['id'],cookies,{'completed'})
        result,_=api('execution/actions',cookies=cookies);assert next(a for a in result if a['id']==action['id'])['status']=='completed'
        api('execution/actions/'+action['id']+'/approve','POST',{},cookies,409)
        meeting_run,_=start(cookies,'prepare meeting');wait(meeting_run['id'],cookies,{'waiting_approval'})
        meeting_actions,_=api('execution/actions',cookies=cookies);meeting=next(a for a in meeting_actions if a['run_id']==meeting_run['id'])
        api('execution/actions/'+meeting['id']+'/reject','POST',{},cookies);wait(meeting_run['id'],cookies,{'completed'})
        booking_run,_=start(cookies,'approve a meeting');wait(booking_run['id'],cookies,{'waiting_approval'})
        booking_actions,_=api('execution/actions',cookies=cookies);booking=next(a for a in booking_actions if a['run_id']==booking_run['id'])
        api('execution/actions/'+booking['id']+'/approve','POST',{},cookies);wait(booking_run['id'],cookies,{'completed'})
        booked,_=api('execution/actions',cookies=cookies);assert next(a for a in booked if a['id']==booking['id'])['status']=='completed'
        unknown_run,_=start(cookies,'prepare uncertain email');wait(unknown_run['id'],cookies,{'waiting_approval'})
        unknown_actions,_=api('execution/actions',cookies=cookies);uncertain=next(a for a in unknown_actions if a['run_id']==unknown_run['id'])
        api('execution/actions/'+uncertain['id']+'/approve','POST',{},cookies);wait(unknown_run['id'],cookies,{'completed'})
        outcomes,_=api('execution/actions',cookies=cookies);assert next(a for a in outcomes if a['id']==uncertain['id'])['status']=='unknown'
        api('execution/actions/'+uncertain['id']+'/approve','POST',{},cookies,409)
        # Recover a durable run left by an expired worker lease.
        recovery_chat,_=api('mission/chats','POST',{},cookies,201);recovery_id=str(uuid4())
        from app.database import connect as db_connect
        with db_connect() as c:
            c.execute("INSERT INTO reachwork_auth.mission_runs(id,workspace_id,user_id,chat_id,request_id,chat_version,message,status,lease_until,lease_owner,attempts,queue_name) VALUES(%s,%s,%s,%s,%s,1,'profile recovery','running',now()-interval '1 minute',%s,1,%s)",(recovery_id,admin['workspaceId'],admin['id'],recovery_chat['id'],uuid4(),uuid4(),'fixture-'+str(port)))
        recovered=wait(recovery_id,cookies,{'completed'});assert recovered['attempts']==2
        cancel_run,_=start(cookies,'another profile task');api('execution/runs/'+cancel_run['id']+'/cancel','POST',{},cookies)
        cancelled,_=api('execution/runs/'+cancel_run['id'],cookies=cookies);assert cancelled['status']=='cancelled'
        member,_=api('team','POST',{'name':'Restricted staff','email':'reachwork-test-'+suffix+'-staff@example.com','password':password,'role':'Staff','permissions':['discover_leads']},cookies,201)
        _,staff=api('auth/sign-in','POST',{'email':member['email'],'password':password})
        api('execution/documents',cookies=staff,expected=403)
        api('google/connect','POST',{},staff,403)
        api('execution/actions/'+meeting['id']+'/approve','POST',{},staff,403)
        print('Mock execution checks passed: durable queue, separate agent/tool calls, document extraction, checkpoint resume, workspace isolation, OAuth state/encryption flow, review, fake email execution, rejection, cancellation and permissions. NO LIVE MODEL OR GOOGLE REQUESTS.')
    finally:
        process.terminate();process.wait(timeout=10)
        from app.database import connect
        with connect() as c:
            for workspace in workspaces:
                row=c.execute('SELECT name FROM reachwork_auth.workspaces WHERE id=%s',(workspace,)).fetchone()
                assert row and row['name'].startswith('Reachwork Execution Test ')
                c.execute('DELETE FROM reachwork_auth.users WHERE workspace_id=%s',(workspace,))
                c.execute('DELETE FROM reachwork_auth.workspaces WHERE id=%s',(workspace,))

def unit_checks():
    from app.mission.documents import extract
    assert 'test' in extract('a.txt',b'test')
    from docx import Document
    document=Document();document.add_paragraph('Document test');stream=io.BytesIO();document.save(stream)
    assert 'Document test' in extract('a.docx',stream.getvalue())
    from openpyxl import Workbook
    workbook=Workbook();workbook.active.append(['Phone','+14155552671']);stream=io.BytesIO();workbook.save(stream)
    assert '+14155552671' in extract('a.xlsx',stream.getvalue())
    normalized=tools.normalize(['+14155552671','+14155552671','client@example.com'],'US')
    assert len(normalized['contacts'])==2
    with patch.object(tools.socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
        try:tools.public_page('https://internal.example.com')
        except tools.ToolError:pass
        else:raise AssertionError('Private address must be blocked')
    print('Parser, contact normalization and private-address protection unit checks passed.')

if __name__=='__main__':
    if '--server' in sys.argv:server(int(sys.argv[-1]))
    else:unit_checks();check()
