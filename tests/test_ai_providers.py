import os,sys,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from langchain_core.messages import AIMessage
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import providers as p
from app.mission.models import Plan
PLAN={'reply':'Reviewed your business context.','draft':None,'opportunities':[],'research':[],'questions':[]}

class Providers(unittest.TestCase):
 def test_order_and_model_identifiers(self):
  self.assertEqual(p.order(),['gemini','openrouter','groq','openai','claude'])
  with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fixture','OPENROUTER_MODEL':'vendor/model:free'}):self.assertTrue(p.configured('openrouter'))
 def test_each_provider_uses_native_schema(self):
  for provider,(_,key,model) in p.PROVIDERS.items():
   fake=MagicMock();fake.bind_tools.return_value.invoke.return_value=AIMessage(content='',tool_calls=[{'name':'submit_result','args':PLAN,'id':'one'}])
   with self.subTest(provider=provider),patch.dict(os.environ,{key:'fixture',model:'fixture-model'}),patch.object(p,'create_model',return_value=fake):
    result,_=p.generate(provider,[{'role':'user','content':'hello'}],{},3)
    self.assertEqual(result.reply,PLAN['reply']);self.assertEqual(fake.bind_tools.call_args.args[0][0]['name'],'submit_result')
 def test_fallback_and_refusal_never_bypassed(self):
  with patch.object(p,'configured',return_value=True),patch.object(p,'generate',side_effect=[TimeoutError(),(Plan.model_validate(PLAN),'fixture')]) as call:
   self.assertEqual(p.answer([], {})[1],'openrouter');self.assertEqual(call.call_count,2)
  with patch.object(p,'configured',return_value=True),patch.object(p,'generate',side_effect=p.ModelRefusal) as call:
   with self.assertRaises(p.ModelRefusal):p.answer([], {})
   self.assertEqual(call.call_count,1)
 def test_native_multiple_calls_rejected_before_execution(self):
  fake=MagicMock();fake.bind_tools.return_value.invoke.return_value=AIMessage(content='',tool_calls=[{'name':'test','args':{},'id':'1'},{'name':'test','args':{},'id':'2'}])
  with patch.object(p,'configured',return_value=True),patch.object(p,'create_model',return_value=fake):
   with self.assertRaises(p.ModelUnavailable):p.invoke_native([],{},'prompt',[{'name':'test','parameters':{}}])
 def test_refusal_metadata(self):
  for reason in ['SAFETY','refusal','content_filter']:
   with self.assertRaises(p.ModelRefusal):p.refused(AIMessage(content='',response_metadata={'finish_reason':reason}))
 def test_missing_keys_no_network(self):
  with patch.object(p,'configured',return_value=False),patch.object(p,'create_model') as factory:
   with self.assertRaises(p.ModelUnavailable):p.answer([],{})
   factory.assert_not_called()
 def test_schema_validation(self):
  fake=MagicMock();fake.bind_tools.return_value.invoke.return_value=AIMessage(content='',tool_calls=[{'name':'submit_result','args':{**PLAN,'unexpected':True},'id':'1'}])
  with patch.object(p,'create_model',return_value=fake):
   with self.assertRaises(ValueError):p.generate('gemini',[],{},3)
if __name__=='__main__':unittest.main()
