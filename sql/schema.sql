-- The whole database. Safe to run again: it only creates what is missing.
-- Money and quantities are NUMERIC, never floating point.

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT NOT NULL,
    gstin       TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS orders (
    order_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_number TEXT NOT NULL UNIQUE,  -- the shop's own number
    supplier_id  BIGINT NOT NULL REFERENCES suppliers,
    order_date   DATE NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('open', 'closed'))
);

CREATE TABLE IF NOT EXISTS order_lines (
    line_id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id           BIGINT NOT NULL REFERENCES orders,
    item_code          TEXT NOT NULL,   -- the shop's code
    supplier_item_code TEXT,            -- the supplier's code, if the shop knows it
    description        TEXT NOT NULL,
    quantity           NUMERIC NOT NULL CHECK (quantity > 0),
    unit               TEXT NOT NULL,
    unit_price         NUMERIC NOT NULL CHECK (unit_price >= 0),  -- before tax
    tax_rate           NUMERIC NOT NULL CHECK (tax_rate >= 0),    -- percent
    -- Optional conversion: one pack_unit holds pack_size piece_units.
    pack_unit          TEXT,
    piece_unit         TEXT,
    pack_size          NUMERIC CHECK (pack_size > 0),
    UNIQUE (order_id, item_code),
    CHECK (num_nulls(pack_unit, piece_unit, pack_size) IN (0, 3))
);

CREATE TABLE IF NOT EXISTS item_aliases (
    supplier_id   BIGINT NOT NULL REFERENCES suppliers,
    supplier_text TEXT NOT NULL,        -- the supplier's wording, in simplified form
    item_code     TEXT NOT NULL,
    confirmed_by  TEXT NOT NULL,
    confirmed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (supplier_id, supplier_text)
);

CREATE TABLE IF NOT EXISTS invoices (
    invoice_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_sha256    TEXT NOT NULL UNIQUE,
    file_name      TEXT NOT NULL,
    source_type    TEXT NOT NULL CHECK (source_type IN ('digital_pdf', 'scanned_pdf', 'image')),
    page_count     INTEGER NOT NULL,
    state          TEXT NOT NULL DEFAULT 'uploaded'
        CHECK (state IN ('uploaded', 'reading', 'cleared', 'needs_review', 'approved', 'rejected')),
    version        INTEGER NOT NULL DEFAULT 1,  -- goes up with every change to the values
    supplier_name  TEXT,
    supplier_gstin TEXT,
    buyer_gstin    TEXT,
    invoice_number TEXT,
    invoice_date   DATE,
    order_number   TEXT,
    taxable_total  NUMERIC,
    cgst_total     NUMERIC,
    sgst_total     NUMERIC,
    igst_total     NUMERIC,
    other_charges  NUMERIC,                -- freight, packing and similar, before tax
    other_charges_tax_rate NUMERIC,        -- percent
    round_off      NUMERIC,
    grand_total    NUMERIC,
    -- Worked out by code from the values above.
    supplier_id    BIGINT REFERENCES suppliers,
    order_id       BIGINT REFERENCES orders,
    financial_year TEXT,                -- such as 2026-27
    invoice_key    TEXT,                -- the number without case, spaces or punctuation
    unconfirmed    TEXT[] NOT NULL DEFAULT '{}',  -- important values not found in the PDF's text
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The last guard against accepting one bill twice, even at the same moment.
-- Rejected invoices are left out so a corrected bill can be sent again.
CREATE UNIQUE INDEX IF NOT EXISTS one_accepted_invoice
    ON invoices (supplier_id, financial_year, invoice_key)
    WHERE state IN ('cleared', 'approved');

CREATE TABLE IF NOT EXISTS invoice_lines (
    invoice_id       BIGINT NOT NULL REFERENCES invoices,
    line_number      INTEGER NOT NULL,
    item_code        TEXT,
    description      TEXT,
    hsn              TEXT,
    quantity         NUMERIC,
    unit             TEXT,
    unit_price       NUMERIC,
    discount_percent NUMERIC,           -- a discount is printed as a percent or an amount
    discount_amount  NUMERIC,
    taxable_amount   NUMERIC,
    tax_rate         NUMERIC,
    order_line_id    BIGINT REFERENCES order_lines,
    match_method     TEXT CHECK (match_method IN ('code', 'alias')),
    PRIMARY KEY (invoice_id, line_number)
);

CREATE TABLE IF NOT EXISTS readings (
    reading_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id     BIGINT NOT NULL REFERENCES invoices,
    raw_output     TEXT,                -- exactly what the model returned, never changed
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    duration_ms    INTEGER,
    error          TEXT,
    recorded       BOOLEAN NOT NULL,    -- true if replayed from a saved response
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A passed check has one row. A failed check has one row for each problem found.
CREATE TABLE IF NOT EXISTS check_results (
    result_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id        BIGINT NOT NULL REFERENCES invoices,
    invoice_version   INTEGER NOT NULL,
    check_name        TEXT NOT NULL,
    passed            BOOLEAN NOT NULL,
    reason            TEXT NOT NULL,
    amount_difference NUMERIC,          -- positive means the shop would pay too much
    line_number       INTEGER,          -- empty for a problem with the whole invoice
    field             TEXT              -- the value the problem is shown beside
);
CREATE INDEX IF NOT EXISTS check_results_by_invoice ON check_results (invoice_id, invoice_version);

CREATE TABLE IF NOT EXISTS jobs (
    job_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id   BIGINT NOT NULL UNIQUE REFERENCES invoices,
    status       TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'done', 'failed')),
    attempts     INTEGER NOT NULL DEFAULT 0,
    run_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_until TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS audit_log (
    event_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id BIGINT REFERENCES invoices,  -- empty for events such as an order import
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    before     JSONB,
    after      JSONB,
    reason     TEXT
);

CREATE OR REPLACE FUNCTION refuse_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'The audit log can only be added to, not changed (% refused)', TG_OP;
END $$;

-- A database administrator could still remove this trigger. It stops the app and mistakes, not an attacker.
CREATE OR REPLACE TRIGGER audit_log_is_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change();
