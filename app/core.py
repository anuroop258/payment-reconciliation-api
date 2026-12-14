"""Pure, deterministic reconciliation rules. All amounts are integer minor units."""
import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, asdict
from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_AMOUNT = 10**12
MAX_ROWS = 100_000
MAX_BYTES = 8 * 1024 * 1024
Identifier = Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9_.:-]{1,100}$')]
Currency = Annotated[str, StringConstraints(pattern=r'^[A-Z]{3}$')]
Amount = Annotated[int, Field(strict=True, gt=0, le=MAX_AMOUNT)]

class PaymentEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: Identifier
    payment_id: Identifier
    amount_minor: Amount
    currency: Currency
    settlement_date: date

@dataclass(frozen=True)
class Record:
    payment_id: str
    amount_minor: int
    currency: str

class BadCSV(ValueError):
    pass

class Conflict(ValueError):
    pass


def parse_csv(raw: bytes) -> list[Record]:
    if len(raw) > MAX_BYTES:
        raise BadCSV('CSV exceeds 8 MiB')
    try:
        reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
        if next(reader, None) != ['payment_id', 'amount_minor', 'currency']:
            raise BadCSV('Required header: payment_id,amount_minor,currency')
        result, seen = [], set()
        for row in reader:
            if len(row) != 3:
                raise BadCSV(f'Line {reader.line_num}: expected three columns')
            key, amount, currency = row
            if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', key):
                raise BadCSV(f'Line {reader.line_num}: invalid payment_id')
            if not re.fullmatch(r'[0-9]{1,13}', amount) or not 0 < int(amount) <= MAX_AMOUNT:
                raise BadCSV(f'Line {reader.line_num}: invalid amount_minor')
            if not re.fullmatch(r'[A-Z]{3}', currency):
                raise BadCSV(f'Line {reader.line_num}: invalid currency')
            if key in seen:
                raise BadCSV(f'Line {reader.line_num}: duplicate settlement payment_id')
            seen.add(key)
            result.append(Record(key, int(amount), currency))
            if len(result) > MAX_ROWS:
                raise BadCSV('Too many CSV rows')
        return result
    except (UnicodeError, csv.Error) as exc:
        raise BadCSV('Invalid UTF-8 or malformed CSV') from exc


def reconcile(expected: list[Record], actual: list[Record]) -> dict:
    left, right = ({r.payment_id: r for r in rows} for rows in (expected, actual))
    if len(left) != len(expected) or len(right) != len(actual):
        raise ValueError('Duplicate payment keys are ambiguous')
    counts = dict.fromkeys(['MATCHED', 'MISSING_SETTLEMENT', 'AMOUNT_MISMATCH', 'CURRENCY_MISMATCH', 'UNMATCHED_SETTLEMENT'], 0)
    differences = []
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key)
        if a is None:
            status = 'UNMATCHED_SETTLEMENT'
        elif b is None:
            status = 'MISSING_SETTLEMENT'
        elif a.currency != b.currency:
            status = 'CURRENCY_MISMATCH'
        elif a.amount_minor != b.amount_minor:
            status = 'AMOUNT_MISMATCH'
        else:
            status = 'MATCHED'
        counts[status] += 1
        if status != 'MATCHED':
            differences.append({'payment_id': key, 'status': status,
                'expected': asdict(a) if a else None, 'actual': asdict(b) if b else None,
                'difference_minor': b.amount_minor-a.amount_minor if a and b and a.currency == b.currency else None})
    def totals(rows):
        c = Counter()
        for r in rows:
            c[r.currency] += r.amount_minor
        return dict(sorted(c.items()))
    e, a = totals(expected), totals(actual)
    return {'counts': counts, 'expected_count': len(expected), 'settlement_count': len(actual),
            'expected_totals_minor': e, 'settlement_totals_minor': a,
            'net_difference_minor': {c: a.get(c, 0)-e.get(c, 0) for c in sorted(e.keys() | a.keys())},
            'discrepancies': differences}
