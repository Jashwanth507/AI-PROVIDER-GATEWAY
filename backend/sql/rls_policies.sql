-- Tenant-isolation Row Level Security policies.
--
-- This file is NOT applied by Alembic. Apply it deliberately (psql or the
-- Supabase SQL editor) once the deployment's database roles are decided:
--
--     psql "$DATABASE_URL" -f sql/rls_policies.sql
--
-- How it is meant to work
-- -----------------------
-- 1. The application authenticates an API key and resolves its tenant.
-- 2. At the start of the request transaction it runs:
--        SELECT set_config('app.tenant_id', '<tenant-uuid>', true);
--    (see app/db/tenant.py). `true` makes the setting transaction-local, so it
--    cannot leak to another request that reuses the pooled connection.
-- 3. These policies then restrict every tenant-owned table to that tenant.
--
-- If no tenant context is set, app_current_tenant_id() returns NULL and the
-- policies deny all rows. There is intentionally no permissive fallback.
--
-- Caveats
-- -------
-- * Table owners and superusers bypass RLS unless FORCE ROW LEVEL SECURITY is
--   used. The gateway's own service connection is a trusted role; these
--   policies protect other roles (for example Supabase anon/authenticated).
-- * providers and models are platform-managed catalogue data, not tenant-owned,
--   so they are deliberately left out. Provider credentials never live in the
--   database at all.
-- * Supabase Auth is not assumed. If it is adopted later, replace
--   app_current_tenant_id() with a lookup based on auth.uid().

CREATE OR REPLACE FUNCTION app_current_tenant_id()
RETURNS uuid
LANGUAGE sql
STABLE
AS $$
    SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid
$$;

-- tenants: a tenant can only see and modify its own row.
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON tenants;
CREATE POLICY tenant_isolation ON tenants
    USING (id = app_current_tenant_id())
    WITH CHECK (id = app_current_tenant_id());

-- users
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON users;
CREATE POLICY tenant_isolation ON users
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- api_keys
ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON api_keys;
CREATE POLICY tenant_isolation ON api_keys
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- routing_rules
ALTER TABLE routing_rules ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON routing_rules;
CREATE POLICY tenant_isolation ON routing_rules
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- wallets
ALTER TABLE wallets ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON wallets;
CREATE POLICY tenant_isolation ON wallets
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- transactions (financial ledger: read/write only within the owning tenant)
ALTER TABLE transactions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON transactions;
CREATE POLICY tenant_isolation ON transactions
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- usage_records
ALTER TABLE usage_records ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON usage_records;
CREATE POLICY tenant_isolation ON usage_records
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- api_requests
ALTER TABLE api_requests ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON api_requests;
CREATE POLICY tenant_isolation ON api_requests
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- payments (wallet top-up orders)
ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON payments;
CREATE POLICY tenant_isolation ON payments
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- tenant_webhooks (outgoing webhook endpoints; signing secret is server-side)
ALTER TABLE tenant_webhooks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON tenant_webhooks;
CREATE POLICY tenant_isolation ON tenant_webhooks
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- webhook_deliveries (append-only delivery records of tenant events)
ALTER TABLE webhook_deliveries ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON webhook_deliveries;
CREATE POLICY tenant_isolation ON webhook_deliveries
    USING (tenant_id = app_current_tenant_id())
    WITH CHECK (tenant_id = app_current_tenant_id());

-- Deliberately excluded (platform-internal, never tenant-scoped):
--   providers, models, model_prices  -> platform-managed catalogue data
--   alembic_version                  -> migration bookkeeping
--   payment_webhook_events          -> provider webhook dedup rows (no
--                                      tenant_id; written only by the
--                                      service connection)
-- The client roles hold no privileges on these tables (see migration
-- c036665f1f41), so RLS is not the only barrier for them.
