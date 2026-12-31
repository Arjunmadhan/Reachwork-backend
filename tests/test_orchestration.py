import sys,unittest,copy
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import orchestration as o
from app.mission.agents import SEEDS
from app.mission.providers import ModelUnavailable
CTX={'business':{'name':'NetZi','offer':'Software services'},'specialist_instructions':SEEDS,'active_requirements':[]}
DECISION=o.ContextDecision(needs_clarification=False,questions=[],summary='Business context is sufficient',requirement_id=None)
CONTRIBUTION=o.Contribution(status='completed',summary='Reviewed supplied evidence',findings=[],missing_information=[])
PLAN=o.Plan(reply='Results based on actual evidence.',draft=None,opportunities=[],research=[],questions=[])

class Orchestration(unittest.TestCase):
 def test_context_and_separate_handoffs(self):
  route=o.Routing(assignments=[o.Assignment(agent_id='agent-1',task='Review evidence'),o.Assignment(agent_id='agent-7',task='Validate contacts')])
  with patch.object(o,'structured_answer',side_effect=[(DECISION,'gemini','fixture'),(o.DepartmentRouting(assignments=[o.DepartmentAssignment(supervisor_id='supervisor-research',task='Research')]),'gemini','fixture'),(route,'gemini','fixture'),(CONTRIBUTION,'gemini','fixture'),(CONTRIBUTION,'gemini','fixture'),(PLAN,'gemini','fixture')]) as call:
   result,_,_,trace=o.orchestrate([{'role':'user','content':'Find clients'}],CTX)
  self.assertEqual(call.call_count,6);self.assertEqual(call.call_args_list[4].args[1]['previous_specialist_outputs'][0]['name'],'Lens');self.assertEqual(len(trace),5);self.assertEqual(result.reply,PLAN.reply)
 def test_clarification_stops_before_routing_tools(self):
  question=o.ContextDecision(needs_clarification=True,questions=['Which of your saved business goals should I use?'],summary='Two conflicting requirements',requirement_id=None);checkpoints=[]
  with patch.object(o,'structured_answer',return_value=(question,'gemini','fixture')) as call,patch.object(o,'invoke_native') as native:
   result,*_=o.orchestrate([{'role':'user','content':'Find clients'}],CTX,save_checkpoint=lambda s:checkpoints.append(copy.deepcopy(s)))
  self.assertEqual(len(result.questions),1);self.assertEqual(call.call_count,1);native.assert_not_called();self.assertTrue(checkpoints[-1]['waiting_input'])
 def test_unknown_agent_rejected(self):
  route=o.Routing(assignments=[o.Assignment(agent_id='invented',task='Research')])
  with patch.object(o,'structured_answer',side_effect=[(DECISION,'gemini','fixture'),(o.DepartmentRouting(assignments=[o.DepartmentAssignment(supervisor_id='supervisor-research',task='Research')]),'gemini','fixture'),(route,'gemini','fixture')]):
   with self.assertRaises(ModelUnavailable):o.orchestrate([],CTX)
 def test_all_24_usable_registry_and_seeds(self):
  self.assertEqual(len(SEEDS),24)
  for agent in SEEDS:
   self.assertGreater(len(agent['system_prompt']),2200);self.assertLessEqual(len(agent['system_prompt']),6000);self.assertGreater(len(agent['knowledge']),2000)
   with patch.object(o.tools,'live_account',return_value={'role':'Admin','permissions':[]}):
    wrappers=o.wrapped_tools(agent['id'],{'user_id':'fixture','workspace_id':'fixture'})
   self.assertIn('get_business_profile',wrappers);self.assertIn('search_knowledge',wrappers)
 def test_resume_does_not_repeat_completed_specialist(self):
  route=o.Routing(assignments=[o.Assignment(agent_id='agent-1',task='Research'),o.Assignment(agent_id='agent-7',task='Validate')]);saved={}
  def save(state):saved.clear();saved.update(copy.deepcopy(state))
  with patch.object(o,'structured_answer',side_effect=[(DECISION,'gemini','fixture'),(o.DepartmentRouting(assignments=[o.DepartmentAssignment(supervisor_id='supervisor-research',task='Research')]),'gemini','fixture'),(route,'gemini','fixture'),(CONTRIBUTION,'gemini','fixture'),ModelUnavailable('fixture failure')]):
   with self.assertRaises(ModelUnavailable):o.orchestrate([],CTX,save_checkpoint=save)
  with patch.object(o,'structured_answer',side_effect=[(CONTRIBUTION,'gemini','fixture'),(PLAN,'gemini','fixture')]) as call:
   o.orchestrate([],CTX,checkpoint=saved)
  self.assertEqual(call.call_count,2)
 def test_bound_tools_recheck_identity(self):
  with patch.object(o.tools,'live_account',return_value={'role':'Staff','permissions':['discover_leads']}):bound=o.wrapped_tools('agent-1',{'user_id':'fixture','workspace_id':'one'})
  self.assertNotIn('create_outreach_draft',bound)
  with patch.object(o.tools,'live_account',return_value={'role':'Staff','permissions':[]}):
   with self.assertRaises(o.tools.ToolError):bound['list_customer_requirements'].invoke({})
 def test_native_tool_checkpoint_and_safe_resume(self):
  route=o.Routing(assignments=[o.Assignment(agent_id='agent-1',task='Review business')]);saved={};calls=[]
  class Tool:
   def invoke(self,args):calls.append(args);return {'name':'NetZi'}
  # Use real wrapper schema but intercept its execute service.
  sequence=[({'name':'get_business_profile','args':{},'id':'one'},'gemini','fixture'),ModelUnavailable('interrupted')]
  def save(s):saved.clear();saved.update(copy.deepcopy(s))
  with patch.object(o.tools,'live_account',return_value={'role':'Admin','permissions':[]}),patch.object(o.tools,'execute',return_value={'name':'NetZi'}) as execute,patch.object(o,'structured_answer',side_effect=[(DECISION,'gemini','fixture'),(o.DepartmentRouting(assignments=[o.DepartmentAssignment(supervisor_id='supervisor-research',task='Research')]),'gemini','fixture'),(route,'gemini','fixture')]),patch.object(o,'invoke_native',side_effect=sequence):
   with self.assertRaises(ModelUnavailable):o.orchestrate([],CTX,execution={'user_id':'u','workspace_id':'w'},save_checkpoint=save)
   self.assertEqual(execute.call_count,1)
  with patch.object(o.tools,'live_account',return_value={'role':'Admin','permissions':[]}),patch.object(o.tools,'execute') as execute,patch.object(o,'structured_answer',return_value=(PLAN,'gemini','fixture')),patch.object(o,'invoke_native',return_value=({'name':'finish_contribution','args':CONTRIBUTION.model_dump(),'id':'two'},'gemini','fixture')):
   o.orchestrate([],CTX,execution={'user_id':'u','workspace_id':'w'},checkpoint=saved)
   execute.assert_not_called()
if __name__=='__main__':unittest.main()
