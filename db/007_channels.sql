CREATE TABLE IF NOT EXISTS reachwork_auth.channel_connections(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 kind text NOT NULL CHECK(kind IN ('whatsapp','telegram')),identity text NOT NULL,credentials text NOT NULL,
 verified boolean NOT NULL DEFAULT false,webhook_ready boolean NOT NULL DEFAULT false,enabled boolean NOT NULL DEFAULT true,
 created_by uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,kind));
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_templates(
 workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 template_id text NOT NULL,name text NOT NULL,language text NOT NULL,status text NOT NULL,components jsonb NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(workspace_id,template_id));
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_recipients(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 channel text NOT NULL CHECK(channel IN ('gmail','whatsapp','telegram')),address text NOT NULL,name text NOT NULL,
 consent text NOT NULL CHECK(consent IN ('unknown','opted_in','existing_relationship','public_business','suppressed')),
 consent_note text NOT NULL,started_chat boolean NOT NULL DEFAULT false,last_inbound timestamptz,
 updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,channel,address));
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_threads(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 channel text NOT NULL,recipient_id uuid NOT NULL REFERENCES reachwork_auth.channel_recipients(id) ON DELETE CASCADE,
 external_id text NOT NULL,subject text NOT NULL DEFAULT '',control text NOT NULL DEFAULT 'human',intent text,
 updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,channel,external_id));
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_messages(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 thread_id uuid REFERENCES reachwork_auth.channel_threads(id) ON DELETE CASCADE,channel text NOT NULL,
 external_id text NOT NULL,direction text NOT NULL,body text NOT NULL,status text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,channel,external_id));
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_outbox(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 created_by uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES reachwork_auth.channel_recipients(id),thread_id uuid REFERENCES reachwork_auth.channel_threads(id),
 payload jsonb NOT NULL,status text NOT NULL DEFAULT 'pending',policy_version integer NOT NULL,reviewed_by uuid REFERENCES reachwork_auth.users(id),
 fingerprint text NOT NULL,external_id text,error text,queue_name text NOT NULL DEFAULT 'main',
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,fingerprint));
CREATE INDEX IF NOT EXISTS channel_outbox_pending ON reachwork_auth.channel_outbox(queue_name,status,created_at);
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_policies(
 workspace_id uuid PRIMARY KEY REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 mode text NOT NULL DEFAULT 'manual' CHECK(mode IN ('manual','hybrid','autonomous')),
 daily_limit integer NOT NULL DEFAULT 25 CHECK(daily_limit BETWEEN 1 AND 500),
 auto_replies boolean NOT NULL DEFAULT false,sync_gmail boolean NOT NULL DEFAULT false,version integer NOT NULL DEFAULT 1,
 updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reachwork_auth.channel_sync(
 workspace_id uuid PRIMARY KEY REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 cursor text NOT NULL DEFAULT '',last_sync timestamptz,error text);

ALTER TABLE reachwork_auth.channel_outbox ADD COLUMN IF NOT EXISTS submitted_at timestamptz;
CREATE INDEX IF NOT EXISTS channel_outbox_daily ON reachwork_auth.channel_outbox(workspace_id,submitted_at);

CREATE TABLE IF NOT EXISTS reachwork_auth.channel_delivery_events(
 workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 external_id text NOT NULL,status text NOT NULL,received_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,external_id,status));
