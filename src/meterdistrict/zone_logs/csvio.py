import csv
from datetime import datetime, timezone
from math import isfinite
from unicodedata import normalize

from .contracts import DistrictWatch, NightFlowReceipt
from ..settings import SIGNALS, COHORTS, CLASSIFIER

FIELDS = tuple(field[0] for field in SIGNALS)
BASE_FIELDS = (
    'key', 'revision', 'area', 'cohort', 'observed_at', 'received_at', 'due_at',
    'demand', 'impact', 'locked', 'clearance', 'phase',
)
READING_FIELDS = (*BASE_FIELDS, *FIELDS)
RECEIPT_FIELDS = ('key', 'revision', 'confirmed_at', 'received_at', 'value')


NATIVE_READING_COLUMNS = ('survey_order', 'logger_revision', 'pressure_sector', 'customer_class', 'sample_clock', 'dispatch_received', 'stop_service_limit', 'required_teams', 'water_loss_rank', 'live_flow_test', 'quiet_window', 'night_stage') + FIELDS
NATIVE_RECEIPT_COLUMNS = ('survey_order', 'logger_revision', 'verified_at', 'logger_uploaded', 'excess_flow')


def instant(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip())
    if value.utcoffset() is None:
        raise ValueError('timezone_required')
    return value.astimezone(timezone.utc)


def unsigned(text: str, low: int, high: int, label: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(label) from exc
    if not low <= value <= high:
        raise ValueError(label)
    return value


def flag(token: str) -> bool:
    value = token.strip().lower()
    if value not in {'yes', 'no'}:
        raise ValueError('invalid_flag')
    return value == 'yes'


def number(raw: str) -> float:
    value = float(normalize('NFKC', raw.strip()))
    if not isfinite(value):
        raise ValueError('nonfinite_measurement')
    return value


def _reading_cells(row):
    mapped = {}
    for input_name, native_name in zip(READING_FIELDS, NATIVE_READING_COLUMNS, strict=True):
        mapped[native_name] = row[input_name]
    return mapped


def _result_cells(row):
    return {
        'survey_order': row['key'],
        'logger_revision': row['revision'],
        'verified_at': row['confirmed_at'],
        'logger_uploaded': row['received_at'],
        'excess_flow': row['value'],
    }


def _signal(token, label, low, high):
    text = token.strip()
    if text in ('', 'NA', 'NULL'):
        return None
    measured = number(text)
    if low <= measured <= high:
        return measured
    raise ValueError(f'outside_range:{label}')


def parse_district_watch(row: dict[str, str]) -> DistrictWatch:
    cells = row if 'survey_order' in row else _reading_cells(row)
    key, pressure_sector = cells['survey_order'].strip(), cells['pressure_sector'].strip()
    if not key or not pressure_sector or len(key) > 48 or any(c in key for c in '\r\n\t'):
        raise ValueError('invalid_ticket_key')
    night_stage = cells['night_stage']
    if night_stage not in {'history', 'current'}:
        raise ValueError('invalid_phase')
    district_watch_observed, district_watch_received, due = (instant(cells[name]) for name in ('sample_clock', 'dispatch_received', 'stop_service_limit'))
    if district_watch_received < district_watch_observed or due <= district_watch_observed:
        raise ValueError('invalid_date_order')
    min_flow = _signal(row['min_flow'], 'min_flow', 2.0, 65.0)
    pressure_delta = _signal(row['pressure_delta'], 'pressure_delta', 3.0, 55.0)
    pipe_years = _signal(row['pipe_years'], 'pipe_years', 1.0, 38.0)
    customer_class = cells['customer_class'].strip()
    if not customer_class:
        raise ValueError('missing_cohort')
    if night_stage == 'history' and customer_class not in COHORTS:
        raise ValueError('unknown_training_cohort')
    return DistrictWatch(
        key=key, logger_revision=unsigned(cells['logger_revision'], 1, 999, 'invalid_revision'),
        pressure_sector=pressure_sector, customer_class=customer_class, sample_clock=district_watch_observed, dispatch_received=district_watch_received, stop_service_limit=due,
        values=(min_flow, pressure_delta, pipe_years), required_teams=unsigned(cells['required_teams'], 1, 24, 'invalid_demand'),
        water_loss_rank=unsigned(cells['water_loss_rank'], 1, 9, 'invalid_impact'), live_flow_test=flag(cells['live_flow_test']),
        quiet_window=flag(cells['quiet_window']), night_stage=night_stage,
    )


def parse_night_flow_receipt(row: dict[str, str]) -> NightFlowReceipt:
    cells = row if 'survey_order' in row else _result_cells(row)
    key = cells['survey_order'].strip()
    confirmed, district_watch_received = (instant(cells[field]) for field in ('verified_at', 'logger_uploaded'))
    value = number(cells['excess_flow'])
    if not key or district_watch_received < confirmed or value < 0 or (CLASSIFIER and value not in (0, 1)):
        raise ValueError('invalid_receipt')
    return NightFlowReceipt(key, unsigned(cells['logger_revision'], 1, 999, 'invalid_revision'), confirmed, district_watch_received, value)


def district_watch_csv_stream(lines, district_watch_columns):
    reader = csv.DictReader(lines, strict=True)
    if not reader.fieldnames:
        raise ValueError('empty_file')
    reader.fieldnames[0] = reader.fieldnames[0].lstrip('\ufeff')
    fields = reader.fieldnames
    if len(fields) != len(set(fields)):
        raise ValueError('invalid_header')
    native = NATIVE_READING_COLUMNS if district_watch_columns == READING_FIELDS else NATIVE_RECEIPT_COLUMNS
    if set(fields) not in (set(native), set(district_watch_columns)):
        raise ValueError('invalid_header')
    return reader


def district_watch_layout_matches(row):
    return None not in row and all(value is not None for value in row.values())


def inbound_key(row):
    return row.get('survey_order') or row.get('key') or ''
