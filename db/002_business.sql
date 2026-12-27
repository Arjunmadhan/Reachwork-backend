CREATE TABLE IF NOT EXISTS reachwork_auth.business_profiles (
    workspace_id uuid PRIMARY KEY REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
    details jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reachwork_auth.customer_requirements (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id) ON DELETE CASCADE,
    details jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS reachwork_requirements_workspace
    ON reachwork_auth.customer_requirements(workspace_id, created_at DESC);
