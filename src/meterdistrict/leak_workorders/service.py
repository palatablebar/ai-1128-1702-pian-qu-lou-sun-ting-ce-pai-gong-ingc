from collections import Counter

from .contracts import ListeningRoute, ListeningRouteCapacity, ListeningRouteLine, ListeningRouteCandidate
from .domain import listening_route_eligibility, prioritize, listening_route_protected_units
from ..settings import MAX_AREA_SHARES


def propose_listening_route_line(district_watch, acoustic_recheck, gauge_edition_frozen_at, water_loss_estimate_baseline=None):
    remaining = (district_watch.stop_service_limit - gauge_edition_frozen_at).total_seconds() / 3600
    listening_route_resource_units, local_hold, rule, multiplier = listening_route_eligibility(district_watch, remaining)
    listening_route_protective_hold = ('custody_locked' if district_watch.live_flow_test else 'missing_clearance' if not district_watch.quiet_window
                       else 'missed_window' if remaining <= 0 else 'requires_evidence' if acoustic_recheck.requires_review
                       else local_hold)
    effect = acoustic_recheck.action_risk if water_loss_estimate_baseline is None else water_loss_estimate_baseline
    listening_route_priority = prioritize(district_watch, remaining, listening_route_resource_units, effect, multiplier)
    return ListeningRouteCandidate(district_watch.key, district_watch.pressure_sector, district_watch.customer_class, listening_route_resource_units, district_watch.required_teams, listening_route_priority,
                  listening_route_protective_hold, rule, round(remaining, 2), district_watch.water_loss_rank)


class _ShiftLedger:
    def __init__(self, opening):
        self.protected = listening_route_protected_units(opening)
        self.balances = [limit - hold for limit, hold in zip(opening.listening_route_channels, self.protected, strict=True)]
        self.ticket_budget = opening.total
        self.max_area = opening.area_limit
        self.area_slots = Counter()
        self.group_slots = Counter()

    def try_assign(self, ticket):
        if ticket.required_teams > self.ticket_budget:
            return 'budget_exhausted'
        if ticket.customer_class in MAX_AREA_SHARES and self.group_slots[ticket.customer_class] >= MAX_AREA_SHARES[ticket.customer_class]:
            return 'cohort_limit'
        if self.area_slots[ticket.pressure_sector] == self.max_area:
            return 'area_limit'
        bundle = tuple(balance - cost for balance, cost in zip(self.balances, ticket.listening_route_resource_units, strict=True))
        for channel, residual in enumerate(bundle):
            if residual < 0:
                return f'channel_exhausted:{channel}'
        self.balances[:] = bundle
        self.ticket_budget -= ticket.required_teams
        self.area_slots[ticket.pressure_sector] += 1
        self.group_slots[ticket.customer_class] += 1
        return 'assigned'


def prepare_listening_route(listening_route_candidates, listening_route_capacity):
    listening_route_candidates = tuple(listening_route_candidates)
    candidates = {ticket.key: ticket for ticket in listening_route_candidates}
    if len(listening_route_candidates) != len(candidates):
        raise ValueError('duplicate_dispatch_key')
    ledger = _ShiftLedger(listening_route_capacity)
    queue = sorted(candidates.values(), key=lambda ticket: (-ticket.listening_route_priority, ticket.listening_route_hours_left, ticket.key))
    listening_route_items = []
    for ticket in queue:
        if ticket.listening_route_hold_reason:
            listening_route_items.append(ListeningRouteLine(ticket, 'held', ticket.listening_route_hold_reason))
            continue
        ruling = ledger.try_assign(ticket)
        listening_route_items.append(ListeningRouteLine(ticket, 'scheduled' if ruling == 'assigned' else 'queued', ruling))
    return ListeningRoute(tuple(listening_route_items), ledger.ticket_budget, tuple(ledger.balances), ledger.protected)


def scenario(listening_route_candidates, regular: ListeningRouteCapacity, amended: ListeningRouteCapacity):
    original, proposed = prepare_listening_route(listening_route_candidates, regular), prepare_listening_route(listening_route_candidates, amended)
    water_loss_estimate_baseline = {row.propose_listening_route_line.key: row for row in original.rows}
    moved = []
    for row in proposed.rows:
        before = water_loss_estimate_baseline[row.propose_listening_route_line.key]
        if (before.status, before.reason) == (row.status, row.reason):
            continue
        moved.append({'key': row.propose_listening_route_line.key, 'area': row.propose_listening_route_line.pressure_sector,
                      'was': before.status, 'now': row.status, 'before_reason': before.reason,
                      'new_reason': row.reason, 'demand': row.propose_listening_route_line.required_teams})
    return {
        'initial': regular.total, 'proposed': amended.total, 'changes': moved,
        'before_scheduled': len(original.listening_route_selected()), 'after_scheduled': len(proposed.listening_route_selected()),
        'in': [row['key'] for row in moved if row['now'] == 'scheduled' and row['was'] != 'scheduled'],
        'out': [row['key'] for row in moved if row['now'] != 'scheduled' and row['was'] == 'scheduled'],
    }


def listening_route_unmet(listening_route_candidates, listening_route):
    accepted = {row.propose_listening_route_line.key: row for row in listening_route.rows}
    findings = []
    for item in sorted(listening_route_candidates, key=lambda ticket: (-ticket.listening_route_priority, ticket.key)):
        if accepted[item.key].status == 'scheduled':
            continue
        for nearby in listening_route_candidates:
            if nearby.key == item.key or nearby.pressure_sector != item.pressure_sector or accepted[nearby.key].status != 'scheduled':
                continue
            if nearby.listening_route_priority > item.listening_route_priority and item.listening_route_resource_units[2] < nearby.listening_route_resource_units[2]:
                findings.append({'blocked': item.key, 'used': nearby.key, 'area': nearby.pressure_sector,
                                 'priority_gap': round(nearby.listening_route_priority - item.listening_route_priority, 4),
                                 'channel_gap': [used - blocked for used, blocked in zip(nearby.listening_route_resource_units, item.listening_route_resource_units)]})
                break
    return findings[:20]
