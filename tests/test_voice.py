import os,sys,base64,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.mission import voice as v

class Voice(unittest.TestCase):
 def test_full_language_capabilities(self):
  with patch.dict(os.environ,{'SARVAM_STT_MODEL':'saaras:v4'},clear=False):caps=v.capabilities()
  self.assertEqual(len([x for x in caps['languages'] if x['input']]),23)
  self.assertEqual(len([x for x in caps['languages'] if x['output']]),11)
  self.assertIn('doi-IN',[x['code'] for x in caps['languages']]);self.assertIn('od-IN',[x['code'] for x in caps['languages']])
 def test_not_configured_no_upstream(self):
  with patch.dict(os.environ,{'SARVAM_API_KEY':''}),patch.object(v,'authorize'),patch.object(v,'request_sarvam') as upstream:
   with self.assertRaises(HTTPException) as error:v.transcribe(v.Transcription(content_base64='AA==',mime_type='audio/webm'),None)
   self.assertEqual(error.exception.status_code,503);upstream.assert_not_called()
 def test_detect_and_transcribe_original_language(self):
  with patch.dict(os.environ,{'SARVAM_API_KEY':'fixture'}),patch.object(v,'authorize'),patch.object(v,'request_sarvam',return_value={'transcript':'नमस्ते','language_code':'hi-IN'}) as upstream:
   result=v.transcribe(v.Transcription(content_base64=base64.b64encode(b'x'*200).decode(),mime_type='audio/webm;codecs=opus',language_code='unknown'),None)
   self.assertEqual(result['transcript'],'नमस्ते');self.assertEqual(upstream.call_args.kwargs['data']['mode'],'transcribe')
 def test_unsupported_and_invalid_audio_blocked(self):
  with patch.dict(os.environ,{'SARVAM_API_KEY':'fixture'}),patch.object(v,'authorize'),patch.object(v,'request_sarvam') as upstream:
   for lang,mime,value in [('fr-FR','audio/webm','AA=='),('unknown','text/plain','AA=='),('unknown','audio/webm','bad!')]:
    with self.assertRaises(HTTPException):v.transcribe(v.Transcription(content_base64=value,mime_type=mime,language_code=lang),None)
   upstream.assert_not_called()
 def test_long_reply_chunks_no_truncation(self):
  audio=base64.b64encode(b'RIFFfixture').decode()
  with patch.dict(os.environ,{'SARVAM_API_KEY':'fixture'}),patch.object(v,'authorize'),patch.object(v,'request_sarvam',return_value={'audios':[audio]}) as upstream:
   result=v.synthesize(v.Synthesis(text='a'*4900,language_code='ta-IN'),None)
   self.assertEqual(len(result['audios']),3);self.assertEqual(sum(len(x.kwargs['json']['text']) for x in upstream.call_args_list),4900)
 def test_output_unsupported_is_explicit(self):
  with patch.dict(os.environ,{'SARVAM_API_KEY':'fixture'}),patch.object(v,'authorize'),patch.object(v,'request_sarvam') as upstream:
   with self.assertRaises(HTTPException) as error:v.synthesize(v.Synthesis(text='Hello',language_code='as-IN'),None)
   self.assertEqual(error.exception.status_code,422);upstream.assert_not_called()
if __name__=='__main__':unittest.main()
