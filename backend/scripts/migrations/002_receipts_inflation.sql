-- Receipt scanning (OCR) + per-item inflation tracking.
--
-- init.sql only runs on an empty data volume, so an existing database
-- needs this applied once by hand:
--
--   docker exec -i shared-postgres psql -U finance_db_user -d finance_db \
--     < backend/scripts/migrations/002_receipts_inflation.sql
--
-- Safe to re-run: every step checks before it creates.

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
