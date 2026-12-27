CREATE SCHEMA IF NOT EXISTS reachwork_auth;

CREATE TABLE IF NOT EXISTS reachwork_auth.workspaces (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reachwork_auth.users (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES reachwork_auth.workspaces(id),
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('Admin', 'Manager', 'Staff')),
    permissions text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS reachwork_users_workspace
    ON reachwork_auth.users(workspace_id);

CREATE TABLE IF NOT EXISTS reachwork_auth.sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES reachwork_auth.users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS reachwork_sessions_user
    ON reachwork_auth.sessions(user_id);

CREATE TABLE IF NOT EXISTS reachwork_auth.login_attempts (
    email text PRIMARY KEY,
    failures integer NOT NULL DEFAULT 0,
    window_started timestamptz NOT NULL DEFAULT now()
);
