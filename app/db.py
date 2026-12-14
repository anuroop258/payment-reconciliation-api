"""PostgreSQL persistence; no check-then-insert race or mutable revenue counter."""
import os
from pathlib import Path
from uuid import uuid4
from hashlib import sha256
from app.core import PaymentEvent, Record, Conflict, reconcile


def connect():
    import psycopg
    return psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5)


def initialize():
    with connect() as conn:
        conn.execute(Path(__file__).with_name('schema.sql').read_text())


def ingest(event: PaymentEvent) -> str:
    values = (event.payment_id, event.amount_minor, event.currency, event.settlement_date)
    with connect() as conn:
        inserted = conn.execute('''INSERT INTO payment_events
            (event_id,payment_id,amount_minor,currency,settlement_date)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (event_id) DO NOTHING RETURNING event_id''',
            (event.event_id, *values)).fetchone()
        if not inserted:
            prior = conn.execute('''SELECT payment_id,amount_minor,currency,settlement_date
                FROM payment_events WHERE event_id=%s''', (event.event_id,)).fetchone()
            if prior != values:
                raise Conflict('event_id reused with different payload')
            return 'duplicate_event'
        created = conn.execute('''INSERT INTO payments(payment_id,amount_minor,currency,settlement_date)
            VALUES (%s,%s,%s,%s) ON CONFLICT (payment_id) DO NOTHING RETURNING payment_id''', values).fetchone()
        if not created:
            prior = conn.execute('''SELECT payment_id,amount_minor,currency,settlement_date
                FROM payments WHERE payment_id=%s''', (event.payment_id,)).fetchone()
            if prior != values:
                raise Conflict('payment_id reused with different financial details')
            return 'duplicate_payment'
        return 'accepted'


def totals(day):
    with connect() as conn:
        rows = conn.execute('''SELECT currency,count(*),sum(amount_minor) FROM payments
            WHERE settlement_date=%s GROUP BY currency ORDER BY currency''', (day,)).fetchall()
    return {'settlement_date': day.isoformat(), 'payment_count': sum(r[1] for r in rows),
            'gross_payment_totals_minor': {r[0]: int(r[2]) for r in rows}}


def run_reconciliation(day, raw, settlements):
    from psycopg.types.json import Jsonb
    run_id = str(uuid4())
    with connect() as conn:
        rows = conn.execute('''SELECT payment_id,amount_minor,currency FROM payments
            WHERE settlement_date=%s''', (day,)).fetchall()
        report = reconcile([Record(*r) for r in rows], settlements)
        report.update(run_id=run_id, settlement_date=day.isoformat(), csv_sha256=sha256(raw).hexdigest())
        conn.execute('''INSERT INTO reconciliation_runs(run_id,settlement_date,csv_sha256,report)
            VALUES (%s,%s,%s,%s)''', (run_id,day,report['csv_sha256'],Jsonb(report)))
    return report


def get_run(run_id):
    with connect() as conn:
        row = conn.execute('SELECT report FROM reconciliation_runs WHERE run_id=%s', (run_id,)).fetchone()
    return row[0] if row else None
