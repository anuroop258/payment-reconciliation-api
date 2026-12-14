"""Real integration tests. Only run against explicitly designated disposable DB."""
import os
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import db

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.getenv('PAYMENT_TEST_DB')!='1' or not os.getenv('DATABASE_URL'), reason='Requires disposable PostgreSQL (PAYMENT_TEST_DB=1)')]
DAY='2026-01-01'
EVENT=dict(event_id='e1',payment_id='p1',amount_minor=50000,currency='INR',settlement_date=DAY)

@pytest.fixture(autouse=True)
def isolated_db():
    db.initialize()
    def clear():
        with db.connect() as conn:
            conn.execute('TRUNCATE payment_events, payments, reconciliation_runs')
    clear()
    yield
    clear()

@pytest.fixture
def client():
    return TestClient(app)

def test_replay_and_distinct_event_same_payment(client):
    assert client.post('/payments/events',json=EVENT).status_code==201
    before=client.get(f'/payments/totals/{DAY}').json()
    for _ in range(10):
        assert client.post('/payments/events',json=EVENT).json()['status']=='duplicate_event'
    assert client.post('/payments/events',json={**EVENT,'event_id':'e2'}).json()['status']=='duplicate_payment'
    assert client.get(f'/payments/totals/{DAY}').json()==before
    assert before['gross_payment_totals_minor']=={'INR':50000}
    with db.connect() as conn:
        assert conn.execute('SELECT count(*) FROM payment_events').fetchone()[0]==2

@pytest.mark.parametrize('field,value',[('amount_minor',50001),('currency','USD'),('settlement_date','2026-01-02'),('payment_id','p2')])
def test_conflicting_event_rolls_back(client,field,value):
    assert client.post('/payments/events',json=EVENT).status_code==201
    assert client.post('/payments/events',json={**EVENT,field:value}).status_code==409
    with db.connect() as conn:
        assert conn.execute('SELECT count(*) FROM payment_events').fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM payments').fetchone()[0]==1

def test_conflicting_payment_rolls_back_event(client):
    client.post('/payments/events',json=EVENT)
    assert client.post('/payments/events',json={**EVENT,'event_id':'e2','amount_minor':20}).status_code==409
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM payment_events WHERE event_id='e2'").fetchone()[0]==0

@pytest.mark.parametrize('distinct',[False,True])
def test_concurrent_duplicate_requests(client,distinct):
    def send(i):
        return client.post('/payments/events',json={**EVENT,'event_id':f'e{i}' if distinct else 'e1'}).status_code
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses=list(pool.map(send,range(32)))
    assert statuses.count(201)==1 and statuses.count(200)==31
    assert client.get(f'/payments/totals/{DAY}').json()['gross_payment_totals_minor']=={'INR':50000}

def test_reconciliation_and_audit_snapshot(client):
    for i in range(1,5):
        assert client.post('/payments/events',json={**EVENT,'event_id':f'e{i}','payment_id':f'p{i}','settlement_date':DAY if i<4 else '2026-01-02'}).status_code==201
    raw=b'payment_id,amount_minor,currency\np1,50000,INR\np2,49999,INR\np5,300,INR\n'
    r=client.post(f'/reconciliations/{DAY}',files={'file':('s.csv',raw)})
    assert r.status_code==201
    report=r.json()
    assert report['counts']=={'MATCHED':1,'AMOUNT_MISMATCH':1,'MISSING_SETTLEMENT':1,'UNMATCHED_SETTLEMENT':1,'CURRENCY_MISMATCH':0}
    assert client.get('/reconciliation-runs/'+report['run_id']).json()==report
    client.post('/payments/events',json={**EVENT,'event_id':'e5','payment_id':'p5'})
    assert client.get('/reconciliation-runs/'+report['run_id']).json()==report
    assert client.post(f'/reconciliations/{DAY}',files={'file':('s.csv',b'bad')}).status_code==422
    with db.connect() as conn:
        assert conn.execute('SELECT count(*) FROM reconciliation_runs').fetchone()[0]==1
