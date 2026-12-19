-- R4 Non-Destructive Security Migration for WorkMithra (PostgreSQL / Supabase)
-- Safe to re-run (idempotent). Preserves all existing data.
-- Manual step: Run in Supabase SQL Editor if deploying to an existing Supabase DB
-- to enable Row-Level Security (RLS) across public tables.

-- 1. Moderation status columns on existing users & workers tables
ALTER TABLE users ADD COLUMN IF NOT EXISTS moderation_status VARCHAR(30) NOT NULL DEFAULT 'active';
ALTER TABLE users ADD COLUMN IF NOT EXISTS suspended_until TIMESTAMP NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS moderation_reason VARCHAR(500) NULL;

ALTER TABLE workers ADD COLUMN IF NOT EXISTS moderation_status VARCHAR(30) NOT NULL DEFAULT 'active';
ALTER TABLE workers ADD COLUMN IF NOT EXISTS suspended_until TIMESTAMP NULL;
ALTER TABLE workers ADD COLUMN IF NOT EXISTS moderation_reason VARCHAR(500) NULL;

-- Role & status sanity constraints (non-destructive if data already matches)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_users_role') THEN
        ALTER TABLE users ADD CONSTRAINT chk_users_role CHECK (role IS NULL OR role IN ('user', 'worker', 'admin')) NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_users_mod_status') THEN
        ALTER TABLE users ADD CONSTRAINT chk_users_mod_status CHECK (moderation_status IN ('active', 'warned', 'suspended', 'deactivated', 'blocked')) NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_workers_mod_status') THEN
        ALTER TABLE workers ADD CONSTRAINT chk_workers_mod_status CHECK (moderation_status IN ('active', 'warned', 'suspended', 'deactivated', 'blocked')) NOT VALID;
    END IF;
END $$;

-- 2. Audit logs table (append-only)
CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    actor_id INTEGER NULL,
    actor_role VARCHAR(20) NOT NULL DEFAULT 'anonymous',
    actor_label VARCHAR(120) NULL,
    action VARCHAR(100) NOT NULL,
    description VARCHAR(500) NULL,
    resource_type VARCHAR(50) NULL,
    resource_id VARCHAR(64) NULL,
    result VARCHAR(20) NOT NULL DEFAULT 'success',
    ip_address VARCHAR(45) NULL,
    details TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc')
);

CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs (created_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_logs_actor ON audit_logs (actor_role, actor_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_logs_action ON audit_logs (action, created_at DESC);

-- 3. Complaints & protected evidence metadata
CREATE TABLE IF NOT EXISTS complaints (
    id SERIAL PRIMARY KEY,
    complaint_code VARCHAR(20) UNIQUE NULL,
    reporter_id INTEGER NOT NULL,
    reporter_role VARCHAR(20) NOT NULL,
    reported_id INTEGER NOT NULL,
    reported_role VARCHAR(20) NOT NULL,
    booking_id INTEGER NULL REFERENCES bookings(id),
    category VARCHAR(100) NOT NULL,
    priority VARCHAR(20) NOT NULL DEFAULT 'medium',
    description TEXT NOT NULL,
    evidence_urls TEXT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'submitted',
    resolution_message TEXT NULL,
    admin_notes TEXT NULL,
    reviewed_by INTEGER NULL REFERENCES users(id),
    created_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc'),
    updated_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc'),
    resolved_at TIMESTAMP NULL,
    CONSTRAINT chk_complaints_reporter_role CHECK (reporter_role IN ('user', 'worker')),
    CONSTRAINT chk_complaints_reported_role CHECK (reported_role IN ('user', 'worker')),
    CONSTRAINT chk_complaints_priority CHECK (priority IN ('low', 'medium', 'high')),
    CONSTRAINT chk_complaints_status CHECK (status IN ('submitted', 'under_review', 'action_taken', 'resolved', 'dismissed'))
);

CREATE INDEX IF NOT EXISTS ix_complaints_reporter ON complaints (reporter_role, reporter_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_complaints_reported ON complaints (reported_role, reported_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_complaints_status ON complaints (status, created_at DESC);

CREATE TABLE IF NOT EXISTS complaint_evidence (
    id SERIAL PRIMARY KEY,
    complaint_id INTEGER NOT NULL REFERENCES complaints(id) ON DELETE CASCADE,
    uploader_id INTEGER NOT NULL,
    uploader_role VARCHAR(20) NOT NULL,
    storage_path VARCHAR(500) NULL,
    file_url VARCHAR(1000) NOT NULL,
    content_type VARCHAR(100) NULL,
    file_size INTEGER NULL,
    created_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc')
);

CREATE INDEX IF NOT EXISTS ix_complaint_evidence_complaint ON complaint_evidence (complaint_id);

-- 4. Moderation actions history
CREATE TABLE IF NOT EXISTS moderation_actions (
    id SERIAL PRIMARY KEY,
    target_id INTEGER NOT NULL,
    target_role VARCHAR(20) NOT NULL,
    admin_id INTEGER NOT NULL REFERENCES users(id),
    action_type VARCHAR(30) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    duration_days INTEGER NULL,
    expires_at TIMESTAMP NULL,
    complaint_id INTEGER NULL REFERENCES complaints(id),
    created_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc'),
    CONSTRAINT chk_mod_target_role CHECK (target_role IN ('user', 'worker')),
    CONSTRAINT chk_mod_action_type CHECK (action_type IN ('warning', 'suspend', 'deactivate', 'block', 'reinstate'))
);

CREATE INDEX IF NOT EXISTS ix_moderation_actions_target ON moderation_actions (target_role, target_id, created_at DESC);

-- 5. Supabase Row-Level Security (defense-in-depth against direct PostgREST anon/authenticated access)
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE workers ENABLE ROW LEVEL SECURITY;
ALTER TABLE worker_bank_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE bookings ENABLE ROW LEVEL SECURITY;
ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE withdrawal_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE work_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE ratings_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE push_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE otp_verification ENABLE ROW LEVEL SECURITY;
ALTER TABLE email_verification ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE worker_availability ENABLE ROW LEVEL SECURITY;
ALTER TABLE job_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE assistant_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE services ENABLE ROW LEVEL SECURITY;
ALTER TABLE worker_services ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE complaints ENABLE ROW LEVEL SECURITY;
ALTER TABLE complaint_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE moderation_actions ENABLE ROW LEVEL SECURITY;

-- Public read-only catalog access if queried via Supabase client
DROP POLICY IF EXISTS services_public_read ON services;
CREATE POLICY services_public_read ON services FOR SELECT USING (true);

-- Prevent direct Supabase PostgREST clients from mutating or deleting audit logs
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM anon, authenticated;
