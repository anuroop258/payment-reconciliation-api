import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import db
from app.core import Conflict

client=TestClient(app)
EVENT=dict(event_id='e1',payment_id='p1',amount_minor=100,currency='INR',settlement_date='2026-01-01')

@pytest.mark.parametrize('status,code',[('accepted',201),('duplicate_event',200),('duplicate_payment',200)])
def test_event_response(monkeypatch,status,code):
    monkeypatch.setattr(db,'ingest',lambda e: status)
    r=client.post('/payments/events',json=EVENT)
    assert r.status_code==code and r.json()['status']==status

def test_conflict(monkeypatch):
    def fail(e): raise Conflict('conflict')
    monkeypatch.setattr(db,'ingest',fail)
    assert client.post('/payments/events',json=EVENT).status_code==409

def test_invalid_event():
    assert client.post('/payments/events',json={**EVENT,'amount_minor':0}).status_code==422

def test_bad_upload():
    assert client.post('/reconciliations/2026-01-01',files={'file':('x.csv',b'wrong')}).status_code==422

def test_large_upload():
    assert client.post('/reconciliations/2026-01-01',files={'file':('x.csv',b'x'*(8*1024*1024+1))}).status_code==413

def test_good_upload(monkeypatch):
    monkeypatch.setattr(db,'run_reconciliation',lambda day,raw,records: {'size':len(records),'day':day.isoformat()})
    r=client.post('/reconciliations/2026-01-01',files={'file':('x.csv',b'payment_id,amount_minor,currency\np,1,INR')})
    assert r.status_code==201 and r.json()=={'size':1,'day':'2026-01-01'}

def test_totals(monkeypatch):
    monkeypatch.setattr(db,'totals',lambda day: {'payment_count':1})
    assert client.get('/payments/totals/2026-01-01').json()=={'payment_count':1}

@pytest.mark.parametrize('report,code',[(None,404),({'counts':{}},200)])
def test_run(monkeypatch,report,code):
    monkeypatch.setattr(db,'get_run',lambda run_id:report)
    assert client.get('/reconciliation-runs/00000000-0000-0000-0000-000000000001').status_code==code

def test_health_and_validation():
    assert client.get('/health').json()=={'status':'ok'}
    assert client.get('/payments/totals/not-a-date').status_code==422
    assert client.get('/reconciliation-runs/nope').status_code==422
