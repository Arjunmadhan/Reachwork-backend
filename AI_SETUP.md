# Current execution implementation

See [EXECUTION.md](EXECUTION.md) for the current background agent/tool workflow and Google setup. The original planning-layer notes below describe the earlier stage.

# Mission Studio AI setup

Mission Studio now has a persistent conversational requirement planner. Gemini is the default; OpenAI and Claude are supported fallback providers. This is the planning layer, not a live discovery or sending integration.

## Configure the backend

Add these server-only values to `backend/.env`, then restart your running backend. Use a currently available model ID from each provider account. At least one enabled provider needs both its key and model ID. Keys are never entered in the UI or sent to the frontend.

```dotenv
AI_PROVIDER=gemini
AI_FALLBACK_PROVIDERS=openai,claude

GEMINI_API_KEY=
GEMINI_MODEL=

OPENAI_API_KEY=
OPENAI_MODEL=

ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=
```

Only Gemini is needed to start. Leave unused provider keys/models blank. To disable fallback entirely, set `AI_FALLBACK_PROVIDERS=`. To change the primary provider, set `AI_PROVIDER` to `gemini`, `openai` or `claude`.

Configured fallbacks receive the same business context and conversation when a provider times out, returns an API error or produces an invalid/incomplete structured response. A provider refusal stops the request instead of trying another provider. The UI identifies the provider/model that replied. Configuration status means values exist, not that a paid API request has already verified their validity.

Business context includes saved services, target regions, business rules, the selected customer requirement and the latest proposal. Business phone/email are deliberately omitted from the model context. Up to 16 recent messages accompany the proposal. Chats belong to the signed-in user within their workspace and persist in PostgreSQL. AI requests are limited to 30 per user per 15 minutes and 50 replies per conversation. Set provider-side spend limits for deployment.

## Try the workflow

1. Save the business profile with the services you actually offer.
2. Open Mission Studio → Plan with AI. Optionally select an active saved requirement first.
3. Describe the goal and target customers. Continue the conversation to refine it; the right-hand plan updates after each successful reply.
4. Review the suggested source, service hypotheses and evidence to check. These are proposals, not verified customer leads.
5. Admins and members with `manage_requirements` can save a new Draft or explicitly update a linked requirement. Updates retain the existing status, channel, approval rule and contact limit. Concurrent edits are rejected rather than overwritten.
6. Open Customer requirements to review/activate the saved Draft. Saving does not search or send messages.

Existing sample discovery remains in an explicitly labeled **Sample discovery** tab. It is independent of the AI planning results.

## Google execution integration remains to implement

Gmail, Calendar/Meet and Maps/Places are not connected in this change. The Tools screen reports that status accurately; it no longer pretends that clicking a preview button connected an account.

The next implementation needs Google Cloud OAuth credentials and consent configuration for Gmail/Calendar, plus Maps Platform/Places API configuration and billing. A Google login alone does not enable all of these APIs. No Google tokens are requested or stored yet. No messages, ads or meeting invites are sent by the planner. Contact eligibility, approved recipients/content, calendar ownership and granted team permissions must be enforced by the execution layer, not model text.

## Implementation

- `app/mission/models.py`: typed plan/chat inputs, server validation.
- `app/mission/providers.py`: Gemini GenerateContent, OpenAI Responses, Claude Messages adapters; bounded timeout, structured output, configured fallback, sanitized failures.
- `app/mission/system.txt`: industry-neutral requirement planning and evidence rules.
- `app/mission/routes.py`: authenticated user/workspace-scoped history and explicit save/apply endpoints.
- `db/003_mission_chat.sql`: persistent chats and request usage windows.
- `features/workspace/mission-chat.tsx` and `styles/mission-chat.css`: responsive chat/proposal workspace.

Provider API keys, access tokens and raw upstream error bodies are not returned in API responses or logged. Existing HttpOnly JWT session and same-origin proxy protections also apply to mission routes.

## Provider references

- [Gemini GenerateContent](https://ai.google.dev/api/generate-content)
- [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output)
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [Claude structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- [Google Places setup](https://developers.google.com/maps/documentation/places/web-service/get-api-key)
