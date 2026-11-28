from collections import Counter
from datetime import timedelta

from .contracts import DistrictWatchWindowedPopulation, DistrictWatchEvidence, GaugeEditionWindow
from .vintages import index_district_watchs, district_watch_first_arrival, match_night_flow_receipt, night_flow_receipt_index, district_watch_available_at
from ..settings import HISTORIC_SNAPSHOT_HOURS


def reconstruct_district_watch_history(district_watchs, night_flow_receipts, gauge_edition_window: GaugeEditionWindow):
    ticket_history = index_district_watchs(district_watchs)
    calendar = {key: district_watch_first_arrival(stream) for key, stream in ticket_history.items()}
    receipt_index = night_flow_receipt_index(night_flow_receipts)
    listening_route_eligible = {'training': [], 'holdout': [], 'current': []}
    exclusions = Counter()
    for key in sorted(calendar):
        origin = calendar[key]
        versions = ticket_history[key]
        if any(packet.night_stage != origin.night_stage for packet in versions):
            exclusions['mixed_phase_revision'] += 1
            continue
        if origin.night_stage == 'current':
            last_available = district_watch_available_at(versions, gauge_edition_window.gauge_edition_frozen_at)
            if last_available is not None:
                listening_route_eligible['current'].append(last_available)
            else:
                exclusions['future_ticket'] += 1
            continue
        time = origin.sample_clock
        if time < gauge_edition_window.water_loss_estimate_fit_end:
            bucket, stop = 'training', gauge_edition_window.water_loss_estimate_fit_end
        elif gauge_edition_window.acoustic_recheck_holdout_start <= time < gauge_edition_window.acoustic_recheck_holdout_end:
            bucket, stop = 'holdout', gauge_edition_window.acoustic_recheck_holdout_end
        else:
            exclusions['embargo' if time < gauge_edition_window.acoustic_recheck_holdout_start else 'outside_backcheck'] += 1
            continue
        dispatch_point = origin.sample_clock + timedelta(hours=HISTORIC_SNAPSHOT_HOURS)
        closed_copy = district_watch_available_at(versions, min(dispatch_point, stop))
        if closed_copy is None:
            exclusions['snapshot_absent'] += 1
            continue
        response, problem = match_night_flow_receipt(closed_copy, receipt_index, stop)
        if problem:
            exclusions[problem] += 1
            continue
        listening_route_eligible[bucket].append(DistrictWatchEvidence(closed_copy, response))
    order = lambda example: (example.district_watch.sample_clock, example.district_watch.key)
    water_loss_estimate_training = tuple(sorted(listening_route_eligible['training'], key=order))
    verification = tuple(sorted(listening_route_eligible['holdout'], key=order))
    return DistrictWatchWindowedPopulation(water_loss_estimate_training, verification, tuple(listening_route_eligible['current']), dict(exclusions), gauge_edition_window)


def trace_gauge_edition(district_watch_population: DistrictWatchWindowedPopulation, key: str):
    for role, items in [('training', district_watch_population.water_loss_estimate_training), ('holdout', district_watch_population.acoustic_recheck_holdout)]:
        for pair in items:
            if pair.district_watch.key == key:
                return {
                    'role': role, 'revision': pair.district_watch.logger_revision,
                    'snapshot_received': pair.district_watch.dispatch_received.isoformat(),
                    'receipt_received': pair.night_flow_receipt.dispatch_received.isoformat(),
                    'known_target': pair.target,
                }
    for item in district_watch_population.active_district_watchs:
        if item.key == key:
            return {'role': 'current', 'revision': item.logger_revision, 'snapshot_received': item.dispatch_received.isoformat()}
    return None


def district_watch_offered_versions(district_watch_population, district_watchs, key):
    listening_route_selected = trace_gauge_edition(district_watch_population, key)
    events = []
    for row in sorted((r for r in district_watchs if r.key == key), key=lambda item: (item.dispatch_received, item.logger_revision)):
        if row.dispatch_received > district_watch_population.gauge_edition_window.gauge_edition_frozen_at:
            continue
        events.append({'revision': row.logger_revision, 'received_at': row.dispatch_received.isoformat(),
                       'observed_at': row.sample_clock.isoformat(), 'locked': row.live_flow_test,
                       'selected': listening_route_selected is not None and listening_route_selected['revision'] == row.logger_revision})
    return events


def district_watch_dispatch_history(district_watch_population, district_watchs, pressure_sector, limit=18):
    if limit < 1 or limit > 50:
        raise ValueError('invalid_history_limit')
    candidates = sorted((row for row in district_watchs if row.night_stage == 'history' and row.pressure_sector == pressure_sector),
                        key=lambda row: row.sample_clock, reverse=True)
    rows = []
    for row in candidates[:limit]:
        known = next((pair for pair in (*district_watch_population.water_loss_estimate_training, *district_watch_population.acoustic_recheck_holdout) if pair.district_watch.key == row.key), None)
        rows.append({'key': row.key, 'observed_at': row.sample_clock.isoformat(),
                     'revision': row.logger_revision, 'status': 'matured' if known else 'waiting_evidence',
                     'cohort': row.customer_class, 'impact': row.water_loss_rank})
    return {'area': pressure_sector, 'rows': rows}


def compare_gauge_editions(first, second):
    if first.key != second.key:
        raise ValueError('different_work_orders')
    if second.logger_revision <= first.logger_revision:
        raise ValueError('revision_not_forward')
    def tracked(ticket):
        return {'area': ticket.pressure_sector, 'cohort': ticket.customer_class, 'demand': ticket.required_teams, 'impact': ticket.water_loss_rank,
                'locked': ticket.live_flow_test, 'clearance': ticket.quiet_window, 'phase': ticket.night_stage}
    prior, later = tracked(first), tracked(second)
    differences = [{'field': field, 'before': initial, 'after': later[field]}
                   for field, initial in prior.items() if initial != later[field]]
    if first.values != second.values:
        differences.append({'field': 'readings', 'before': len(first.values), 'after': len(second.values)})
    created, district_watch_received = second.sample_clock - first.sample_clock, second.dispatch_received - first.dispatch_received
    return {'key': first.key, 'from': first.logger_revision, 'to': second.logger_revision, 'changes': differences,
            'observed_gap_hours': round(created.total_seconds() / 3600, 6),
            'received_gap_hours': round(district_watch_received.total_seconds() / 3600, 6),
            'corrects_after_entry': district_watch_received > created}
