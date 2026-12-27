CREATE TABLE IF NOT EXISTS reachwork_auth.mission_runs(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
 chat_id uuid NOT NULL REFERENCES reachwork_auth.mission_chats(id) ON DELETE CASCADE,
 request_id uuid NOT NULL, chat_version integer NOT NULL, message text NOT NULL,
 status text NOT NULL DEFAULT 'queued',checkpoint jsonb NOT NULL DEFAULT '{}',error text,
 cancel_requested boolean NOT NULL DEFAULT false,lease_until timestamptz,lease_owner uuid,attempts integer NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(user_id,request_id));
CREATE UNIQUE INDEX IF NOT EXISTS mission_one_active_chat ON reachwork_auth.mission_runs(chat_id)
 WHERE status IN ('queued','running','waiting_approval');
ALTER TABLE reachwork_auth.mission_runs ADD COLUMN IF NOT EXISTS queue_name text NOT NULL DEFAULT 'main';
CREATE TABLE IF NOT EXISTS reachwork_auth.mission_events(
 id bigserial PRIMARY KEY,run_id uuid NOT NULL REFERENCES reachwork_auth.mission_runs(id) ON DELETE CASCADE,
 kind text NOT NULL,detail jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reachwork_auth.mission_documents(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 name text NOT NULL,content text NOT NULL,created_by uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
 created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reachwork_auth.mission_leads(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 source_key text NOT NULL,details jsonb NOT NULL,stage text NOT NULL DEFAULT 'Discovered',
 updated_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,source_key));
CREATE TABLE IF NOT EXISTS reachwork_auth.mission_actions(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 run_id uuid NOT NULL REFERENCES reachwork_auth.mission_runs(id) ON DELETE CASCADE,
 action_key text NOT NULL UNIQUE,kind text NOT NULL,payload jsonb NOT NULL,status text NOT NULL DEFAULT 'pending',
 result jsonb,error text,reviewed_by uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reachwork_auth.google_connections(
 workspace_id uuid PRIMARY KEY REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 email text NOT NULL,tokens text NOT NULL,scopes text[] NOT NULL,updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reachwork_auth.google_oauth_states(
 state text PRIMARY KEY,user_id uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
 workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 verifier text NOT NULL,expires_at timestamptz NOT NULL DEFAULT now()+interval '10 minutes');
