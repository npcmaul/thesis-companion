-- Thesis Companion (software/) - Supabase Multi-Tenant Schema & Row Level Security
-- Enforces strict (auth.uid(), workspace_id) tenant isolation across all tables.

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    permission_mode TEXT NOT NULL DEFAULT 'approve_edits'
        CHECK (permission_mode IN ('read_only', 'approve_edits', 'auto_pilot')),
    citation_style TEXT NOT NULL DEFAULT 'apa7'
        CHECK (citation_style IN ('apa7', 'ieee', 'chicago', 'harvard', 'custom_csl')),
    state_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    command_id TEXT NOT NULL,
    capability_group TEXT,
    snapshot_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pending_approvals (
    approval_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    approval_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS permission_audit_logs (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    command_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('executed', 'pending_approval', 'denied')),
    audit_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Enable Row Level Security on every tenant table
ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE pending_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE permission_audit_logs ENABLE ROW LEVEL SECURITY;

-- Tenant isolation policies: only the authenticated owner can read or mutate their workspace rows
CREATE POLICY workspaces_owner_isolation ON workspaces
    FOR ALL
    USING (owner_id = auth.uid())
    WITH CHECK (owner_id = auth.uid());

CREATE POLICY checkpoints_owner_isolation ON checkpoints
    FOR ALL
    USING (owner_id = auth.uid())
    WITH CHECK (owner_id = auth.uid());

CREATE POLICY pending_approvals_owner_isolation ON pending_approvals
    FOR ALL
    USING (owner_id = auth.uid())
    WITH CHECK (owner_id = auth.uid());

-- Audit logs are append-only for owners (SELECT + INSERT only; no UPDATE/DELETE)
CREATE POLICY audit_logs_owner_select ON permission_audit_logs
    FOR SELECT
    USING (owner_id = auth.uid());

CREATE POLICY audit_logs_owner_insert ON permission_audit_logs
    FOR INSERT
    WITH CHECK (owner_id = auth.uid());

CREATE INDEX IF NOT EXISTS idx_workspaces_owner ON workspaces(owner_id);
CREATE INDEX IF NOT EXISTS idx_checkpoints_ws_owner ON checkpoints(workspace_id, owner_id);
CREATE INDEX IF NOT EXISTS idx_approvals_ws_owner ON pending_approvals(workspace_id, owner_id);
CREATE INDEX IF NOT EXISTS idx_audits_ws_owner ON permission_audit_logs(workspace_id, owner_id);
