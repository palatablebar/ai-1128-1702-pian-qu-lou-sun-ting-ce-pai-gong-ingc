import csv
import io
from datetime import timedelta

import pytest

from meterdistrict.zone_logs.csvio import READING_FIELDS, RECEIPT_FIELDS, instant, parse_district_watch
from meterdistrict.zone_logs.service import import_night_flow_receipts, import_district_watchs
from meterdistrict.settings import SIGNALS


def rows_text(records, fields=READING_FIELDS):
    result = io.StringIO(newline='')
    writer = csv.DictWriter(result, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    writer.writerows(records)
    return result.getvalue()


def csv_record(ticket):
    data = {name: value for name, value in zip(
        ('key','revision','area','cohort','observed_at','received_at','due_at','demand','impact','locked','clearance','phase'),
        (ticket.key, ticket.logger_revision, ticket.pressure_sector, ticket.customer_class, ticket.sample_clock, ticket.dispatch_received,
         ticket.stop_service_limit, ticket.required_teams, ticket.water_loss_rank, ticket.live_flow_test, ticket.quiet_window, ticket.night_stage), strict=True)}
    for field in ['observed_at', 'received_at', 'due_at']:
        data[field] = data[field].isoformat()
    for field in ['locked', 'clearance']:
        data[field] = 'yes' if data[field] else 'no'
    for (field, *_), value in zip(SIGNALS, ticket.values, strict=True):
        data[field] = '' if value is None else str(value)
    return {key: str(value) for key, value in data.items()}


def test_utf8_header_and_retry_preserve_identity(visible):
    fields = csv_record(visible)
    result = import_district_watchs('\ufeff' + rows_text([fields, fields]))
    assert result.records == (visible,)
    assert len(result.district_watch_rejections) == 0
    assert result.district_watch_retries == 1


def test_conflicting_revision_does_not_restore_old_version(visible):
    fields = csv_record(visible)
    changes = {'revision': '3'}
    packet = [fields, fields | changes, fields | changes | {'impact': '1'}]
    result = import_district_watchs(rows_text(packet))
    assert not result.records
    assert [failure.line for failure in result.district_watch_rejections] == [3, 4]
    assert {failure.reason for failure in result.district_watch_rejections} == {'conflicting_revision'}


def test_missing_reading_and_zero_are_distinct(visible):
    fields = csv_record(visible)
    signal, _, low, _ = SIGNALS[0]
    missing = parse_district_watch(fields | {signal: 'NA'})
    low_edge = parse_district_watch(fields | {signal: str(low)})
    assert missing.values[0] is None
    assert low_edge.values[0] == low
    assert low_edge.values != missing.values


@pytest.mark.parametrize('token', ['NaN', 'inf', '-inf', '999999999'])
def test_nonfinite_or_outside_range_quarantines_only_bad_row(visible, token):
    fields = csv_record(visible)
    signal = SIGNALS[0][0]
    payload = rows_text([fields, fields | {'key': '<异常行>', signal: token}])
    result = import_district_watchs(payload)
    assert result.records == (visible,)
    assert len(result.district_watch_rejections) == 1
    assert result.district_watch_rejections[0].key == '<异常行>'


def test_timezone_is_required_and_offsets_reconcile():
    with pytest.raises(ValueError, match='timezone_required'):
        instant('2026-07-06T12:00:00')
    assert instant('2026-07-06T12:00:00+08:00') == instant('2026-07-06T04:00:00Z')


def test_headers_disallow_duplicate_columns(visible):
    invalid = ','.join([*READING_FIELDS[:-1], READING_FIELDS[0]])
    with pytest.raises(ValueError, match='invalid_header'):
        import_district_watchs(invalid + '\n')


def test_receipt_before_confirmation_is_isolated(visible):
    base = {'key': visible.key, 'revision': '1', 'value': '1',
            'received_at': visible.dispatch_received.isoformat(), 'confirmed_at': visible.sample_clock.isoformat()}
    future_confirmation = (visible.dispatch_received + timedelta(minutes=1)).isoformat()
    night_flow_receipts, errors = import_night_flow_receipts(rows_text([base, base | {'confirmed_at': future_confirmation}], RECEIPT_FIELDS))
    assert len(night_flow_receipts) == 1
    assert night_flow_receipts[0].value == 1
    assert errors[0].reason == 'invalid_receipt'


@pytest.mark.parametrize('bad', ['minus', '0', '-2', '999'])
def test_demand_contract_rejects_invalid_ranges(visible, bad):
    fields = csv_record(visible)
    with pytest.raises(ValueError, match='invalid_demand'):
        parse_district_watch(fields | {'demand': bad})


def test_short_csv_row_does_not_stop_next_record(visible):
    text = rows_text([csv_record(visible)])
    title, body = text.split('\n', 1)
    district_watch_imported = import_district_watchs(f'{title}\nshort,line\n{body}')
    assert district_watch_imported.records[0].key == visible.key
    assert district_watch_imported.district_watch_rejections[0].reason == 'invalid_columns'


def test_fixture_contains_real_quarantined_rows(listening_route_desk):
    audit = listening_route_desk.survey()
    assert audit['retries'] > 0
    assert {item['reason'] for item in audit['rejected']} == {'nonfinite_measurement', 'conflicting_revision'}
    assert all(item['line'] > 1 for item in audit['rejected'])


def test_native_columns_can_be_reordered_but_cannot_be_mixed(visible):
    from meterdistrict.zone_logs.csvio import NATIVE_READING_COLUMNS
    source = dict(zip(NATIVE_READING_COLUMNS, (csv_record(visible)[name] for name in READING_FIELDS), strict=True))
    reordered = tuple(reversed(NATIVE_READING_COLUMNS))
    district_watch_imported = import_district_watchs(rows_text([source], reordered))
    assert district_watch_imported.records == (visible,)
    assert district_watch_imported.district_watch_rejections == ()
    mixed = NATIVE_READING_COLUMNS[:-4] + ('due_at',) + NATIVE_READING_COLUMNS[-3:]
    with pytest.raises(ValueError, match='invalid_header'):
        import_district_watchs(','.join(mixed) + '\n')
