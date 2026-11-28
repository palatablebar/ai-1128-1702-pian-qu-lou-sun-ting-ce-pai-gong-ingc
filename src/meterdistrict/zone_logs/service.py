from collections import defaultdict
import csv
from io import StringIO
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from .contracts import DistrictWatchIntake, DistrictWatchRejection
from .csvio import READING_FIELDS, RECEIPT_FIELDS, district_watch_csv_stream, inbound_key, parse_night_flow_receipt, parse_district_watch, district_watch_layout_matches


def _decode(text, district_watch_columns, decode, receipt_book=False):
    table = district_watch_csv_stream(StringIO(text), district_watch_columns)
    good, invalid = [], []
    try:
        for cells in table:
            record_id = inbound_key(cells)
            if not district_watch_layout_matches(cells):
                invalid.append(DistrictWatchRejection(table.line_num, record_id, 'invalid_columns'))
                continue
            try:
                good.append((table.line_num, decode(cells)))
            except ValueError as failure:
                invalid.append(DistrictWatchRejection(table.line_num, record_id, str(failure)))
    except csv.Error as failure:
        kind = 'malformed_receipts' if receipt_book else 'malformed_csv'
        raise ValueError(f'{kind} at line {table.line_num}') from failure
    return good, invalid


def _resolve_release(revisions):
    approved, inconsistent = [], []
    retry_count = 0
    for _, lines in groupby(revisions, key=lambda pair: pair[1].logger_revision):
        first_line, claimed = next(lines)
        dissent_found = False
        for line, contender in lines:
            if dissent_found or contender != claimed:
                if not dissent_found:
                    inconsistent.append(DistrictWatchRejection(first_line, claimed.key, 'conflicting_revision'))
                dissent_found = True
                inconsistent.append(DistrictWatchRejection(line, contender.key, 'conflicting_revision'))
            else:
                retry_count += 1
        if not dissent_found:
            approved.append(claimed)
    return approved if not inconsistent else [], inconsistent, retry_count


def import_district_watchs(text):
    entries, invalid = _decode(text, READING_FIELDS, parse_district_watch)
    ledgers = defaultdict(list)
    for ticket_line, district_watch in entries:
        ledgers[district_watch.key].append((ticket_line, district_watch))
    verified = []
    repeated = 0
    for key in sorted(ledgers):
        ordered = sorted(ledgers[key], key=lambda pair: pair[1].logger_revision)
        accepted, district_watch_rejections, district_watch_retries = _resolve_release(ordered)
        verified.extend(accepted)
        invalid.extend(district_watch_rejections)
        repeated += district_watch_retries
    return DistrictWatchIntake(tuple(verified), tuple(sorted(invalid, key=attrgetter('line'))), repeated)


def import_night_flow_receipts(text):
    valid, district_watch_rejections = _decode(text, RECEIPT_FIELDS, parse_night_flow_receipt, receipt_book=True)
    return tuple(result for _, result in valid), tuple(district_watch_rejections)


def load_district_watch_packet(directory: Path):
    release_book = directory.joinpath('zone_logs.csv').read_text(encoding='utf-8')
    result_book = directory.joinpath('meter_cutoffs_receipts.csv').read_text(encoding='utf-8')
    confirmed, failures = import_night_flow_receipts(result_book)
    return import_district_watchs(release_book), confirmed, failures
