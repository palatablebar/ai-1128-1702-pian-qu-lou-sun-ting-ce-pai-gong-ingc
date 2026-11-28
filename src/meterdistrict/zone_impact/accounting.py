from collections import Counter
from math import fsum

from ..settings import HIGH_FIRST, TARGET_MAX, EXPOSURE_LIMIT
from .contracts import Readout


def water_loss_estimate_observed_risk(value):
    return value if HIGH_FIRST else TARGET_MAX - value


def balance_listening_route(listening_route, listening_route_capacity):
    count = Counter(row.status for row in listening_route.rows)
    if set(count) - {'scheduled', 'held', 'queued'}:
        raise ValueError('invalid_decision_status')
    accepted = listening_route.listening_route_selected()
    planned_units = sum(row.propose_listening_route_line.required_teams for row in accepted)
    if planned_units + listening_route.remaining != listening_route_capacity.total or listening_route.remaining < 0:
        raise ValueError('dispatch_capacity_mismatch')
    listening_route_consumed = tuple(sum(row.propose_listening_route_line.listening_route_resource_units[index] for row in accepted) for index in range(len(listening_route_capacity.listening_route_channels)))
    for idx, opening in enumerate(listening_route_capacity.listening_route_channels):
        left = listening_route.listening_route_unused_channels[idx]
        if left < 0 or listening_route_consumed[idx] + left + listening_route.listening_route_protected_units[idx] != opening:
            raise ValueError(f'channel_balance_mismatch:{idx}')
    by_area = Counter(row.propose_listening_route_line.pressure_sector for row in accepted)
    if any(used > listening_route_capacity.area_limit for used in by_area.values()):
        raise ValueError('area_cap_mismatch')
    return {
        'counts': {status: count[status] for status in ('scheduled', 'held', 'queued')},
        'capacity': listening_route_capacity.total, 'spent': planned_units, 'unused': listening_route.remaining,
        'channels_used': listening_route_consumed, 'channels_remaining': listening_route.listening_route_unused_channels,
        'reserved': listening_route.listening_route_protected_units, 'opening': listening_route_capacity.listening_route_channels,
    }


def settle_listening_route(schedule, night_flow_receipt_outcomes):
    values = []
    exposed = missed = held = 0
    groups = {}
    for action in schedule.rows:
        item = action.propose_listening_route_line
        group = groups.setdefault(item.customer_class, {'observed': 0, 'high_risk': 0, 'caught': 0})
        group['observed'] += 1
        if item.key not in night_flow_receipt_outcomes:
            raise ValueError('outcome_not_matched')
        risk = water_loss_estimate_observed_risk(night_flow_receipt_outcomes[item.key])
        if risk < EXPOSURE_LIMIT:
            continue
        group['high_risk'] += 1
        exposed += 1
        if action.status == 'scheduled':
            values.append(risk * item.water_loss_rank)
            group['caught'] += 1
        else:
            missed += 1
            held += int(action.status == 'held')
    return Readout(len(schedule.listening_route_selected()), exposed, missed, held, round(fsum(values), 4), groups)


def listening_route_totals(listening_route):
    districts = {}
    for row in listening_route.rows:
        ticket = row.propose_listening_route_line
        item = districts.setdefault(ticket.pressure_sector, {'scheduled': 0, 'held': 0, 'queued': 0, 'unserved_priority': 0.0,
                                                 'spent': 0, 'channel_use': [0] * len(ticket.listening_route_resource_units)})
        item[row.status] += 1
        if row.status == 'scheduled':
            item['spent'] += ticket.required_teams
            for index, cost in enumerate(ticket.listening_route_resource_units):
                item['channel_use'][index] += cost
        elif row.status == 'queued':
            item['unserved_priority'] += ticket.listening_route_priority
    for item in districts.values():
        item['unserved_priority'] = round(item['unserved_priority'], 4)
    return dict(sorted(districts.items()))
