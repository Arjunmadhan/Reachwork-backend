# ReachWork Phase 2

## Implemented

- Five main supervisor configurations above the original 24 specialists. Fixed membership covers every specialist exactly once: Business & Knowledge (5), Discovery & Opportunities (6), Communication (6), Follow-ups & Meetings (3), Governance & Performance (4). Workspace instruction/KB overrides are versioned and preserved. Users do not select agents in chat.
- Two-level LangGraph routing: context resolution → relevant supervisor selection → each supervisor's validated specialist plan → sequential native tool execution with structured handoffs → consolidated answer. Existing PostgreSQL checkpoints, cancellation, permissions, approval and uncertain-send protections are retained. Old saved specialist-routing checkpoints can finish without being silently rerouted.
- Source evidence captured from connected web/Maps tools and public HTTPS page fetching. Source identifiers originate in backend tool results, not a model-generated citation. Search-generated summaries are explicitly unverified and cannot support qualification observations until verified through another source.
- Persisted candidate leads with exact source passages, contact/name validation, repeated-source deduplication and strong-contact duplicate checks. Uploaded document contacts can be persisted through a typed tool when name and contact occur in the same exact source passage. Uploading a contact does not qualify it or grant consent.
- Website inspection reports fetched page text, title, viewport-meta and form-count signals. These are single-page observations, not a measured speed, whole-site mobile, SEO or accessibility audit. Existing professional websites can still support relevant, explicitly inferred service opportunities.
- Stored qualification report: opportunities, exact supporting quotes, offered-service references, criterion assessments, deterministic score, evidence coverage rubric and recommended next action. The model supplies assessments; backend code validates references and computes the score. Evidence cannot be borrowed from another tenant or an unrelated unattached record.
- Qualified status requires an active requirement, evidence coverage at least 60, score at least 65, service/audience match, no unchecked exclusion, matching location when required, a sourced valid contact and at least one supported opportunity. Unknown criteria remain unknown. Scores prioritize investigation, not purchase probability or guaranteed returns. Source-type evidence rubric: fetched website 100, listing 80, document 75, search snippet 40. Service/audience/location/opportunity/contact/evidence score weights: 25/20/10/25/10/10; unspecified location is removed from the denominator.
- Qualification freshness tracks business, requirement and lead content versions. Newly attached evidence or changed content invalidates a prior report. Identical repeated discovery does not invalidate it. Stage-only changes use optimistic versions without invalidating the content report. Unqualified/stale saved prospects are blocked at email draft creation and again before approved email execution.
- Real `/workspace/discovery` and `/workspace/pipeline` pages: saved records, source library, opportunity reports, current qualification status, filters, research launch via the same mission runtime, stage updates and audit history. No sample companies are injected. Up to 300 most recently updated prospects are shown and this limit is visible.
- Supervisor cards and instruction/KB editors on AI Agents, with permission checks and optimistic version conflicts.
- Cinematic sign-in/signup layout with animated aurora/orb, responsive forms and reduced-motion support. Existing admin-only registration, email-based role detection, password confirmation/visibility, validation and authentication behavior are retained.
- Floating companion now has an animated orbital visual. Studio and companion use a matching full-width composer. Language selectors were removed from both composers; speech input auto-detects by default. Optional browser-local preferences live in AI Settings. Unsupported spoken output is reported, not silently translated or passed to a different provider.

## API and storage

New authenticated routes: GET `/leads`, GET `/leads/{id}`, PATCH `/leads/{id}/stage`, GET `/agents/hierarchy`, PUT `/agents/supervisors/{id}`. Frontend proxy allowlists include these paths, same-origin checks and refreshed-session handling. Reading leads requires discovery or pipeline access; manual stage updates require pipeline access; instruction editing requires agent-management permission.

Migration `db/006_discovery.sql` adds evidence, lead/evidence associations, qualification and stage-history tables and lead content/version fields. It is additive and is applied by the existing initialization mechanism on backend startup. Existing user data and custom agent settings are retained. No new keys were added to actual `.env` and no new Python dependency is required beyond Phase 1.

## Verification

- Provider adapter, hierarchy/checkpoint, evidence/qualification and voice unit tests use mocked responses.
- The isolated database worker fixture checks real local persistence, source and candidate idempotency, uploaded-contact provenance, qualification/pipeline freshness, stage concurrency, cross-tenant access, supervisor settings and existing approval/auth flows. Model, Google and voice traffic are mocked; fixture workspaces/queues are isolated and removed afterward.
- TypeScript no-emit check.
- Browser fixture: 34 routes × five viewport sizes = 170 bounds checks, plus mobile drawer/title/chat behavior, supervisor cards, lead details/evidence, voice draft safety, signup mismatch validation and password visibility. API calls and microphone are intercepted; screenshots reviewed at desktop and mobile sizes.
- No live end-to-end provider, search, voice or customer-message verification was performed. Those checks remain deferred until the owner explicitly requests them and configures the necessary services.

## How to review

Restart the backend so the additive migration and new routes load, and keep the frontend dev server running. Open AI Agents to inspect the five teams, Discovery to submit a business goal, and Pipeline to inspect saved records. Existing active requirements and business details are used. With missing keys, genuine research remains unavailable; results are never simulated in the product.

## Remaining roadmap

Phase 3: dedicated WhatsApp/Telegram/Gmail Channels screens, template selection, official connection verification, incoming conversations, eligibility/consent handling and configured outreach operating modes.

Phase 4: campaigns, follow-ups, meeting negotiation and optional owner-only phone approval reminders after the owner's configured delay (for example five or ten minutes), bounded retries/calling hours, authenticated exact-action confirmation and requirement-change review. Customers do not receive these reminder calls.

Phase 5: production analytics, costs, vector retrieval, monitoring, reliability/security acceptance, retention, deployment and explicitly authorized live verification.
