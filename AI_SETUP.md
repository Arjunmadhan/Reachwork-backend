# ReachWork AI setup — Phase 1

See [PHASE_1.md](PHASE_1.md) for architecture, supported voice languages and verification limits.

Use the existing `.env.example` as the only environment template. Keep secrets in backend `.env`, never frontend variables or chat. Existing values are preserved.

Provider priority is Gemini → OpenRouter → Groq → OpenAI → Claude. Set both API key and a native-tool-capable model identifier to enable a provider; leave either blank to skip it. Old AI_PROVIDER and AI_FALLBACK_PROVIDERS settings are deprecated in Phase 1: this product uses the requested fixed order.

| Provider | Key | Model |
|---|---|---|
| Gemini | GEMINI_API_KEY | GEMINI_MODEL |
| OpenRouter | OPENROUTER_API_KEY | OPENROUTER_MODEL |
| Groq | GROQ_API_KEY | GROQ_MODEL |
| OpenAI | OPENAI_API_KEY | OPENAI_MODEL |
| Claude | ANTHROPIC_API_KEY | ANTHROPIC_MODEL |

Sarvam voice: SARVAM_API_KEY. Defaults: SARVAM_STT_MODEL=saaras:v4, SARVAM_TTS_MODEL=bulbul:v4-flash, SARVAM_TTS_SPEAKER=shubh_enhi_ads. All documented input languages and the smaller output-language set are available in the voice selectors. Read the language support details in PHASE_1.md before changing models. Sarvam-105b is a text model, not a replacement for STT/TTS.

Install backend dependencies and restart services:

```powershell
cd C:\ReachWork\backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
cd C:\ReachWork\frontend
npm run dev
```

Tools & data shows configuration status. Configured does not mean a live API request was verified. Missing keys produce clear unavailable status. Voice input uses a user-triggered microphone recording, then returns editable text; it does not auto-submit or approve actions. Spoken replies are optional. Audio is not stored in ReachWork's database.

Manual checks after configuring keys (only when live testing is explicitly requested): missing-context clarification, known-context task routing, permitted-tool execution, failed-provider fallback, transcript review, playback/cancel, permission revocation and approval boundaries. Never use a real client recipient for a development fixture.

Mocked tests do not need provider keys. They isolate database workspaces and worker queues and patch model/external adapters. Do not remove fixture queue isolation.
