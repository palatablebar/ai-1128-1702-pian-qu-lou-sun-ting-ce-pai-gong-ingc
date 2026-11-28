from collections import defaultdict
from math import fsum


def listening_route_channel_summary(listening_route):
    opening = listening_route.listening_route_unused_channels
    if len(opening) != 3:
        raise ValueError('unexpected_channel_count')
    accepted = listening_route.listening_route_selected()
    used = [sum(row.propose_listening_route_line.listening_route_resource_units[index] for row in accepted) for index in range(3)]
    result = []
    for index, name in enumerate(('primary', 'secondary', 'transport')):
        left = opening[index]
        result.append({'channel': name, 'used': used[index], 'reserved': listening_route.listening_route_protected_units[index],
                       'remaining': left, 'opening': used[index] + left + listening_route.listening_route_protected_units[index]})
    return result


def order_key(listening_route_priority, hours, key):
    if hours < 0:
        raise ValueError('negative_dispatch_window')
    return (-listening_route_priority, hours, key)


def water_loss_estimate_exposure_by_group(rows, night_flow_receipt_outcomes):
    groups = defaultdict(list)
    for row in rows:
        if row.propose_listening_route_line.key not in night_flow_receipt_outcomes:
            raise ValueError('outcome_not_matched')
        groups[row.propose_listening_route_line.customer_class].append((row.status, night_flow_receipt_outcomes[row.propose_listening_route_line.key], row.propose_listening_route_line.water_loss_rank))
    result = {}
    for name, values in groups.items():
        total = len(values)
        accepted = sum(status == 'scheduled' for status, _, _ in values)
        weighted = fsum(risk * water_loss_rank for status, risk, water_loss_rank in values if status == 'scheduled')
        result[name] = {'orders': total, 'accepted': accepted,
                        'share': round(accepted / total, 5),
                        'weighted_risk': round(weighted, 3)}
    return result


def decision_lag(first_available, released_at):
    if released_at < first_available:
        raise ValueError('release_before_availability')
    return round((released_at - first_available).total_seconds() / 3600, 4)
