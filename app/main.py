from datetime import date
from uuid import UUID
from fastapi import FastAPI, HTTPException, UploadFile, File, Response
from app import db
from app.core import PaymentEvent, BadCSV, Conflict, parse_csv, MAX_BYTES

app = FastAPI(title='Payment Reconciliation API', version='1.0.0',
              description='Mock captured payments versus a daily gross settlement CSV.')

@app.get('/health')
def health():
    return {'status': 'ok'}

@app.post('/payments/events', status_code=201)
def payment_event(event: PaymentEvent, response: Response):
    try:
        status = db.ingest(event)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if status != 'accepted':
        response.status_code = 200
    return {'status': status, 'payment_id': event.payment_id}

@app.get('/payments/totals/{day}')
def payment_totals(day: date):
    return db.totals(day)

@app.post('/reconciliations/{day}', status_code=201)
def reconciliation(day: date, file: UploadFile = File(...)):
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, 'CSV exceeds 8 MiB')
    try:
        settlements = parse_csv(raw)
    except BadCSV as exc:
        raise HTTPException(422, str(exc)) from exc
    return db.run_reconciliation(day, raw, settlements)

@app.get('/reconciliation-runs/{run_id}')
def reconciliation_result(run_id: UUID):
    report = db.get_run(run_id)
    if report is None:
        raise HTTPException(404, 'Run not found')
    return report
