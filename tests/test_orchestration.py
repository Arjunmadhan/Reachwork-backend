from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import orchestration as o
from app.mission.agents import SEEDS
from app.mission.providers import ModelUnavailable, schema

class Tests(unittest.TestCase):
 def test_separate_calls_and_context_handoff(self):
  router=o.Routing(assignments=[o.Assignment(agent_id='agent-1',task='Review evidence'),o.Assignment(agent_id='agent-7',task='Check contact gaps')])
  first=o.Contribution(status='blocked',summary='Research tool is unavailable',findings=[],missing_information=[])
  second=o.Contribution(status='needs_information',summary='No verified contacts supplied',findings=[],missing_information=[])
  plan=o.Plan(reply='We need connected research to find real clients.',draft=None,opportunities=[],research=[],questions=[])
  with patch.object(o,'structured_answer',side_effect=[(router,'gemini','test'),(first,'gemini','test'),(second,'gemini','test'),(plan,'gemini','test')]) as call:
   result,_,_,trace=o.orchestrate([{'role':'user','content':'Find customers'}],{'business':{'name':'Test'},'specialist_instructions':SEEDS})
  self.assertEqual(call.call_count,4)
  self.assertEqual(call.call_args_list[2].args[1]['previous_specialist_outputs'][0]['name'],'Lens')
  self.assertEqual([x['name'] for x in trace],['Atlas','Lens','Verify','Atlas'])
  self.assertEqual(trace[1]['status'],'blocked')
  self.assertEqual(result.reply,plan.reply)
 def test_bad_assignment_rejected(self):
  router=o.Routing(assignments=[o.Assignment(agent_id='unknown',task='Do something')])
  with patch.object(o,'structured_answer',return_value=(router,'gemini','test')):
   with self.assertRaises(ModelUnavailable):o.orchestrate([],{'specialist_instructions':SEEDS})
 def test_all_seeds_and_schemas(self):
  self.assertEqual(len(SEEDS),24)
  for agent in SEEDS:
   self.assertGreater(len(agent['system_prompt']),1000)
   self.assertGreater(len(agent['knowledge']),1000)
  self.assertIn('assignments',schema(o.Routing)['properties'])

unittest.main()
