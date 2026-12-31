CREATE TABLE IF NOT EXISTS reachwork_auth.research_evidence(
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 run_id uuid REFERENCES reachwork_auth.mission_runs(id) ON DELETE SET NULL,
 source_url text NOT NULL,kind text NOT NULL,content text NOT NULL,fingerprint text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,fingerprint));
CREATE TABLE IF NOT EXISTS reachwork_auth.lead_evidence(
 lead_id uuid NOT NULL REFERENCES reachwork_auth.mission_leads(id) ON DELETE CASCADE,
 evidence_id uuid NOT NULL REFERENCES reachwork_auth.research_evidence(id) ON DELETE CASCADE,
 PRIMARY KEY(lead_id,evidence_id));
CREATE TABLE IF NOT EXISTS reachwork_auth.lead_qualifications(
 lead_id uuid PRIMARY KEY REFERENCES reachwork_auth.mission_leads(id) ON DELETE CASCADE,
 workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 report jsonb NOT NULL,updated_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE reachwork_auth.mission_leads ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS research_evidence_workspace ON reachwork_auth.research_evidence(workspace_id,created_at DESC);
CREATE INDEX IF NOT EXISTS lead_workspace_stage ON reachwork_auth.mission_leads(workspace_id,stage,updated_at DESC);
CREATE TABLE IF NOT EXISTS reachwork_auth.lead_stage_history(
 id bigserial PRIMARY KEY,lead_id uuid NOT NULL REFERENCES reachwork_auth.mission_leads(id) ON DELETE CASCADE,
 workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
 actor_id uuid REFERENCES reachwork_auth.users(id) ON DELETE SET NULL,
 previous_stage text NOT NULL,stage text NOT NULL,note text NOT NULL,created_at timestamptz NOT NULL DEFAULT now());

ALTER TABLE reachwork_auth.mission_leads ADD COLUMN IF NOT EXISTS content_version integer NOT NULL DEFAULT 1;
