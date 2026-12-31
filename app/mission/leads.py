"""Evidence-backed prospect records, qualification and the real pipeline API."""
import hashlib,json,re
from typing import Literal
from uuid import UUID,uuid4
from urllib.parse import urlsplit
from pydantic import BaseModel,ConfigDict,Field
from fastapi import APIRouter,Request,HTTPException
from psycopg.types.json import Jsonb
from app.database import connect
from app.accounts.security import session_account
from app.business.routes import profile_result

router=APIRouter(prefix='/leads')
STAGES={'Discovered','Qualified','Contacted','Interested','Meeting','Won','Lost'}
class Input(BaseModel):model_config=ConfigDict(extra='forbid')
class Observation(Input):
 evidence_id:UUID
 quote:str=Field(min_length=5,max_length=1200)
class Opportunity(Input):
 service:str=Field(min_length=1,max_length=250)
 service_reference:str=Field(min_length=3,max_length=500)
 observations:list[Observation]=Field(min_length=1,max_length=5)
 proposal:str=Field(min_length=1,max_length=2000)
 potential_benefit:str=Field(min_length=1,max_length=1000)
class Criterion(Input):
 name:Literal['services','audience','location','exclusions']
 assessment:Literal['match','mismatch','unknown']
 reason:str=Field(min_length=1,max_length=1000)
 observations:list[Observation]=Field(max_length=5)
class Qualification(Input):
 lead_id:UUID
 opportunities:list[Opportunity]=Field(max_length=5)
 criteria:list[Criterion]=Field(min_length=4,max_length=4)
 next_action:str=Field(min_length=1,max_length=1000)
class StageUpdate(Input):
 stage:str=Field(max_length=30)
 version:int=Field(ge=1)
 note:str=Field(min_length=3,max_length=1000)

def permitted(account,permission):return account['role']=='Admin' or permission in account['permissions']
def normalize(text):return ' '.join(text.casefold().split())
def valid_url(url):
 try:return isinstance(url,str) and urlsplit(url).scheme in ('https','http') and bool(urlsplit(url).hostname)
 except ValueError:return False

def capture(output,ctx,tool_name):
 """Provenance comes from real tool output, never model-supplied citations."""
 if not isinstance(output,dict):return output
 sources=[]
 if tool_name=='fetch_webpage':sources=[(output.get('url'),'website',output.get('text','')+'\nObserved single-page signals: '+json.dumps(output.get('page_signals',{}),ensure_ascii=False))]
 elif tool_name=='search_maps':sources=[(p.get('googleMapsUri') or p.get('websiteUri'),'listing',json.dumps(p,ensure_ascii=False)) for p in output.get('places',[])]
 elif tool_name=='search_web':
  sources=[(p.get('link'),'search_snippet',p.get('snippet') or p.get('title','')) for p in output.get('items',[])]
  # A grounded model summary is a research hypothesis, not a fetched page observation.
  sources += [(p.get('url'),'search_summary',output.get('summary','')) for p in output.get('sources',[])]
 if not sources:return output
 records=[]
 with connect() as c:
  for url,kind,text in sources[:15]:
   if not valid_url(url) or not text:continue
   text=text[:20000];fingerprint=hashlib.sha256((url+'|'+kind+'|'+text).encode()).hexdigest()
   row=c.execute('''INSERT INTO reachwork_auth.research_evidence(id,workspace_id,run_id,source_url,kind,content,fingerprint) VALUES(%s,%s,%s,%s,%s,%s,%s)
    ON CONFLICT(workspace_id,fingerprint) DO UPDATE SET fingerprint=EXCLUDED.fingerprint RETURNING id,source_url,kind''',(uuid4(),ctx['workspace_id'],ctx['run_id'],url,kind,text,fingerprint)).fetchone()
   records.append({**row,'notice':'Search summaries are unverified; fetch the page before asserting website observations.'})
 return {**output,'evidence_records':records}

def evidence(c,workspace_id,lead_id):
 return c.execute('''SELECT e.id,e.source_url,e.kind,e.content,e.created_at FROM reachwork_auth.research_evidence e JOIN reachwork_auth.lead_evidence l ON l.evidence_id=e.id
  JOIN reachwork_auth.mission_leads p ON p.id=l.lead_id WHERE l.lead_id=%s AND e.workspace_id=%s AND p.workspace_id=%s''',(lead_id,workspace_id,workspace_id)).fetchall()

