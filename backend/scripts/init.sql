-- Runs once, automatically, on first Postgres container start
-- (docker-entrypoint-initdb.d). Compose only triggers it on an empty
-- data volume, so schema changes later require a manual migration.

CREATE TYPE txn_type AS ENUM ('income', 'expense');
CREATE TYPE source_kind AS ENUM ('cash', 'bank_account', 'credit_card', 'upi', 'wallet');
CREATE TYPE investment_kind AS ENUM ('equity', 'mutual_fund', 'fd', 'ppf', 'other');

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    email         VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name     VARCHAR(255) NOT NULL,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS categories (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(100) NOT NULL,
    type       txn_type NOT NULL,
    icon       VARCHAR(50)  DEFAULT '',
    color      VARCHAR(20)  DEFAULT '#64748b',
    essential  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (name, type)
);

CREATE TABLE IF NOT EXISTS payment_sources (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(100) NOT NULL UNIQUE,
    kind            source_kind NOT NULL,
    running_balance NUMERIC(14, 2),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS transactions (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount      NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    txn_date    DATE NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    source_id   INTEGER NOT NULL REFERENCES payment_sources(id) ON DELETE RESTRICT,
    type        txn_type NOT NULL,
    note        TEXT DEFAULT '',
    recurring   BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions (txn_date);
CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions (category_id);
CREATE INDEX IF NOT EXISTS idx_transactions_source ON transactions (source_id);
CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions (user_id);

CREATE TABLE IF NOT EXISTS investments (
    id                   SERIAL PRIMARY KEY,
    user_id              INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind                 investment_kind NOT NULL,
    label                VARCHAR(150) NOT NULL,
    contribution_amount  NUMERIC(14, 2) NOT NULL DEFAULT 0,
    current_value        NUMERIC(14, 2) NOT NULL DEFAULT 0,
    entry_date           DATE NOT NULL,
    note                 TEXT DEFAULT '',
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_investments_user ON investments (user_id);

CREATE TYPE billing_cycle AS ENUM ('weekly', 'monthly', 'quarterly', 'yearly');
CREATE TYPE subscription_status AS ENUM ('active', 'paused', 'cancelled');
CREATE TYPE subscription_usage AS ENUM ('essential', 'regular', 'rarely', 'unused');

CREATE TABLE IF NOT EXISTS subscriptions (
    id             SERIAL PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name           VARCHAR(150) NOT NULL,
    amount         NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    billing_cycle  billing_cycle NOT NULL DEFAULT 'monthly',
    next_due_date  DATE NOT NULL,
    category_id    INTEGER REFERENCES categories(id) ON DELETE SET NULL,
    source_id      INTEGER REFERENCES payment_sources(id) ON DELETE SET NULL,
    status         subscription_status NOT NULL DEFAULT 'active',
    usage          subscription_usage NOT NULL DEFAULT 'regular',
    note           TEXT DEFAULT '',
    cancelled_on   DATE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_status_due ON subscriptions (status, next_due_date);

-- Monthly limits adopted from the savings plan, one per expense category.
CREATE TABLE IF NOT EXISTS spending_caps (
    id             SERIAL PRIMARY KEY,
    category_id    INTEGER NOT NULL UNIQUE REFERENCES categories(id) ON DELETE CASCADE,
    monthly_limit  NUMERIC(14, 2) NOT NULL CHECK (monthly_limit > 0),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Receipt scanning + per-item inflation (same as migrations/002).
-- One row per distinct thing bought ("Amul Taaza Toned Milk"), so prices
-- from different receipts and stores line up. Prices are compared per
-- base unit (g / ml / piece), which also exposes shrinking pack sizes.
CREATE TABLE IF NOT EXISTS products (
    id             SERIAL PRIMARY KEY,
    name           VARCHAR(150) NOT NULL,
    base_unit      VARCHAR(2) NOT NULL CHECK (base_unit IN ('g', 'ml', 'pc')),
    product_group  VARCHAR(50) NOT NULL DEFAULT 'Other',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_products_name ON products (lower(name));

-- A scanned bill: processing (being read, in the background) -> draft (what
-- OCR read, waiting for review) or failed -> confirmed once a person has
-- reviewed it and it is linked to a transaction.
CREATE TABLE IF NOT EXISTS receipts (
    id              SERIAL PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    transaction_id  INTEGER UNIQUE REFERENCES transactions(id) ON DELETE SET NULL,
    status          VARCHAR(10) NOT NULL DEFAULT 'processing'
                        CHECK (status IN ('processing', 'draft', 'failed', 'confirmed')),
    error           TEXT,                    -- why reading failed, shown to the user
    merchant        VARCHAR(150) NOT NULL DEFAULT '',
    receipt_date    DATE,
    total           NUMERIC(14, 2),
    -- Income-tax section the bill supports (India): 80C, 80D, 80G or HRA.
    tax_section     VARCHAR(10) CHECK (tax_section IN ('80C', '80D', '80G', 'HRA')),
    image_path      VARCHAR(100) NOT NULL,   -- file name under UPLOAD_DIR/receipts
    media_type      VARCHAR(50) NOT NULL,
    extracted       JSONB,                   -- raw OCR output, kept for re-parsing
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_receipts_date ON receipts (receipt_date);

CREATE TABLE IF NOT EXISTS receipt_items (
    id          SERIAL PRIMARY KEY,
    receipt_id  INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    product_id  INTEGER REFERENCES products(id) ON DELETE SET NULL,
    raw_name    VARCHAR(255) NOT NULL,
    quantity    NUMERIC(10, 3) NOT NULL CHECK (quantity > 0),
    pack_size   NUMERIC(12, 3) NOT NULL CHECK (pack_size > 0),
    line_total  NUMERIC(14, 2) NOT NULL CHECK (line_total >= 0)
);
CREATE INDEX IF NOT EXISTS idx_receipt_items_product ON receipt_items (product_id);
CREATE INDEX IF NOT EXISTS idx_receipt_items_raw_name ON receipt_items (lower(raw_name));

-- Official CPI by month, entered by hand, to compare against the
-- household's own basket.
CREATE TABLE IF NOT EXISTS cpi_reference (
    month  CHAR(7) PRIMARY KEY CHECK (month ~ '^\d{4}-(0[1-9]|1[0-2])$'),
    value  NUMERIC(10, 2) NOT NULL CHECK (value > 0)
);

-- Savings goals and yearly-bill pots (same as migrations/003).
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

-- Starter categories/sources so the app isn't empty on first login.
-- Household members can edit or delete these freely afterward.
INSERT INTO categories (name, type, icon, color, essential) VALUES
    ('Groceries', 'expense', 'cart', '#f97316', TRUE),
    ('Rent', 'expense', 'home', '#ef4444', TRUE),
    ('Utilities', 'expense', 'bolt', '#eab308', TRUE),
    ('Dining Out', 'expense', 'utensils', '#f59e0b', FALSE),
    ('Transport', 'expense', 'car', '#3b82f6', TRUE),
    ('Healthcare', 'expense', 'pill', '#ec4899', TRUE),
    ('Entertainment', 'expense', 'film', '#a855f7', FALSE),
    ('Shopping', 'expense', 'bag', '#14b8a6', FALSE),
    ('Subscriptions', 'expense', 'repeat', '#8b5cf6', FALSE),
    ('Other Expense', 'expense', 'box', '#64748b', TRUE),
    ('Salary', 'income', 'briefcase', '#22c55e', TRUE),
    ('Freelance', 'income', 'laptop', '#06b6d4', TRUE),
    ('Interest', 'income', 'bank', '#84cc16', TRUE),
    ('Other Income', 'income', 'plus', '#10b981', TRUE)
ON CONFLICT (name, type) DO NOTHING;

INSERT INTO payment_sources (name, kind, running_balance) VALUES
    ('Cash', 'cash', 0),
    ('Primary Bank Account', 'bank_account', 0),
    ('Credit Card', 'credit_card', 0),
    ('UPI', 'upi', 0)
ON CONFLICT (name) DO NOTHING;
