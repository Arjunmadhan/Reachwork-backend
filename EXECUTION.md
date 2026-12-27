# Reachwork mission execution

## Implemented workflow

Mission Studio now submits a durable run instead of holding a request open while agents work. The authenticated backend stores it in PostgreSQL. A background worker claims work with `FOR UPDATE SKIP LOCKED`, keeps a renewable lease and saves checkpoints after routing, tool results, specialist handoffs and the final response. Completed specialists are not rerun when a failed mission resumes. Cancellation is checked between model and tool calls. An already executing external request cannot be recalled.

All 24 seeded specialists are eligible. Atlas automatically selects up to six distinct useful roles for a turn. Each specialist has its own model/tool loop, saved instructions and reference knowledge. The loop has a bounded tool-call budget. Users never need to choose agents, APIs or models. The backend controls each specialist's tool permissions independently of its prompt.

The worker and checkpoint engine are implemented in Python and PostgreSQL. This implementation does not use LangGraph or Redis. It runs with the FastAPI service; a separate queue service is not required. Long missions and external approvals survive browser refresh. PostgreSQL leases allow recovery after a process stops. Failed model calls retain prior checkpoints for manual resume; abandoned workers are recovered with a bounded retry count.

## Tools

The registry in `app/mission/tools.py` exposes 25 typed tools:

- Business profile, requirement list/detail and agent configuration retrieval.
- KB passage search across saved specialist knowledge and uploaded documents.
- Document listing/text reading, contact extraction, normalization and deduplication.
- Existing contact/lead search, lead storage, qualification context and pipeline updates.
- Google Maps/Places search, Google Search grounding (or eligible Custom Search) and public HTTPS page reading.
- Individual/batch email draft/action preparation, meeting proposal, calendar availability, policy inspection, approval status and progress events.

KB retrieval currently uses lexical passage ranking, not vector embeddings. Reference playbooks are guidance, not invented company facts. Actual business information must be supplied by the owner. Uploads support UTF-8 TXT/CSV/MD, text PDFs, DOCX and XLSX, up to 5 MB and 500,000 extracted characters. Scanned PDFs, legacy DOC/XLS and OCR are not supported. Only normalized extracted text is stored in the document table; it is workspace scoped.

Public page reading only permits HTTPS, resolves and rejects non-public addresses, pins the validated destination for the TLS connection, limits response size and does not follow redirects. Tool results and public content cannot authorize actions. Phone/email validation checks formatting, not deliverability, ownership or consent.

## Google setup

Use the existing `backend/.env` and `.env.example`. No additional env example is needed. Add:

```dotenv
FRONTEND_URL=http://localhost:3000
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:3000/api/accounts/google/callback
GOOGLE_TOKEN_ENCRYPTION_KEY=
GOOGLE_MAPS_API_KEY=
GOOGLE_SEARCH_API_KEY=
GOOGLE_SEARCH_ENGINE_ID=
```

An encryption key was generated in the actual `.env` when the field was absent. Keep it stable and secret; changing it makes existing Google token records unreadable. The example leaves it blank.

Create a Google OAuth Web Application client, configure its consent screen/test users, enable Gmail and Calendar APIs and register the exact redirect URI. The Admin then clicks **Tools → Connect Google**. OAuth state is single-use, user/workspace bound and expires after ten minutes. PKCE is used. Refresh/access tokens are Fernet-encrypted in PostgreSQL, and access tokens are refreshed server-side. The shared business Google connection is workspace scoped and Admin managed. Granted scopes determine available operations.

Maps uses a separately restricted Places API key with the relevant API/billing enabled. Web search uses Google Search grounding with the configured Gemini key/model when Custom Search is not configured. An eligible Custom Search account/key and search engine ID can also be used; availability is subject to provider account requirements. Public webpage reading itself does not require a search key. Configuration status means values exist, not successful live verification.

## Outbound approvals and uncertainty

Agents cannot directly send email or create meetings. They create exact, immutable recipient/content proposals. Inbox lists these and their results. An authorized member must approve each proposal. The worker rechecks the initiating user's permissions, approver permissions, current requirement status/channel/contact limit and cancellation before execution. Draft-only requirements cannot be approved through this flow. This release always requires explicit review, even if an older saved requirement says auto-run.

Calendar actions check primary-calendar availability and use a stable event ID to avoid creating duplicate meetings. Email is marked executing before the external call. If its result is uncertain or the process stops before confirmation, it becomes `unknown`; the worker does not resend automatically. Review the connected mailbox/calendar before taking another action.

## API and UI

- `/api/execution/runs`: submit/list missions.
- `/api/execution/runs/{id}`: owner-scoped progress.
- `/api/execution/runs/{id}/cancel` and `/retry`: cancel/resume.
- `/api/execution/documents`: upload/list supported customer files.
- `/api/execution/actions`: workspace approval inbox.
- `/api/execution/actions/{id}/approve` and `/reject`: authorized review.
- `/api/google/status`, `/connect`, `/callback`, `/disconnect`: Google lifecycle.

The Next.js same-origin account proxy exposes these routes and refreshes expired access sessions for API requests. Mission Studio polls durable progress, restores recent runs and offers document uploads. Inbox displays actual execution proposals separately from the older sample cards. Existing sample discovery and sample campaign/advertising screens remain previews; they are not live integrations. WhatsApp, Telegram, calling, ad monitoring and mailbox reply ingestion are not connected in this release.

## Verification

Live end-to-end verification is deferred until the owner requests it. Use isolated fake model/Google adapters and a dedicated `REACHWORK_QUEUE_NAME` for offline tests. Never put fixture jobs into the normal `main` worker queue. Model HTTP must be explicitly blocked in fixture workers. Do not interpret mocked success as live-provider verification.

References: [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [Gmail send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send), [Calendar insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert), [Calendar free/busy](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query), [Places text search](https://developers.google.com/maps/documentation/places/web-service/text-search).


### Reproducible offline checks

From `backend`, with the virtual environment active:

```powershell
python tests/test_ai_providers.py
python tests/test_orchestration.py
python tests/test_execution_flow.py
```

The execution-flow test uses isolated temporary accounts and a dedicated test queue. Model HTTP is blocked; Google responses are fake. It needs the configured local PostgreSQL database, creates test records and removes only the accounts it created. It does not validate live provider behaviour or make real sends/bookings.