def save_candidate(data,ctx):
 from .tools import ToolError,normalize as contacts
 with connect() as c:
  refs=c.execute('SELECT id,content,kind FROM reachwork_auth.research_evidence WHERE workspace_id=%s AND source_url=%s ORDER BY created_at DESC LIMIT 10',(ctx['workspace_id'],data.source_url)).fetchall()
  if not refs:raise ToolError('First obtain this source through a research tool. Invented source URLs cannot create leads.')
  # A source URL alone does not establish a person's contact information.
  corpus=normalize(' '.join(r['content'] for r in refs))
  if normalize(data.name) not in corpus:raise ToolError('The business name must appear in the captured evidence.')
  if data.email and str(data.email).casefold() not in corpus:raise ToolError('Email is not present in the captured source.')
  if data.phone:
   digits=re.sub(r'\D','',data.phone)
   if len(digits)<7 or digits not in {re.sub(r'\D','',p) for p in re.findall(r'[+]?\d[\d ()-]{6,}\d',corpus)}:raise ToolError('Phone number is not supported by source evidence.')
  if normalize(data.evidence) not in corpus:raise ToolError('Lead evidence must be an exact passage from the captured source.')
  c.execute('SELECT pg_advisory_xact_lock(1980331003,hashtext(%s))',(str(ctx['workspace_id'])+'|'+normalize(data.name),))
  existing=c.execute("SELECT id,source_key,details FROM reachwork_auth.mission_leads WHERE workspace_id=%s AND ((%s<>'' AND lower(details->>'email')=%s) OR (%s<>'' AND details->>'phone'=%s)) LIMIT 1",(ctx['workspace_id'],str(data.email or ''),str(data.email or '').lower(),data.phone,data.phone)).fetchone()
  if existing and normalize(existing['details']['name'])!=normalize(data.name):raise ToolError('This contact already belongs to another saved prospect. Review the possible duplicate before merging.')
  key=hashlib.sha256((data.source_url.lower().rstrip('/')+'|'+normalize(data.name)).encode()).hexdigest()
  if existing:key=existing['source_key']
  previous=c.execute('SELECT * FROM reachwork_auth.mission_leads WHERE workspace_id=%s AND source_key=%s',(ctx['workspace_id'],key)).fetchone()
  details=data.model_dump(mode='json')
  if previous and previous['details']==details:row=previous
  else:
   row=c.execute('''INSERT INTO reachwork_auth.mission_leads(id,workspace_id,source_key,details) VALUES(%s,%s,%s,%s)
    ON CONFLICT(workspace_id,source_key) DO UPDATE SET details=EXCLUDED.details,version=mission_leads.version+1,content_version=mission_leads.content_version+1,updated_at=now() RETURNING *''',(uuid4(),ctx['workspace_id'],key,Jsonb(details))).fetchone()
  added=False
  for ref in refs:
   if c.execute('INSERT INTO reachwork_auth.lead_evidence(lead_id,evidence_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING lead_id',(row['id'],ref['id'])).fetchone():added=True
  if previous and previous['details']==details and added:
   row=c.execute('UPDATE reachwork_auth.mission_leads SET version=version+1,content_version=content_version+1,updated_at=now() WHERE id=%s RETURNING *',(row['id'],)).fetchone()
  return row

