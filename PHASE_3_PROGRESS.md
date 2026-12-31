# Phase 3 — implementation started: verified channels and manual review

This is the first working Phase 3 increment, not a claim that the entire phase or production integration verification is complete.

## Delivered

- Separate Channels overview, WhatsApp, Telegram and Gmail setup pages. WhatsApp templates, Contacts & permissions and Prepare outreach each have a separate focused page. Messaging links moved from Tools & data to Channels.
- Admin-managed credential verification through fixed official provider endpoints; encrypted server-side secrets. A phone identifier alone is not treated as a connection. Telegram verifies getMe and registers its secret-protected webhook when a public HTTPS callback is configured. WhatsApp verifies the phone belongs to the supplied business account and exposes an admin-only callback/token for Meta verification. Meta field/account subscription must also be configured externally; callback verification is not end-to-end message-delivery proof.
- Signed WhatsApp webhooks and Telegram secret verification, tenant binding, bounded request bodies, inbound duplicate protection and source timestamps. Changing a bot or WhatsApp sender resets sender-specific eligibility. Message identifiers are namespaced for Telegram to avoid inbound/outbound collisions.
- Real incoming conversations, contact basis/opt-in/suppression records, recognized opt-out commands, context-aware AI opt-out classification tools and explicit inbound subscription commands. No marketing consent is inferred from a public number or an ordinary inbound enquiry. Existing Gmail mission actions also respect channel suppression.
- Gmail OAuth retained; inbox reading adds the readonly scope. Old connections need reconnecting to grant it. User-triggered Sync inbox reads a bounded page of recent messages, with page continuation; it does not mark mail read or fetch attachments. Background Gmail monitoring is not enabled in this increment.
- Approved WhatsApp templates synced from Meta, numeric body-variable validation, rich-template rejection rather than silently omitting parameters, selected recipients and exact rendered preview. The current composer supports text-body templates; advanced rich headers/buttons and larger template pagination remain follow-up work.
- Pending immutable message proposals, per-message authorized approval/rejection, current eligibility checks, sender/connection-version binding, current template validation, daily quota reservation, a durable outbox and single-attempt sends. Uncertain sends are never retried automatically. A sender or template changed after review requires a new proposal and review.
- Real inbox/outbox UI replaces sample inbox content, with reviewable reply preparation and human takeover that cancels pending channel replies. Delivery webhooks are stored and reconciled even when they precede the send response. Gmail accepted sends are not labeled delivered.
- Existing 5-supervisor/24-specialist runtime can list actual channel contacts/templates/threads, retrieve real conversation context, classify intent and prepare pending proposals. Agents cannot approve their own proposals or grant recipient consent. No direct model outside that registry is used for these operations.
- Existing Gmail/meeting mission approvals remain visible alongside new channel approvals.

## Deliberately not enabled yet

Autonomous/hybrid sending, automatic inbound-to-agent job dispatch, background Gmail monitoring, background AI reply loops, advanced rich-template composition, comprehensive pricing-objection playbooks, explicit reprepare/retry controls for definitively blocked messages, and the remaining Phase 3 acceptance coverage are not complete. No UI mode switch falsely enables these features. All sends in this increment require explicit authorized approval. Phase 4 campaigns/follow-ups/owner phone reminders and Phase 5 analytics/production operations remain separate work.

## Configuration

Actual `.env` secrets were not changed. Existing `.env.example` has PUBLIC_BACKEND_URL (public HTTPS origin for provider callbacks), optional INTEGRATION_ENCRYPTION_KEY (otherwise the existing Google Fernet key is reused), and META_GRAPH_VERSION. Provider secrets are entered in admin connection forms and stored encrypted; they are never returned in status responses. Google OAuth still uses the existing credentials/callback. Restart backend so `007_channels.sql` is applied additively.

## Verification

`python tests/test_channels.py` uses isolated fixture workspaces, a distinct queue, fake official API adapters and local database/API calls. It checks credential encryption, connection verification, webhook authentication, replay deduplication, templates, recipient rules, exact review, fake sends, opt-outs/resubscription, cross-tenant access and unknown-send protection. Fixture records are removed afterward. Provider, orchestration and voice regressions and TypeScript checks were also run.

Browser checks use fake API responses and a fake microphone. Forty-one routes at five viewport sizes produce 205 bounds checks; interaction checks cover setup fields, masked credentials, template variable preview, review-only submission, actual-conversation rendering and robot image loading on desktop/mobile. Live model, Google, Meta, Telegram or Sarvam verification was not performed and no real customer messages were sent. Configuration presence and mocked test success do not establish a working live integration.

## Provider references consulted

- [Telegram Bot API](https://core.telegram.org/bots/api)
- [WhatsApp webhooks](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview)
- [Gmail messages list](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list)
