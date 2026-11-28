from collections import defaultdict


def index_district_watchs(district_watchs):
    ledger = defaultdict(list)
    for item in district_watchs:
        ledger[item.key].append(item)
    for entries in ledger.values():
        entries.sort(key=lambda item: item.logger_revision, reverse=True)
    return ledger


def district_watch_available_at(versions, moment):
    for listening_route_candidate in versions:
        if listening_route_candidate.dispatch_received <= moment and listening_route_candidate.sample_clock <= moment:
            return listening_route_candidate
    return None


def district_watch_first_arrival(versions):
    return min(versions, key=lambda item: (item.dispatch_received, item.logger_revision))


def night_flow_receipt_index(night_flow_receipts):
    ledger = defaultdict(list)
    for result in night_flow_receipts:
        ledger[result.key, result.logger_revision].append(result)
    return {key: sorted(values, key=lambda item: (item.dispatch_received, item.night_flow_receipt_confirmed_at, item.value))
            for key, values in ledger.items()}


def match_night_flow_receipt(record, results, horizon):
    listening_route_candidates = results.get(record.district_watch_identity)
    if listening_route_candidates is None:
        return None, 'no_receipt'
    arrived = [item for item in listening_route_candidates if item.dispatch_received <= horizon]
    if not arrived:
        return None, 'late_receipt'
    valid = [item for item in arrived if item.night_flow_receipt_confirmed_at > record.sample_clock]
    if not valid:
        return None, 'premature_receipt'
    if len({item.value for item in valid}) != 1:
        return None, 'conflicting_receipts'
    return valid[-1], None