def score_qualification(data,lead,profile,requirement,refs):
 """Deterministic score based on validated citations, not model-invented numbers."""
 from .tools import ToolError,normalize as contacts
 sources={str(e['id']):e for e in refs};criteria={x.name:x for x in data.criteria}
 if set(criteria)!={'services','audience','location','exclusions'}:raise ToolError('Assess each qualification criterion exactly once.')
 used=set()
 def validate(observations):
  for observation in observations:
   e=sources.get(str(observation.evidence_id))
   if not e or normalize(observation.quote) not in normalize(e['content']):raise ToolError('A cited observation is not supported by this lead evidence.')
   if e['kind']=='search_summary':raise ToolError('Fetch or verify the source before using a generated search summary as an observation.')
   used.add(str(e['id']))
 for criterion in data.criteria:
  validate(criterion.observations)
  if criterion.assessment!='unknown' and not criterion.observations and not (criterion.name=='exclusions' and not (requirement or {}).get('exclusions') and criterion.assessment=='match'):raise ToolError('A match or mismatch needs source observations; otherwise mark unknown.')
 for opportunity in data.opportunities:
  if normalize(opportunity.service_reference) not in normalize(profile.get('offer','')):raise ToolError('The proposed service is not supported by the saved business offering.')
  validate(opportunity.observations)
 # A missing criterion cannot silently earn points. Location is optional.
 weights={'services':25,'audience':20,'location':10,'opportunity':25,'contact':10,'evidence':10}
 contact=bool(contacts([str(lead['details'].get('email') or ''),lead['details'].get('phone','')],'IN')['contacts'])
 components={k:(weights[k] if criteria[k].assessment=='match' else 0) for k in ('services','audience','location')}
 if not requirement or not requirement.get('location'):weights['location']=0;components['location']=0
 if data.opportunities and criteria['services'].assessment!='match':raise ToolError('Opportunities require an evidence-supported service match.')
 coverage=min(100,round(sum({'website':100,'listing':80,'search_snippet':40,'document':75}.get(sources[i]['kind'],0) for i in used)/max(1,len(used))))
 components.update(opportunity=25 if data.opportunities else 0,contact=10 if contact else 0,evidence=round(coverage/10))
 score=round(sum(components.values())/sum(weights.values())*100)
 excluded=criteria['exclusions'].assessment=='mismatch'
 # No confirmed requirement or unchecked exclusions can authorize prospect outreach.
 qualified=bool(requirement and requirement.get('status')=='Active' and score>=65 and coverage>=60 and (not requirement.get('location') or criteria['location'].assessment=='match') and data.opportunities and criteria['services'].assessment=='match' and criteria['audience'].assessment=='match' and criteria['exclusions'].assessment=='match' and contact and not excluded)
 status='Not qualified' if excluded or criteria['services'].assessment=='mismatch' or criteria['audience'].assessment=='mismatch' or (requirement and requirement.get('location') and criteria['location'].assessment=='mismatch') else 'Qualified' if qualified else 'Needs review'
 return {'score':score,'status':status,'evidence_coverage':coverage,'score_components':components,'criteria':[x.model_dump(mode='json') for x in data.criteria],
  'opportunities':[{**x.model_dump(mode='json'),'classification':'inferred opportunity; not confirmed buying intent'} for x in data.opportunities],
  'next_action':data.next_action,'business_version':profile.get('version',0),'requirement_id':str(requirement['id']) if requirement else None,'requirement_version':requirement.get('version') if requirement else None,
  'lead_version':lead.get('content_version',lead['version']),'notice':'Score is a prioritization rubric, not purchase probability. Contact availability is not consent.'}

def qualify(data,ctx,account):
 from .tools import ToolError
 with connect() as c:
  lead=c.execute('SELECT * FROM reachwork_auth.mission_leads WHERE id=%s AND workspace_id=%s FOR UPDATE',(data.lead_id,ctx['workspace_id'])).fetchone()
  if not lead:raise ToolError('Lead not found.')
  profile=profile_result(c,account);req=ctx.get('requirement')
  report=score_qualification(data,lead,profile,req,evidence(c,ctx['workspace_id'],data.lead_id))
  c.execute('''INSERT INTO reachwork_auth.lead_qualifications(lead_id,workspace_id,report) VALUES(%s,%s,%s)
   ON CONFLICT(lead_id) DO UPDATE SET report=EXCLUDED.report,updated_at=now()''',(data.lead_id,ctx['workspace_id'],Jsonb(report)))
  if report['status']=='Qualified' and lead['stage']=='Discovered' and not stale(c,account,lead,report):
   move(c,account,data.lead_id,StageUpdate(stage='Qualified',version=lead['version'],note='Evidence-backed qualification passed the current rubric'))
  return report

def stale(c,account,lead,report,cache=None):
 if not report:return True
 if report.get('business_version')!=(cache['business_version'] if cache is not None else profile_result(c,account).get('version',0)) or report.get('lead_version')!=lead.get('content_version',lead['version']):return True
 if not report.get('requirement_id'):return True
 row=cache['requirements'].get(report['requirement_id']) if cache is not None else c.execute('SELECT version,details FROM reachwork_auth.customer_requirements WHERE id=%s AND workspace_id=%s',(report['requirement_id'],account['workspace_id'])).fetchone()
 return not row or row['version']!=report.get('requirement_version') or row['details']['status']!='Active'

def access(c,request,write=False):
 a=session_account(c,request)
 if not permitted(a,'view_pipeline') and (write or not permitted(a,'discover_leads')):raise HTTPException(403,'Pipeline permission is required.' if write else 'Lead access is required.')
 return a

