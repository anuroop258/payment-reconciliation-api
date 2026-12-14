from datetime import date
import pytest
from pydantic import ValidationError
from app.core import PaymentEvent, Record, BadCSV, parse_csv, reconcile

HEADER = b'payment_id,amount_minor,currency\n'

@pytest.mark.parametrize('line', [b'p,1,INR\n', b'p-2,1000000000000,USD\n', b'abc:1,00002,EUR\n', b'"p",12,INR\r\n'])
def test_valid_csv(line):
    assert len(parse_csv(HEADER+line)) == 1

@pytest.mark.parametrize('line', [b'p,0,INR', b'p,-1,INR', b'p,1.2,INR', b'p,1e3,INR', b'p,1000000000001,INR', b'p,1,inr', b'p,1,IN', b'p,1,INRR', b'p,1,123', b'p,1, INR', b',1,INR', b'p q,1,INR', b'p,1', b'p,1,INR,x', b'p,1,INR\np,2,INR', b'\xff,1,INR', b'"p,1,INR', b'p,,INR', b'p,True,INR', b'p,+1,INR', b'p,1,INR\n\n'])
def test_invalid_csv(line):
    with pytest.raises(BadCSV):
        parse_csv(HEADER+line)

@pytest.mark.parametrize('raw', [b'', b'id,amount,currency\n', b'currency,payment_id,amount_minor\n', b'x'*(8*1024*1024+1)])
def test_invalid_header_or_size(raw):
    with pytest.raises(BadCSV):
        parse_csv(raw)

def test_empty_csv():
    assert parse_csv(HEADER) == []

def test_bom():
    assert parse_csv(b'\xef\xbb\xbf'+HEADER+b'p,2,INR')[0].amount_minor == 2

def test_row_limit(monkeypatch):
    monkeypatch.setattr('app.core.MAX_ROWS', 1)
    with pytest.raises(BadCSV):
        parse_csv(HEADER+b'a,1,INR\nb,1,INR')

@pytest.mark.parametrize('field,value', [('amount_minor',0),('amount_minor',-1),('amount_minor',1.5),('amount_minor','2'),('amount_minor',True),('amount_minor',10**12+1),('event_id',''),('payment_id','a b'),('currency','inr'),('currency','AB'),('settlement_date','nope'),('unexpected',True)])
def test_event_validation(field,value):
    data=dict(event_id='e1',payment_id='p1',amount_minor=100,currency='INR',settlement_date='2026-01-01')
    data[field]=value
    with pytest.raises(ValidationError):
        PaymentEvent(**data)

@pytest.mark.parametrize('expected,actual,status', [([Record('a',100,'INR')],[Record('a',100,'INR')],'MATCHED'),([Record('a',100,'INR')],[],'MISSING_SETTLEMENT'),([],[Record('a',100,'INR')],'UNMATCHED_SETTLEMENT'),([Record('a',100,'INR')],[Record('a',101,'INR')],'AMOUNT_MISMATCH'),([Record('a',100,'INR')],[Record('a',100,'USD')],'CURRENCY_MISMATCH')])
def test_status(expected,actual,status):
    report=reconcile(expected,actual)
    assert report['counts'][status]==1
    assert sum(report['counts'].values())==1
    if status!='MATCHED':
        assert report['discrepancies'][0]['status']==status

@pytest.mark.parametrize('side',['expected','actual'])
def test_duplicate_keys(side):
    duplicate=[Record('a',1,'INR')]*2
    with pytest.raises(ValueError):
        reconcile(duplicate if side=='expected' else [],duplicate if side=='actual' else [])

def test_currency_totals_and_delta():
    r=reconcile([Record('a',100,'INR'),Record('b',50,'USD')],[Record('a',110,'INR'),Record('b',30,'EUR')])
    assert r['net_difference_minor']=={'EUR':30,'INR':10,'USD':-50}
    assert r['discrepancies'][0]['difference_minor']==10
    assert r['discrepancies'][1]['difference_minor'] is None

def test_empty_report():
    r=reconcile([],[])
    assert not r['discrepancies'] and sum(r['counts'].values())==0

def test_order_independent():
    a=[Record('z',1,'INR'),Record('a',2,'INR')]
    assert reconcile(a,[])==reconcile(a[::-1],[])
