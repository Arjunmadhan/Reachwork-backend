CREATE TABLE IF NOT EXISTS reachwork_auth.mission_chats (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
    requirement_id uuid,
    title text NOT NULL DEFAULT 'New mission',
    messages jsonb NOT NULL DEFAULT '[]',
    plan jsonb,
    plan_basis_version integer,
    provider text,
    model text,
    version integer NOT NULL DEFAULT 1,
    saved_version integer,
    saved_requirement_id uuid,
    saved_mode text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS reachwork_mission_chats_owner
    ON reachwork_auth.mission_chats(workspace_id, user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS reachwork_auth.mission_ai_usage (
    user_id uuid PRIMARY KEY REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
    window_started timestamptz NOT NULL DEFAULT now(),
    requests integer NOT NULL DEFAULT 0
);
