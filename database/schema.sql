-- ============================================================================
-- ALL-IN-ONE AI PLATFORM - PRODUCTION POSTGRESQL 16 SCHEMA
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TYPE user_role_enum AS ENUM ('SUPER_ADMIN', 'ADMIN', 'MODERATOR', 'USER');

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    role user_role_enum NOT NULL DEFAULT 'USER',
    custom_permissions JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_lang VARCHAR(5) NOT NULL DEFAULT 'ar',
    is_email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    credit_balance BIGINT NOT NULL DEFAULT 0 CHECK (credit_balance >= 0),
    reserved_credits BIGINT NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE subscription_plans (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug VARCHAR(50) UNIQUE NOT NULL,
    name_ar VARCHAR(100) NOT NULL,
    name_en VARCHAR(100) NOT NULL,
    price_monthly_usd NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    price_yearly_usd NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    monthly_credits BIGINT NOT NULL DEFAULT 50,
    max_concurrent_jobs INT NOT NULL DEFAULT 1,
    priority_weight INT NOT NULL DEFAULT 1,
    allowed_features JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO subscription_plans (slug, name_ar, name_en, price_monthly_usd, price_yearly_usd, monthly_credits, max_concurrent_jobs, priority_weight, allowed_features)
VALUES
('free', 'الباقة المجانية', 'Free Plan', 0.00, 0.00, 25, 1, 1, '{"video": false, "4k_upscale": false, "agent_max_steps": 3}'::jsonb),
('basic', 'الباقة الأساسية', 'Basic Plan', 12.00, 115.00, 300, 2, 2, '{"video": true, "4k_upscale": true, "agent_max_steps": 5}'::jsonb),
('pro', 'باقة المحترفين', 'Pro Plan', 29.00, 279.00, 1000, 4, 5, '{"video": true, "4k_upscale": true, "agent_max_steps": 10}'::jsonb),
('premium', 'باقة الشركات والفرق', 'Premium Plan', 79.00, 759.00, 3500, 8, 10, '{"video": true, "4k_upscale": true, "agent_max_steps": 25}'::jsonb)
ON CONFLICT (slug) DO NOTHING;

CREATE TABLE user_subscriptions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan_id UUID NOT NULL REFERENCES subscription_plans(id),
    provider VARCHAR(50) NOT NULL,
    provider_subscription_id VARCHAR(255),
    billing_cycle VARCHAR(20) NOT NULL DEFAULT 'monthly',
    status VARCHAR(30) NOT NULL DEFAULT 'active',
    current_period_start TIMESTAMPTZ NOT NULL,
    current_period_end TIMESTAMPTZ NOT NULL,
    cancel_at_period_end BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TYPE ledger_tx_type AS ENUM (
    'SUBSCRIPTION_GRANT', 'TOPUP_PURCHASE', 'ADMIN_ADJUSTMENT',
    'JOB_HOLD', 'JOB_COMMIT', 'JOB_REFUND'
);

CREATE TABLE credit_ledger (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID,
    tx_type ledger_tx_type NOT NULL,
    amount BIGINT NOT NULL,
    balance_after BIGINT NOT NULL,
    description TEXT,
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_ledger_user_created ON credit_ledger(user_id, created_at DESC);

CREATE TABLE ai_models_registry (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    model_key VARCHAR(100) UNIQUE NOT NULL,
    display_name VARCHAR(150) NOT NULL,
    capability VARCHAR(50) NOT NULL,
    provider_type VARCHAR(50) NOT NULL,
    endpoint_config JSONB NOT NULL,
    provider_unit_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
    user_credit_cost INT NOT NULL DEFAULT 1,
    quality_score INT NOT NULL DEFAULT 80,
    speed_score INT NOT NULL DEFAULT 80,
    min_plan_slug VARCHAR(50) NOT NULL DEFAULT 'free',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE projects (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    brand_kit JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id UUID REFERENCES projects(id) ON DELETE SET NULL,
    title VARCHAR(255) NOT NULL DEFAULT 'محادثة جديدة',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    attachments JSONB DEFAULT '[]'::jsonb,
    artifacts JSONB DEFAULT '[]'::jsonb,
    job_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TYPE job_status_enum AS ENUM ('QUEUED', 'PLANNING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELED');

CREATE TABLE jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    task_category VARCHAR(50) NOT NULL,
    prompt TEXT NOT NULL,
    execution_plan JSONB NOT NULL DEFAULT '[]'::jsonb,
    status job_status_enum NOT NULL DEFAULT 'QUEUED',
    progress_percent INT NOT NULL DEFAULT 0 CHECK (progress_percent BETWEEN 0 AND 100),
    current_step_label VARCHAR(255),
    estimated_credits INT NOT NULL DEFAULT 0,
    actual_credits_charged INT NOT NULL DEFAULT 0,
    actual_infra_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
    error_message TEXT,
    retry_count INT NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_jobs_user_status ON jobs(user_id, status);

CREATE TABLE media_assets (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID REFERENCES jobs(id) ON DELETE SET NULL,
    asset_type VARCHAR(30) NOT NULL,
    storage_key TEXT NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    dimensions VARCHAR(30),
    duration_seconds NUMERIC(8, 2),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE payment_transactions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id),
    provider VARCHAR(50) NOT NULL,
    provider_tx_id VARCHAR(255) UNIQUE NOT NULL,
    amount_usd NUMERIC(10, 2) NOT NULL,
    currency VARCHAR(10) NOT NULL DEFAULT 'USD',
    status VARCHAR(30) NOT NULL,
    raw_payload JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE audit_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    actor_id UUID NOT NULL REFERENCES users(id),
    action VARCHAR(100) NOT NULL,
    target_entity VARCHAR(100) NOT NULL,
    target_id VARCHAR(100),
    before_state JSONB,
    after_state JSONB,
    ip_address INET,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
