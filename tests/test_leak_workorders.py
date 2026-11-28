from dataclasses import replace
from datetime import timedelta

import pytest

from meterdistrict.leak_workorders.contracts import ListeningRouteCapacity, ListeningRouteCandidate
from meterdistrict.leak_workorders.domain import listening_route_eligibility, listening_route_protected_units
from meterdistrict.leak_workorders.service import prepare_listening_route, propose_listening_route_line
from meterdistrict.settings import CHANNEL_LIMITS


def job(key, pressure_sector='东区', listening_route_priority=4, cost=(1, 1, 1), required_teams=1, gate=None):
    return ListeningRouteCandidate(key, pressure_sector, 'fixture-group', cost, required_teams, listening_route_priority, gate, '验证申请', 8, 2)


def test_protected_receipts_hold_even_under_large_budget(listening_route_desk):
    listening_route = listening_route_desk.listening_route(150)
    decisions = {item['key']: item for item in listening_route['rows']}
    protected = [row for row in listening_route_desk.active_district_watchs.values() if row.live_flow_test]
    assert protected
    for row in protected:
        assert decisions[row.key]['status'] == 'held'
        assert decisions[row.key]['reason'] == 'custody_locked'


def test_zero_budget_only_queues_eligible_rows(listening_route_desk):
    document = listening_route_desk.listening_route(0)
    assert document['audit']['spent'] == 0
    assert document['audit']['counts']['scheduled'] == 0
    assert document['audit']['counts']['held'] > 0
    assert document['audit']['counts']['queued'] > 0
    assert all(row['reason'] == 'budget_exhausted' for row in document['rows'] if row['status'] == 'queued')


def test_shared_area_quota_prevents_same_area_from_occupying_every_slot():
    rows = [job('C', pressure_sector='西区'), job('A'), job('B')]
    sheet = prepare_listening_route(rows, ListeningRouteCapacity(5, (6, 6, 6), 1))
    decisions = {row.propose_listening_route_line.key: row for row in sheet.rows}
    assert decisions['A'].status == decisions['C'].status == 'scheduled'
    assert decisions['B'].reason == 'area_limit'
    assert sheet.remaining == 3


def test_trap_19_priority_is_order_independent():
    # TRAP-19
    before = [job('B'), job('D', listening_route_priority=10), job('A')]
    cap = ListeningRouteCapacity(2, (6, 6, 6), 3)
    a, b = prepare_listening_route(before, cap), prepare_listening_route(list(reversed(before)), cap)
    assert a == b
    assert [r.propose_listening_route_line.key for r in a.listening_route_selected()] == ['D', 'A']


def test_failed_channel_does_not_partially_debit_other_channels():
    cap = ListeningRouteCapacity(9, (4, 0, 5), 3)
    impossible = job('X', listening_route_priority=9, cost=(3, 1, 0))
    listening_route_possible = job('Y', listening_route_priority=1, cost=(2, 0, 1))
    sheet = prepare_listening_route([impossible, listening_route_possible], cap)
    assert sheet.rows[0].reason == 'channel_exhausted:1'
    assert sheet.rows[1].status == 'scheduled'
    assert sheet.remaining == 8
    assert all(balance >= 0 for balance in sheet.listening_route_unused_channels)


def test_duplicate_work_order_is_rejected_without_returning_partial_plan():
    with pytest.raises(ValueError, match='duplicate_dispatch_key'):
        prepare_listening_route([job('same'), job('same', pressure_sector='西区')], ListeningRouteCapacity(10, (10, 10, 10), 2))


def test_due_at_exact_freeze_is_hold(listening_route_desk, listening_route_eligible):
    review = listening_route_desk.forecasts[listening_route_eligible.key]
    due = replace(listening_route_eligible, stop_service_limit=listening_route_desk.gauge_edition_window.gauge_edition_frozen_at)
    result = propose_listening_route_line(due, review, listening_route_desk.gauge_edition_window.gauge_edition_frozen_at)
    assert result.listening_route_hours_left == 0
    assert result.listening_route_hold_reason == 'missed_window'


def test_contract_cannot_reserve_more_than_exists():
    for limit in [(0, 0, 0), CHANNEL_LIMITS]:
        reserve = listening_route_protected_units(ListeningRouteCapacity(30, limit, 4))
        assert len(reserve) == len(limit)
        assert all(0 <= amount <= count for amount, count in zip(reserve, limit))


def test_domain_constraint_is_seen_from_plan_evidence(listening_route_desk):
    for entry in listening_route_desk.listening_route()['rows']:
        row = listening_route_desk.active_district_watchs[entry['key']]
        hours = (row.stop_service_limit - listening_route_desk.gauge_edition_window.gauge_edition_frozen_at).total_seconds() / 3600
        listening_route_resource_units, hold, rule, weight = listening_route_eligibility(row, hours)
        assert listening_route_resource_units == entry['costs']
        assert rule == entry['rule']
        assert weight > 0


def test_budget_alternative_reports_exactly_the_added_and_removed_work_orders(listening_route_desk):
    before, after = listening_route_desk.listening_route(0), listening_route_desk.listening_route(25)
    net = listening_route_desk.alternatives(0, 25)
    existing = {x['key'] for x in before['rows'] if x['status'] == 'scheduled'}
    upcoming = {x['key'] for x in after['rows'] if x['status'] == 'scheduled'}
    assert set(net['in']) == upcoming - existing
    assert set(net['out']) == existing - upcoming
    assert net['before_scheduled'] == len(existing)
    assert net['after_scheduled'] == len(upcoming)
    live_flow_test = {x['key'] for x in before['rows'] if x['reason'] == 'custody_locked'}
    assert not live_flow_test.intersection(row['key'] for row in net['changes'])
    assert not listening_route_desk.alternatives(25,25)['changes']


def test_unmet_orders_reference_a_real_accepted_order_not_an_imaginary_slot():
    from meterdistrict.leak_workorders.service import listening_route_unmet
    rows = [job('accepted', pressure_sector='东区', listening_route_priority=9, cost=(1, 2, 3)), job('waiting', pressure_sector='东区', listening_route_priority=2, cost=(1, 1, 0))]
    listening_route = prepare_listening_route(rows, ListeningRouteCapacity(1, (6, 6, 6), 2))
    blocked = listening_route_unmet(rows, listening_route)
    assert len(blocked) == 1
    assert blocked[0]['blocked'] == 'waiting'
    assert blocked[0]['used'] == 'accepted'
    assert blocked[0]['priority_gap'] > 0
    assert work_order_balance(listening_route) == ListeningRouteCapacity(1, (6, 6, 6), 2).total


def work_order_balance(listening_route):
    return sum(row.propose_listening_route_line.required_teams for row in listening_route.listening_route_selected()) + listening_route.remaining
