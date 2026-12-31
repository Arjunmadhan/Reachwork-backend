import sys,unittest,copy
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import leads,tools,orchestration as o
from app.mission.hierarchy import SUPERVISORS
from app.mission.agents import SEEDS
EID=uuid4();LID=uuid4();RID=uuid4()
TEXT='Example Jewels is a jewellery retailer in Chennai. Enquiries are handled by phone. Email sales@example.com. Phone +14155552671.'
OBS={'evidence_id':str(EID),'quote':'Example Jewels is a jewellery retailer in Chennai.'}
PROFILE={'offer':'Website development and AI automation','version':1}
REQ={'id':RID,'version':1,'status':'Active','location':'Chennai','exclusions':''}
LEAD={'id':LID,'version':1,'content_version':1,'details':{'email':'sales@example.com','phone':'+14155552671'}}
REFS=[{'id':EID,'kind':'website','content':TEXT}]
PAYLOAD={'lead_id':str(LID),'opportunities':[{'service':'AI customer enquiries','service_reference':'AI automation','observations':[{'evidence_id':str(EID),'quote':'Enquiries are handled by phone.'}],'proposal':'Investigate whether an enquiry assistant would help.','potential_benefit':'Could provide another way to ask routine questions.'}], 'criteria':[{'name':name,'assessment':'match','reason':'Matches the supplied context','observations':[] if name=='exclusions' else [OBS]} for name in ['services','audience','location','exclusions']],'next_action':'Review the opportunity with the owner.'}

class Discovery(unittest.TestCase):
 def test_deterministic_score_and_no_claimed_purchase_probability(self):
  report=leads.score_qualification(leads.Qualification.model_validate(PAYLOAD),LEAD,PROFILE,REQ,REFS)
  self.assertEqual(report['status'],'Qualified');self.assertEqual(report['score'],100);self.assertIn('not purchase probability',report['notice'])
 def test_invented_quote_or_cross_tenant_id_rejected(self):
  for change in ['quote','evidence_id']:
   p=copy.deepcopy(PAYLOAD);p['opportunities'][0]['observations'][0][change]='invented words' if change=='quote' else str(uuid4())
   with self.assertRaises(tools.ToolError):leads.score_qualification(leads.Qualification.model_validate(p),LEAD,PROFILE,REQ,REFS)
 def test_unsupported_service_and_model_summary_blocked(self):
  p=copy.deepcopy(PAYLOAD);p['opportunities'][0]['service_reference']='Inventory hardware'
  with self.assertRaises(tools.ToolError):leads.score_qualification(leads.Qualification.model_validate(p),LEAD,PROFILE,REQ,REFS)
  with self.assertRaises(tools.ToolError):leads.score_qualification(leads.Qualification.model_validate(PAYLOAD),LEAD,PROFILE,REQ,[{**REFS[0],'kind':'search_summary'}])
 def test_exclusion_or_missing_criterion_blocks_qualification(self):
  p=copy.deepcopy(PAYLOAD);p['criteria'][-1].update(assessment='mismatch',observations=[OBS])
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(p),LEAD,PROFILE,REQ,REFS)['status'],'Not qualified')
  p=copy.deepcopy(PAYLOAD);p['criteria'][1].update(assessment='unknown',observations=[])
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(p),LEAD,PROFILE,REQ,REFS)['status'],'Needs review')
 def test_no_requirement_or_no_contacts_cannot_qualify(self):
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(PAYLOAD),LEAD,PROFILE,None,REFS)['status'],'Needs review')
  lead={**LEAD,'details':{'email':None,'phone':''}}
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(PAYLOAD),lead,PROFILE,REQ,REFS)['status'],'Needs review')
 def test_location_boundary_and_weak_evidence_require_review(self):
  p=copy.deepcopy(PAYLOAD);p['criteria'][2]['assessment']='mismatch'
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(p),LEAD,PROFILE,REQ,REFS)['status'],'Not qualified')
  self.assertEqual(leads.score_qualification(leads.Qualification.model_validate(PAYLOAD),LEAD,PROFILE,REQ,[{**REFS[0],'kind':'search_snippet'}])['status'],'Needs review')
 def test_all_specialists_in_exactly_one_supervisor(self):
  ids=[i for s in SUPERVISORS for i in s['members']]
  self.assertEqual(len(SUPERVISORS),5);self.assertEqual(len(ids),len(set(ids)));self.assertEqual(set(ids),{a['id'] for a in SEEDS})
 def test_supervisor_cannot_assign_another_team(self):
  ctx={'specialist_instructions':SEEDS}
  d=o.ContextDecision(needs_clarification=False,questions=[],summary='Known context',requirement_id=None)
  team=o.DepartmentRouting(assignments=[o.DepartmentAssignment(supervisor_id='supervisor-research',task='Discover leads')])
  invalid=o.Routing(assignments=[o.Assignment(agent_id='agent-13',task='Wrong team')])
  with patch.object(o,'structured_answer',side_effect=[(d,'gemini','fixture'),(team,'gemini','fixture'),(invalid,'gemini','fixture')]):
   with self.assertRaises(o.ModelUnavailable):o.orchestrate([],ctx)
 def test_web_signals_do_not_claim_site_wide_audit(self):
  parser=tools.TextParser();parser.feed('<title>Example</title><meta name="viewport" content="width=device-width"><form></form><a href="mailto:sales@example.com">Contact</a><script>hidden</script>')
  self.assertEqual(parser.title,['Example']);self.assertEqual(parser.form_count,1);self.assertTrue(parser.viewport);self.assertNotIn('hidden',parser.parts)
if __name__=='__main__':unittest.main()
