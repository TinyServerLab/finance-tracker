-- Savings goals and yearly-bill pots.
--
-- init.sql only runs on an empty data volume, so an existing database needs
-- this applied once by hand (safe to re-run):
--
--   docker exec -i shared-postgres psql -U finance_db_user -d finance_db \
--     < backend/scripts/migrations/003_goals.sql

CREATE TABLE IF NOT EXISTS savings_goals (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(150) NOT NULL,
    kind            VARCHAR(4) NOT NULL DEFAULT 'goal' CHECK (kind IN ('goal', 'pot')),
    target_amount   NUMERIC(14, 2) NOT NULL CHECK (target_amount > 0),
    monthly_amount  NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (monthly_amount >= 0),
    starts_on       DATE,   -- first planned contribution; NULL = next month
    due_date        DATE,   -- when the bill or goal falls due
    note            TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_savings_goals_name ON savings_goals (lower(name));

-- Money moved in (+) or taken out (-). These are transfers, not spending, so
-- they never appear in transactions or change the income/expense totals.
CREATE TABLE IF NOT EXISTS goal_entries (
    id          SERIAL PRIMARY KEY,
    goal_id     INTEGER NOT NULL REFERENCES savings_goals(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount      NUMERIC(14, 2) NOT NULL CHECK (amount <> 0),
    entry_date  DATE NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_goal_entries_goal ON goal_entries (goal_id);
