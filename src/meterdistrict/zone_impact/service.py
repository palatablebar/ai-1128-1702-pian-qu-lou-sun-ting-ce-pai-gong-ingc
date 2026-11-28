from itertools import groupby
from collections import defaultdict
from datetime import timedelta

from ..leak_workorders.contracts import ListeningRouteCapacity
from ..leak_workorders.service import prepare_listening_route, propose_listening_route_line
from ..acoustic_holdout.service import review_water_loss_estimate as make_decision
from ..leak_elastic.service import estimate_district_watch_batch
from .accounting import water_loss_estimate_observed_risk, balance_listening_route, settle_listening_route
from .contracts import Comparison, Readout


def listening_route_replay_shift(district_watch_observed):
    """最小夜流分中心。"""
    gauge_edition_stamp = district_watch_observed.sample_clock
    return (gauge_edition_stamp.date(), district_watch_observed.pressure_sector.split('-')[0])


def listening_route_replay_batches(water_loss_estimate_fit, acoustic_recheck_report, district_watch_history, listening_route_capacity):
    acoustic_log_history = sorted(district_watch_history, key=lambda item: (listening_route_replay_shift(item.district_watch), item.district_watch.key))
    for _, segment in groupby(acoustic_log_history, key=lambda item: listening_route_replay_shift(item.district_watch)):
        rows = list(segment)
        tickets = [sample.district_watch for sample in rows]
        forecasts = estimate_district_watch_batch(water_loss_estimate_fit, tickets)
        acoustic_log_signed_at = max(ticket.dispatch_received for ticket in tickets) + timedelta(minutes=2)
        first_pass, traditional = [], []
        night_flow_receipt_outcomes = {}
        for index, slot in enumerate(tickets):
            water_loss_estimate = forecasts[index]
            approved = make_decision(slot, water_loss_estimate, acoustic_recheck_report)
            first_pass.append(propose_listening_route_line(slot, approved, acoustic_log_signed_at))
            traditional.append(propose_listening_route_line(slot, approved, acoustic_log_signed_at, water_loss_estimate_observed_risk(water_loss_estimate.water_loss_estimate_baseline)))
            night_flow_receipt_outcomes[slot.key] = rows[index].target
        trial, incumbent = [prepare_listening_route(plan_set, listening_route_capacity) for plan_set in (first_pass, traditional)]
        balance_listening_route(trial, listening_route_capacity)
        balance_listening_route(incumbent, listening_route_capacity)
        yield trial, incumbent, night_flow_receipt_outcomes


def _aggregate(readouts):
    district_watch_population = defaultdict(lambda: defaultdict(int))
    for sheet in readouts:
        for group, counters in sheet.per_group.items():
            for name, delta in counters.items():
                district_watch_population[group][name] += delta
    return Readout(sum(sheet.listening_route_selected for sheet in readouts), sum(sheet.exposed for sheet in readouts),
                   sum(sheet.missed for sheet in readouts), sum(sheet.held_exposure for sheet in readouts),
                   round(sum(sheet.value for sheet in readouts), 4), {key: dict(value) for key, value in district_watch_population.items()})


def compare(water_loss_estimate_fit, acoustic_recheck_report, district_watch_history, listening_route_capacity):
    water_loss_estimate_model, water_loss_estimate_baseline, gained, lost = [], [], set(), set()
    for water_loss_estimate, prior, outcome in listening_route_replay_batches(water_loss_estimate_fit, acoustic_recheck_report, district_watch_history, listening_route_capacity):
        water_loss_estimate_model.append(settle_listening_route(water_loss_estimate, outcome))
        water_loss_estimate_baseline.append(settle_listening_route(prior, outcome))
        a = {row.propose_listening_route_line.key for row in water_loss_estimate.listening_route_selected()}
        b = {row.propose_listening_route_line.key for row in prior.listening_route_selected()}
        gained.update(a - b)
        lost.update(b - a)
    return Comparison(_aggregate(water_loss_estimate_model), _aggregate(water_loss_estimate_baseline), tuple(sorted(lost)), tuple(sorted(gained)))


def districts(listening_route):
    from .accounting import listening_route_totals
    return listening_route_totals(listening_route)


def listening_route_budget_curve(water_loss_estimate_fit, acoustic_recheck_report, district_watch_history, maximum=30, step=5):
    if not 0 < maximum <= 150 or step < 1:
        raise ValueError('invalid_curve_range')
    curve = []
    for amount in range(0, maximum + 1, step):
        result = compare(water_loss_estimate_fit, acoustic_recheck_report, district_watch_history, ListeningRouteCapacity(amount, tuple([amount * 3] * 3), 6)).json()
        curve.append({'budget': amount, 'selected': result['model']['selected'], 'exposed': result['model']['exposed'],
                      'missed': result['model']['missed'], 'value': result['model']['value'],
                      'delta': result['delta']})
    return curve


def operations_readout(listening_route, night_flow_receipt_outcomes):
    from .audit import listening_route_channel_summary, water_loss_estimate_exposure_by_group, order_key
    accepted = listening_route.listening_route_selected()
    ordered = sorted(
        (order_key(row.propose_listening_route_line.listening_route_priority, row.propose_listening_route_line.listening_route_hours_left, row.propose_listening_route_line.key) for row in accepted)
    )
    return {'channels': listening_route_channel_summary(listening_route), 'groups': water_loss_estimate_exposure_by_group(listening_route.rows, night_flow_receipt_outcomes),
            'first_scheduled': ordered[0][2] if ordered else None,
            'last_scheduled': ordered[-1][2] if ordered else None}


def listening_route_physical_readout(district_watch, estimate, assignment, district_watch_reference):
    from .physical_cost import listening_route_dispatch_evidence
    centers = tuple(scale.center for scale in district_watch_reference.district_watch_scales)
    return listening_route_dispatch_evidence(district_watch, estimate, assignment.propose_listening_route_line.listening_route_resource_units, centers, assignment.status != 'held')
