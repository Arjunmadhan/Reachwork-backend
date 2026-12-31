"""Authenticated Sarvam speech endpoints. Audio is never persisted or logged."""
import base64
import binascii
import os
import httpx
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.database import connect
from .routes import mission_account, charge_request

router = APIRouter(prefix='/voice')
LANGUAGES = [('en-IN','English'),('hi-IN','Hindi'),('ta-IN','Tamil'),('te-IN','Telugu'),('kn-IN','Kannada'),('ml-IN','Malayalam'),('mr-IN','Marathi'),('gu-IN','Gujarati'),('bn-IN','Bengali'),('pa-IN','Punjabi'),('od-IN','Odia'),('as-IN','Assamese'),('ur-IN','Urdu'),('ne-IN','Nepali'),('kok-IN','Konkani'),('ks-IN','Kashmiri'),('sd-IN','Sindhi'),('sa-IN','Sanskrit'),('sat-IN','Santali'),('mni-IN','Manipuri'),('brx-IN','Bodo'),('mai-IN','Maithili'),('doi-IN','Dogri')]
TTS = {code for code, _ in LANGUAGES[:11]}
MIMES = {'audio/webm':'webm','audio/ogg':'ogg','audio/mp4':'m4a','audio/wav':'wav','audio/mpeg':'mp3'}

def authorize(request, charge=False):
    with connect() as connection: account = mission_account(connection, request)
    if charge: charge_request(account)
    return account

def key():
    value = os.getenv('SARVAM_API_KEY','').strip()
    if not value: raise HTTPException(503, 'Voice is not configured yet. You can continue typing.')
    return value

def capabilities():
    stt = os.getenv('SARVAM_STT_MODEL','saaras:v4')
    # v3 supported only the 11-language set; v4 supports all 23.
    return {'configured':bool(os.getenv('SARVAM_API_KEY','').strip()), 'stt_model':stt,
            'tts_model':os.getenv('SARVAM_TTS_MODEL','bulbul:v4-flash'), 'max_recording_seconds':25,
            'languages':[{'code':code,'label':label,'input':stt=='saaras:v4' or code in TTS,'output':code in TTS} for code,label in LANGUAGES],
            'auto_detect':True, 'mode':'review_before_send'}

@router.get('/status')
def status(request:Request):
    authorize(request); return capabilities()

class Input(BaseModel): model_config=ConfigDict(extra='forbid')
class Transcription(Input):
    content_base64:str=Field(min_length=1,max_length=4_000_000)
    mime_type:str=Field(max_length=100)
    language_code:str=Field(default='unknown',max_length=20)
class Synthesis(Input):
    text:str=Field(min_length=1,max_length=5000)
    language_code:str=Field(max_length=20)

def request_sarvam(path, **kwargs):
    try:
        # No automatic retries of billable requests; no arbitrary upstream URLs.
        with httpx.Client(timeout=40, follow_redirects=False) as client:
            response = client.post('https://api.sarvam.ai/'+path, headers={'api-subscription-key':key()}, **kwargs)
            if response.status_code == 429: raise HTTPException(429,'Voice service is busy. Try again shortly.')
            if response.status_code not in (200,201): raise HTTPException(502,'Voice service could not process this request. Check language/audio or try typing.')
            if len(response.content)>12_000_000: raise ValueError('Oversized voice response')
            return response.json()
    except HTTPException: raise
    except (httpx.HTTPError, ValueError, KeyError): raise HTTPException(502,'Voice service is unavailable. You can continue typing.')

@router.post('/transcribe')
def transcribe(data:Transcription, request:Request):
    authorize(request, True); key()
    supported = {item['code'] for item in capabilities()['languages'] if item['input']}
    if data.language_code not in supported|{'unknown'}: raise HTTPException(422,'This speech language is not supported by the configured model.')
    mime = data.mime_type.split(';')[0]
    if mime not in MIMES: raise HTTPException(422,'Unsupported audio format.')
    try: content=base64.b64decode(data.content_base64,validate=True)
    except (ValueError,binascii.Error): raise HTTPException(422,'Invalid audio data.')
    if not 100 <= len(content) <= 3_000_000: raise HTTPException(413,'Record a short voice message under 25 seconds.')
    response=request_sarvam('speech-to-text', files={'file':('recording.'+MIMES[mime],content,mime)}, data={'model':capabilities()['stt_model'],'mode':'transcribe','language_code':data.language_code})
    transcript=response.get('transcript')
    if not isinstance(transcript,str) or not transcript.strip(): raise HTTPException(422,'No speech was detected. Please try again.')
    return {'transcript':transcript[:3000], 'language_code':response.get('language_code',data.language_code), 'truncated':len(transcript)>3000}

@router.post('/synthesize')
def synthesize(data:Synthesis, request:Request):
    authorize(request, True); key()
    if data.language_code not in TTS: raise HTTPException(422,'Spoken replies are unavailable for this language. Text chat and supported speech input remain available.')
    if not data.text.strip(): raise HTTPException(422,'There is no text to read.')
    model=capabilities()['tts_model']; audios=[]
    speaker=os.getenv('SARVAM_TTS_SPEAKER','shubh_enhi_ads' if model=='bulbul:v4-flash' else 'shubh').strip()
    # Preserve the complete reply while respecting Sarvam's per-request limit.
    text=data.text.strip()
    for start in range(0,len(text),2400):
        response=request_sarvam('text-to-speech',json={'text':text[start:start+2400], 'language_code':data.language_code, 'model':model, 'speaker':speaker,'output_audio_codec':'wav','speech_sample_rate':22050})
        chunks=response.get('audios')
        if not isinstance(chunks,list) or not chunks or any(not isinstance(v,str) for v in chunks): raise HTTPException(502,'Voice service returned no playable audio.')
        try:
            if any(len(base64.b64decode(v,validate=True))>8_000_000 for v in chunks): raise ValueError()
        except (ValueError,binascii.Error): raise HTTPException(502,'Voice service returned invalid audio.')
        audios.extend(chunks)
    return {'audios':audios,'mime_type':'audio/wav','language_code':data.language_code}
