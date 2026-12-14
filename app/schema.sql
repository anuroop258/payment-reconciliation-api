CREATE TABLE IF NOT EXISTS payments (
    payment_id text PRIMARY KEY,
    amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND 1000000000000),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    settlement_date date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS payments_settlement_date_idx ON payments(settlement_date);
CREATE TABLE IF NOT EXISTS payment_events (
    event_id text PRIMARY KEY,
    payment_id text NOT NULL REFERENCES payments(payment_id) DEFERRABLE INITIALLY DEFERRED,
    amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND 1000000000000),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    settlement_date date NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS reconciliation_runs (
    run_id uuid PRIMARY KEY,
    settlement_date date NOT NULL,
    csv_sha256 text NOT NULL,
    report jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
