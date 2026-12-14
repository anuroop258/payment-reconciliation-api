"""Deterministic labelled benchmark; PostgreSQL mode requires disposable DB."""
import argparse
import json
import os
import platform
import statistics
import time
from pathlib import Path
from datetime import date
from app.core import Record, PaymentEvent, parse_csv, reconcile

DAY=date(2026,1,1)

def fixture():
    expected=[Record(f'p{i:05}',50000,'INR') for i in range(10000)]
    rows=[]
    truth={}
    for i,r in enumerate(expected):
        if i<250:
            truth[r.payment_id]='MISSING_SETTLEMENT'
        elif i<400:
            truth[r.payment_id]='AMOUNT_MISMATCH'
            rows.append(Record(r.payment_id, r.amount_minor+100,'INR'))
        else:
            rows.append(r)
    for i in range(100):
        key=f'extra{i:03}'
        truth[key]='UNMATCHED_SETTLEMENT'
        rows.append(Record(key,50000,'INR'))
    raw=('payment_id,amount_minor,currency\n'+''.join(f'{r.payment_id},{r.amount_minor},{r.currency}\n' for r in rows)).encode()
    return expected,raw,truth

def scores(report,truth):
    found={x['payment_id']:x['status'] for x in report['discrepancies']}
    tp=sum(truth.get(k)==v for k,v in found.items())
    precision=tp/len(found) if found else 0
    recall=tp/len(truth)
    assert found==truth
    return {'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall),'counts':report['counts'], 'expected_totals_minor':report['expected_totals_minor']}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--postgres',action='store_true')
    p.add_argument('--output',default='benchmark.json')
    args=p.parse_args()
    expected,raw,truth=fixture()
    timings=[]
    for _ in range(5):
        start=time.perf_counter()
        report=reconcile(expected,parse_csv(raw))
        timings.append(time.perf_counter()-start)
    result={'environment':platform.platform(),'python':platform.python_version(), 'fixture_payments':len(expected),'labelled_discrepancies':len(truth),'core_parse_match_seconds_median':round(statistics.median(timings),6),**scores(report,truth),'postgres_validated':False}
    if args.postgres:
        if os.getenv('PAYMENT_TEST_DB')!='1' or not os.getenv('DATABASE_URL'):
            p.error('PostgreSQL mode requires PAYMENT_TEST_DB=1 and disposable DATABASE_URL')
        from app import db
        db.initialize()
        with db.connect() as conn:
            conn.execute('TRUNCATE payment_events,payments,reconciliation_runs')
            # Seed the dataset efficiently; ingestion tested separately.
            conn.execute("INSERT INTO payments(payment_id,amount_minor,currency,settlement_date) SELECT 'p'||lpad(i::text,5,'0'),50000,'INR',%s FROM generate_series(0,9999) i",(DAY,))
            conn.execute("INSERT INTO payment_events(event_id,payment_id,amount_minor,currency,settlement_date) SELECT 'e'||payment_id,payment_id,amount_minor,currency,settlement_date FROM payments")
        start=time.perf_counter()
        report=db.run_reconciliation(DAY,raw,parse_csv(raw))
        result.update(scores(report,truth),postgres_batch_seconds=round(time.perf_counter()-start,6))
        before=db.totals(DAY)
        latency=[]
        for r in expected[:5000]:
            start=time.perf_counter()
            assert db.ingest(PaymentEvent(event_id='e'+r.payment_id,payment_id=r.payment_id,amount_minor=r.amount_minor,currency=r.currency,settlement_date=DAY))=='duplicate_event'
            latency.append(time.perf_counter()-start)
        after=db.totals(DAY)
        assert before==after and before['payment_count']==10000
        result.update(postgres_validated=True,replayed_events=5000,duplicate_accounting_errors=0,replay_balance_delta_minor=0,db_replay_p95_ms=round(sorted(latency)[4749]*1000,3))
    Path(args.output).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    main()
