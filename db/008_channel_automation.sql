ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS actor_id uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS process_incoming boolean NOT NULL DEFAULT false;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS process_after timestamptz;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS gmail_interval integer NOT NULL DEFAULT 120;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS reply_delay integer NOT NULL DEFAULT 5;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS thread_daily_limit integer NOT NULL DEFAULT 5;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS ai_hourly_limit integer NOT NULL DEFAULT 30;
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS automatic_channels text[] NOT NULL DEFAULT '{}';
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS allowed_templates text[] NOT NULL DEFAULT '{}';
ALTER TABLE reachwork_auth.channel_policies ADD COLUMN IF NOT EXISTS queue_name text NOT NULL DEFAULT 'main';
ALTER TABLE reachwork_auth.channel_threads ADD COLUMN IF NOT EXISTS control_version integer NOT NULL DEFAULT 1;
ALTER TABLE reachwork_auth.channel_messages ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}';
ALTER TABLE reachwork_auth.mission_runs ADD COLUMN IF NOT EXISTS task_context jsonb NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_playbooks(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 kind text NOT NULL CHECK(kind IN ('reply','outreach')),title text NOT NULL,question text NOT NULL,
 subject text NOT NULL DEFAULT '',body text NOT NULL,channels text[] NOT NULL,
 auto_allowed boolean NOT NULL DEFAULT false,active boolean NOT NULL DEFAULT true,version integer NOT NULL DEFAULT 1,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS authorization text NOT NULL DEFAULT 'human';
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS authorized_by uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL;
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS basis_message_id uuid REFERENCES reachwork_auth.channel_messages(id) ON DELETE SET NULL;
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS playbook_id uuid REFERENCES reachwork_auth.channel_playbooks(id) ON DELETE SET NULL;
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS playbook_version integer;
ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS source_run_id uuid REFERENCES reachwork_auth.mission_runs(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS channel_one_auto_reply ON reachwork_auth.channel_outbox(workspace_id,basis_message_id)
 WHERE authorization='policy' AND basis_message_id IS NOT NULL AND status IN ('approved','sending','sent','delivered','read','unknown');
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_incoming_jobs(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 thread_id uuid NOT NULL REFERENCES reachwork_auth.channel_threads(id) ON DELETE CASCADE,
 message_id uuid NOT NULL REFERENCES reachwork_auth.channel_messages(id) ON DELETE CASCADE,
 actor_id uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL,policy_version integer NOT NULL,control_version integer NOT NULL,
 draft_only boolean NOT NULL DEFAULT false,status text NOT NULL DEFAULT 'queued',error text,
 run_id uuid REFERENCES reachwork_auth.mission_runs(id) ON DELETE SET NULL,due_at timestamptz NOT NULL DEFAULT now(),queue_name text NOT NULL DEFAULT 'main',
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(thread_id,message_id,draft_only));
CREATE INDEX IF NOT EXISTS channel_incoming_due ON reachwork_auth.channel_incoming_jobs(queue_name,status,due_at);
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_monitoring(
 workspace_id uuid PRIMARY KEY REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 next_sync timestamptz NOT NULL DEFAULT now(),lease_until timestamptz,last_success timestamptz,error text);
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_audit(
 id bigserial PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 actor_id uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL,kind text NOT NULL,detail jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now());

ALTER TABLE reachwork_auth.channel_recipients ADD COLUMN IF NOT EXISTS consent_at timestamptz;
