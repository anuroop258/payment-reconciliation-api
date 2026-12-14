# Payment Reconciliation API

A focused fintech backend built with Python, FastAPI, PostgreSQL and pytest. It ingests mock captured payment events, matches them against a daily gross settlement CSV, flags exceptions, and prevents duplicate deliveries from increasing gross payment totals.

## Verified results

| Metric | Locally measured |
|---|---:|
| Synthetic expected payments | 10,000 |
| Synthetic gross payment volume | INR 5,000,000 |
| Planted discrepancies correctly classified | 500 / 500 |
| Discrepancy precision / recall / F1 | 100% / 100% / 100% |
| Median CSV parsing + matching (5 runs) | 29.492 ms |
| Core and HTTP-contract tests | 66 passed |
| PostgreSQL integration tests | 9 skipped (database unavailable locally) |
| Reconciliation core + HTTP layer coverage | 100% each |
| Overall application statement coverage | 80% |

Results are from the deterministic synthetic dataset, not production data. Core runtime excludes database and HTTP overhead. See [benchmark evidence](evidence/local-benchmark.json), [test results](evidence/local-test-results.xml), and [coverage](evidence/coverage.json). The CI workflow tests actual PostgreSQL concurrency, rollback, duplicate replay, audit persistence, and measures 5,000 replays. Do not claim these database results until CI has passed.

## Quick start

Requires Docker Desktop (or Docker Engine with Compose).

```sh
docker compose up --build -d
```

Open http://localhost:8000/docs for interactive Swagger documentation. The API binds to localhost, and the database is not exposed on the host. The Compose password is a demo-only value. Do not deploy this public-facing without authentication, secure configuration and request limits.

### Demo (PowerShell)

```powershell
$base = 'http://localhost:8000'
$event = @{event_id='evt1';payment_id='p1';amount_minor=50000;currency='INR';settlement_date='2026-01-01'} | ConvertTo-Json
Invoke-RestMethod -Uri "$base/payments/events" -Method Post -ContentType 'application/json' -Body $event
# Replay the exact event; returns duplicate_event, with unchanged gross total.
Invoke-RestMethod -Uri "$base/payments/events" -Method Post -ContentType 'application/json' -Body $event
foreach ($i in 2,3) {
  $body = @{event_id="evt$i";payment_id="p$i";amount_minor=50000;currency='INR';settlement_date='2026-01-01'} | ConvertTo-Json
  Invoke-RestMethod -Uri "$base/payments/events" -Method Post -ContentType 'application/json' -Body $body
}
Invoke-RestMethod "$base/payments/totals/2026-01-01"
curl.exe -X POST "$base/reconciliations/2026-01-01" -F "file=@examples/settlement.csv"
```

Expected: three distinct payments totaling 150,000 minor units (INR 1,500); p1 matches; p2 amount differs; p3 missing; p4 settlement has no corresponding expected payment. Re-running the reconciliation records a new immutable report; it never modifies the payments.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Process liveness |
| POST | `/payments/events` | Accept event; 201 new, 200 duplicate, 409 conflicting ID |
| GET | `/payments/totals/{day}` | Count and gross totals, grouped by currency |
| POST | `/reconciliations/{day}` | Multipart file upload; validate, reconcile, persist report |
| GET | `/reconciliation-runs/{run_id}` | Retrieve immutable result snapshot |

CSV header: `payment_id,amount_minor,currency`. IDs are case-sensitive; amounts are positive integer minor units (paise for INR, cents for USD); currency uses three uppercase letters. The date in the URL is the **expected settlement date**, not the capture date. Empty settlement files with a valid header are allowed and report all expected payments missing. Duplicate CSV identifiers and malformed amounts reject the entire upload. Amounts across currencies are never aggregated into a single total. Files are limited to 8 MiB and 100,000 records at application level.

## Architecture and correctness

