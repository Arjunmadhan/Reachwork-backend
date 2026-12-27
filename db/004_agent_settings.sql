CREATE TABLE IF NOT EXISTS reachwork_auth.agent_settings (
workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
agent_id text NOT NULL, system_prompt text NOT NULL, knowledge text NOT NULL DEFAULT '',
version integer NOT NULL DEFAULT 1, updated_at timestamptz NOT NULL DEFAULT now(),
PRIMARY KEY(workspace_id,agent_id));