@router.get('')
def list_leads(request:Request):
 with connect() as c:
  a=access(c,request)
  rows=c.execute('''SELECT l.*,q.report FROM reachwork_auth.mission_leads l LEFT JOIN reachwork_auth.lead_qualifications q ON q.lead_id=l.id AND q.workspace_id=l.workspace_id
    WHERE l.workspace_id=%s ORDER BY l.updated_at DESC LIMIT 300''',(a['workspace_id'],)).fetchall()
  cache={'business_version':profile_result(c,a).get('version',0),'requirements':{str(r['id']):r for r in c.execute('SELECT id,version,details FROM reachwork_auth.customer_requirements WHERE workspace_id=%s',(a['workspace_id'],)).fetchall()}}
  counts={r['lead_id']:r['n'] for r in c.execute('SELECT e.lead_id,count(*) AS n FROM reachwork_auth.lead_evidence e JOIN reachwork_auth.mission_leads l ON l.id=e.lead_id WHERE l.workspace_id=%s GROUP BY e.lead_id',(a['workspace_id'],)).fetchall()}
  for row in rows:
   row['qualification_stale']=stale(c,a,row,row['report'],cache);row['evidence_count']=counts.get(row['id'],0)
  return rows

@router.get('/{lead_id}')
def detail(lead_id:UUID,request:Request):
 with connect() as c:
  a=access(c,request);row=c.execute('''SELECT l.*,q.report FROM reachwork_auth.mission_leads l LEFT JOIN reachwork_auth.lead_qualifications q ON q.lead_id=l.id
    WHERE l.workspace_id=%s AND l.id=%s''',(a['workspace_id'],lead_id)).fetchone()
  if not row:raise HTTPException(404,'Lead not found.')
  return {**row,'qualification_stale':stale(c,a,row,row['report']),'evidence':evidence(c,a['workspace_id'],lead_id),'history':c.execute('SELECT previous_stage,stage,note,created_at FROM reachwork_auth.lead_stage_history WHERE lead_id=%s AND workspace_id=%s ORDER BY id DESC LIMIT 30',(lead_id,a['workspace_id'])).fetchall()}

def move(c,a,lead_id,data):
 if data.stage not in STAGES:raise HTTPException(422,'Unknown pipeline stage.')
 row=c.execute('SELECT * FROM reachwork_auth.mission_leads WHERE id=%s AND workspace_id=%s FOR UPDATE',(lead_id,a['workspace_id'])).fetchone()
 if not row:raise HTTPException(404,'Lead not found.')
 if row['version']!=data.version:raise HTTPException(409,'Lead changed. Refresh before updating.')
 report=c.execute('SELECT report FROM reachwork_auth.lead_qualifications WHERE lead_id=%s AND workspace_id=%s',(lead_id,a['workspace_id'])).fetchone()
 if data.stage=='Qualified' and (not report or report['report']['status']!='Qualified' or stale(c,a,row,report['report'])):raise HTTPException(409,'A current qualified report is required before moving to Qualified.')
 c.execute('UPDATE reachwork_auth.mission_leads SET stage=%s,version=version+1,updated_at=now() WHERE id=%s',(data.stage,lead_id))
 # Stage changes do not invalidate research/qualification content versions.
 c.execute('INSERT INTO reachwork_auth.lead_stage_history(lead_id,workspace_id,actor_id,previous_stage,stage,note) VALUES(%s,%s,%s,%s,%s,%s)',(lead_id,a['workspace_id'],a['id'],row['stage'],data.stage,data.note))
 return {'id':lead_id,'stage':data.stage,'version':row['version']+1}

@router.patch('/{lead_id}/stage')
def update_stage(lead_id:UUID,data:StageUpdate,request:Request):
 with connect() as c:return move(c,access(c,request,True),lead_id,data)

def outreach_guard(email,ctx,account):
 from .tools import ToolError
 with connect() as c:
  if c.execute("SELECT id FROM reachwork_auth.channel_recipients WHERE workspace_id=%s AND channel='gmail' AND lower(address)=%s AND consent='suppressed'",(ctx['workspace_id'],email.lower())).fetchone():raise ToolError('This recipient opted out. Email outreach is suppressed.')
  rows=c.execute("SELECT l.*,q.report FROM reachwork_auth.mission_leads l LEFT JOIN reachwork_auth.lead_qualifications q ON q.lead_id=l.id WHERE l.workspace_id=%s AND lower(l.details->>'email')=%s",(ctx['workspace_id'],email.lower())).fetchall()
  if rows and not any(r['report'] and r['report']['status']=='Qualified' and not stale(c,account,r,r['report']) for r in rows):raise ToolError('This saved prospect is not currently qualified. Review evidence and qualification before outreach.')