- `payments` stores one immutable captured-payment record per payment ID. `payment_events` stores one record per delivery event ID, with a deferred foreign key to its payment. Both inserts execute in the same PostgreSQL transaction. Unique constraints and `INSERT ... ON CONFLICT DO NOTHING` enforce concurrency-safe idempotency; inconsistent reuse is rejected and rolled back. Distinct event IDs for an unchanged payment are recorded without a second financial record.
- Gross payment totals are calculated from unique payments instead of a separately incremented counter. No floating-point amounts enter the financial calculations.
- The matcher indexes both datasets by payment ID and sorts the union for deterministic output. It distinguishes matched, missing settlement, amount mismatch, currency mismatch, and unmatched settlement. Time complexity O(n log n) due to sorting, space O(n).
- Reconciliation reads a single database snapshot of the selected day's payments. Each report records a UUID, date, SHA-256 of the uploaded CSV, exact counts, exception details and per-currency totals. Reports remain unchanged when payments arrive later. Reconcile again after the cutoff or late arrivals.

## Run tests

```sh
pip install -r requirements.txt
pytest -q --cov=app --cov-report=term-missing
python -m scripts.benchmark --output benchmark.json
```

To run PostgreSQL tests and benchmark in the Compose environment, use a **separate disposable database**. These commands create a test database and truncate test tables, never use a real financial database:

```sh
docker compose exec db createdb -U payments payments_test
docker compose run --rm -e PAYMENT_TEST_DB=1 -e DATABASE_URL=postgresql://payments:demo_local_only@db:5432/payments_test api pytest -q --cov=app --cov-report=term-missing
docker compose run --rm -e PAYMENT_TEST_DB=1 -e DATABASE_URL=postgresql://payments:demo_local_only@db:5432/payments_test api python -m scripts.benchmark --postgres
```

The GitHub Actions workflow uses an isolated PostgreSQL 16 service and uploads JSON metrics, JUnit results and coverage. The full benchmark seeds 10,000 unique payments, reconciles a labelled CSV, and replays 5,000 events through the database ingestion function. API concurrency and duplicate deliveries are separately covered by integration tests. DB replay p95 is measured at the ingestion function (not HTTP p95). Target full-batch latency <3 seconds and overall coverage ≥95%; these are targets, not measured local claims.

## Scope and design references

This is a portfolio demonstration, not a production payment gateway or accounting ledger. It assumes a single merchant, one successful capture per globally unique payment ID, one settlement row per payment, and gross settlements with no fees, refunds, partial captures, FX, chargebacks or grouped payouts. It does not initiate payments or store cardholder data. Authentication, signature verification, a real ledger, database migrations, connection pooling, multi-tenant controls and production operations are out of scope.

- [Stripe payout reconciliation](https://support.stripe.com/questions/find-what-transactions-were-included-in-or-impacted-a-payout-amount): source of the daily report concept.
- [Stripe duplicate webhook handling](https://docs.stripe.com/webhooks#handle-duplicate-events): event and business-object deduplication.
- [PostgreSQL INSERT](https://www.postgresql.org/docs/16/sql-insert.html): database conflict handling.
- [Hyperswitch reconciliation](https://github.com/juspay/hyperswitch-reconciliation): full-featured industry alternative with more complex matching and ingestion; deliberately not replicated in this small API.
- [OpenRecon](https://github.com/Naresh-Paturi-Community/openrecon): existing exact/heuristic matching CLI; the portfolio goal here is persistent event ingestion and API/database correctness, not replacing mature recon engines.

## Resume bullets supported by local evidence

- Developed a FastAPI payment reconciliation service backed by PostgreSQL, with deterministic settlement matching, exception reporting and auditable report snapshots.
- Correctly classified 500 planted discrepancies across 10,000 synthetic payments totaling INR 50 lakh, achieving 100% precision and recall in a controlled benchmark.
- Implemented transactional idempotency using unique event and payment IDs, and authored concurrency and replay tests to verify duplicate events cannot inflate gross payment totals.
- Passed 66 local pytest tests, achieving 100% statement coverage of matching and HTTP route modules; configured PostgreSQL integration tests and benchmark automation in GitHub Actions.

Update the last two bullets with measured database results after CI passes. Do not present target or skipped results as completed validation.
