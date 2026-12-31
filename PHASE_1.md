# ReachWork — Phase 1 implementation

Phase 1 provides the shared AI execution foundation. Phases 2–5 (full opportunity scoring, incoming conversations, WhatsApp execution, autonomous campaigns and production analytics) are separate work.

## Runtime

Both Mission Studio and the floating companion submit to `/execution/runs`. The authenticated backend loads the current workspace business profile, selected and active requirements, recent conversation history, prior proposal, approved agent configuration, relevant KB passages, available integrations and account permissions.

LangGraph nodes: `resolve → route → specialist(s) → finalize`. If essential business context is missing, `resolve` returns a persisted question before research or action tools execute. The run becomes `waiting_input`. The next message uses the same durable conversation; it creates a new run and retains prior questions/answers. Saved information must not be requested again unnecessarily. Broad targeting does not automatically require a city or budget.

Atlas coordinates the fixed 24-agent registry. Relevant specialists are assigned automatically, up to 12 per task. Each specialist receives its configured instructions, reference KB, task and earlier specialist outputs. All AI runtime entry points use this registry; the app-guide FAQ itself is deterministic documentation, not a model.

## Native tools and models

LangChain adapters: ChatGoogleGenerativeAI, ChatOpenRouter, ChatGroq, ChatOpenAI and ChatAnthropic. Fixed fallback order: Gemini → OpenRouter → Groq → OpenAI → Claude. Only providers with both key and model configured are attempted. Model availability is configuration status, not a successful live verification. Use a model supporting native tool calling. Native calls and structured outputs are validated; refusals are not retried through another provider.

The existing 25 internal tools are exposed as LangChain StructuredTools with typed schemas. Tool authorization captures trusted identity outside model arguments and rechecks current workspace membership, permissions and specialist allowlists on execution. Model fallback never executes tools. Multiple tool calls in one response are rejected before execution. The model asks one tool at a time and receives native tool-result messages. Tool limits bound the loop.

## Persistence and safety

The existing PostgreSQL worker remains the durable execution owner. LangGraph node and specialist-step state is saved into `mission_runs.checkpoint`; there is no separate in-memory-only checkpoint store. Decisions are persisted before tool execution, completed steps are reused on resume, and existing proposal idempotency keys prevent duplicate proposals after an interrupted step. Cancellation and current permissions are checked at boundaries. Unknown outbound outcomes are never blindly retried. Email/meeting execution still requires explicit authorized approval in Phase 1; autonomous/hybrid modes arrive in Phase 3.

Tenant/user-scoped chat history is stored in PostgreSQL. Studio and companion synchronize active conversation/run identifiers in the current browser session; identifiers confer no access, and all reads are authorized server-side. Requirement changes retain explicit review/save and optimistic version checks. No actual .env secrets are modified by this implementation.

The 24 default prompts/KBs were expanded with execution contracts, role responsibilities, evidence handling, clarification, multilingual behavior and structured handoff rules. Existing workspace overrides are preserved. KB retrieval is bounded lexical passage retrieval in Phase 1; vector retrieval remains Phase 5. No customer training or self-modification of policies occurs.

## Sarvam voice

Authenticated `/voice/status`, `/voice/transcribe` and `/voice/synthesize` endpoints. Server-only API key. Browser MediaRecorder captures short turns (up to 25 seconds); REST transcription writes editable text, and the user chooses when to send it. This is turn-based voice, not a continuous full-duplex streaming connection. Microphone tracks are stopped after recording, on cancel, hiding and unmount. Pending results are ignored after cancellation. Audio is not saved to the database. Playback of the latest assistant reply is optional, user-triggered and stoppable. Long replies are split into valid request-sized chunks without silently dropping text. No browser SpeechRecognition fallback silently sends speech to another vendor.

Current language catalog: saaras:v4 input supports auto detection plus English, Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali, Punjabi, Odia, Assamese, Urdu, Nepali, Konkani, Kashmiri, Sindhi, Sanskrit, Santali, Manipuri, Bodo, Maithili and Dogri. Spoken output supports English, Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali, Punjabi and Odia. Input and output selectors are separate; output is not silently translated. These are Sarvam-supported languages, not every language worldwide. Provider model changes may require a catalog update. The legacy v3 input model exposes only its supported 11-language subset.

Configure in the existing backend `.env` using `.env.example`: SARVAM_API_KEY; defaults SARVAM_STT_MODEL=saaras:v4, SARVAM_TTS_MODEL=bulbul:v4-flash, SARVAM_TTS_SPEAKER=shubh_enhi_ads. Existing model key/model fields are retained; OpenRouter and Groq fields were added. Sarvam-105b is a separate text model, not STT/TTS, and is not inserted into the requested five-provider fallback chain.

## Verification and local use

Install `pip install -r requirements.txt` in the backend virtual environment, then restart backend and frontend. Database initialization retains existing schemas and records. No new destructive migration is required for Phase 1.

Tests: `python tests/test_ai_providers.py`, `python tests/test_orchestration.py`, `python tests/test_voice.py`, `python tests/test_execution_flow.py`. Execution fixtures create isolated workspaces and a distinct queue, patch model and Google adapters, then remove only their own fixture data. Model/voice live end-to-end verification is intentionally deferred until explicitly requested. Frontend: `npx tsc --noEmit --incremental false`; the responsive browser fixture intercepts API calls and supplies a fake microphone.

Acceptance: request missing essential targeting → question without tool execution; reply → context retained; known context → automatic specialist delegation; forbidden tool → blocked; restart/resume → saved results reused; voice → editable transcript without submitting or approving; missing keys → clear unavailable status rather than fake success.
