from collections import Counter
from dataclasses import replace

import pytest

from meterdistrict.leak_workorders.service import prepare_listening_route, propose_listening_route_line
from meterdistrict.zone_impact.accounting import water_loss_estimate_observed_risk, balance_listening_route, settle_listening_route
from meterdistrict.zone_impact.service import compare, listening_route_replay_batches
from meterdistrict.settings import DEFAULT_BUDGET, EXPOSURE_LIMIT, HIGH_FIRST, TARGET_MAX


def actual_plan(listening_route_desk, budget):
    listening_route_capacity = listening_route_desk.listening_route_capacity(budget)
    choices = [propose_listening_route_line(district_watch, listening_route_desk.forecasts[key], listening_route_desk.gauge_edition_window.gauge_edition_frozen_at) for key, district_watch in listening_route_desk.active_district_watchs.items()]
    return prepare_listening_route(choices, listening_route_capacity), listening_route_capacity


@pytest.mark.parametrize('available', [0, 1, 4, DEFAULT_BUDGET, 55, 150])
def test_conservation_and_channel_balances(listening_route_desk, available):
    sheet, budget = actual_plan(listening_route_desk, available)
    audit = balance_listening_route(sheet, budget)
    counts = Counter(item.status for item in sheet.rows)
    assert audit['counts'] == {key: counts[key] for key in ('scheduled', 'held', 'queued')}
    assert audit['spent'] + audit['unused'] == available
    assert all(x + y + z == n for x, y, z, n in zip(audit['channels_used'], audit['channels_remaining'], audit['reserved'], audit['opening']))


def test_manual_overbooking_cannot_reconcile(listening_route_desk):
    schedule, listening_route_capacity = actual_plan(listening_route_desk, DEFAULT_BUDGET)
    bad = replace(schedule, remaining=schedule.remaining + 1)
    with pytest.raises(ValueError, match='dispatch_capacity_mismatch'):
        balance_listening_route(bad, listening_route_capacity)


def test_channel_debit_mismatch_is_identified(listening_route_desk):
    schedule, cap = actual_plan(listening_route_desk, DEFAULT_BUDGET)
    modified = replace(schedule, listening_route_unused_channels=(schedule.listening_route_unused_channels[0] + 1, *schedule.listening_route_unused_channels[1:]))
    with pytest.raises(ValueError, match='channel_balance_mismatch:0'):
        balance_listening_route(modified, cap)


def test_loss_orientation_matches_business_meaning():
    assert water_loss_estimate_observed_risk(0) == (0 if HIGH_FIRST else TARGET_MAX)
    assert water_loss_estimate_observed_risk(TARGET_MAX) == (TARGET_MAX if HIGH_FIRST else 0)


def test_zero_budget_has_no_realized_priority_value(listening_route_desk):
    listening_route_comparison = compare(listening_route_desk.water_loss_estimate_model, listening_route_desk.acoustic_recheck_report, listening_route_desk.district_watch_population.acoustic_recheck_holdout, listening_route_desk.listening_route_capacity(0))
    assert listening_route_comparison.water_loss_estimate_model.value == listening_route_comparison.water_loss_estimate_baseline.value == 0
    assert listening_route_comparison.water_loss_estimate_model.missed == listening_route_comparison.water_loss_estimate_model.exposed
    assert listening_route_comparison.gained == listening_route_comparison.lost == ()


def test_replay_never_compares_different_work_orders(listening_route_desk):
    days = list(listening_route_replay_batches(listening_route_desk.water_loss_estimate_model, listening_route_desk.acoustic_recheck_report, listening_route_desk.district_watch_population.acoustic_recheck_holdout, listening_route_desk.listening_route_capacity(4)))
    assert len(days) > 1
    for listening_route_candidate, prior, outcome in days:
        assert {row.propose_listening_route_line.key for row in listening_route_candidate.rows} == {row.propose_listening_route_line.key for row in prior.rows} == set(outcome)
        assert settle_listening_route(listening_route_candidate, outcome).exposed == settle_listening_route(prior, outcome).exposed


def test_unpaired_actual_does_not_silently_become_zero(listening_route_desk):
    sheet, _ = actual_plan(listening_route_desk, DEFAULT_BUDGET)
    with pytest.raises(ValueError, match='outcome_not_matched'):
        settle_listening_route(sheet, {})


def test_held_high_value_is_visible_and_never_counted_as_caught(listening_route_desk):
    sheet, _ = actual_plan(listening_route_desk, 0)
    night_flow_receipt_outcomes = {row.propose_listening_route_line.key: (TARGET_MAX if HIGH_FIRST else 0) for row in sheet.rows}
    audit = settle_listening_route(sheet, night_flow_receipt_outcomes)
    assert audit.held_exposure > 0
    assert audit.exposed == len(sheet.rows) == audit.missed
    assert audit.value == audit.listening_route_selected == 0


def test_district_spend_reconciles_with_the_total_and_separates_waiting_exposure(listening_route_desk):
    listening_route = listening_route_desk.listening_route(4)
    totals = listening_route['districts']
    assert sum(value['spent'] for value in totals.values()) == listening_route['audit']['spent']
    assert sum(value['held'] for value in totals.values()) == listening_route['audit']['counts']['held']
    assert sum(value['queued'] for value in totals.values()) == listening_route['audit']['counts']['queued']
    assert any(value['unserved_priority'] > 0 for value in totals.values())
    for channel, listening_route_consumed in enumerate(listening_route['audit']['channels_used']):
        assert sum(value['channel_use'][channel] for value in totals.values()) == listening_route_consumed


def test_budget_curve_is_monotonic_in_capacity_and_uses_same_order_population(listening_route_desk):
    from meterdistrict.zone_impact.service import listening_route_budget_curve
    curve = listening_route_budget_curve(listening_route_desk.water_loss_estimate_model, listening_route_desk.acoustic_recheck_report, listening_route_desk.district_watch_population.acoustic_recheck_holdout, 25, 5)
    assert [row['budget'] for row in curve] == [0, 5, 10, 15, 20, 25]
    assert all(row['selected'] >= row['exposed'] - row['missed'] >= 0 for row in curve)
    with pytest.raises(ValueError, match='invalid_curve_range'):
        listening_route_budget_curve(listening_route_desk.water_loss_estimate_model, listening_route_desk.acoustic_recheck_report, listening_route_desk.district_watch_population.acoustic_recheck_holdout, 0, 5)


def test_channel_accounting_has_three_independent_ledgers(listening_route_desk):
    from meterdistrict.zone_impact.audit import listening_route_channel_summary
    listening_route = listening_route_desk.listening_route()
    acoustic_recheck_report = listening_route_desk.listening_route_channel_audit()
    total = listening_route_desk.listening_route_capacity(listening_route['budget'])
    assert {item['channel'] for item in acoustic_recheck_report['channels']} == {'primary','secondary','transport'}
    assert all(item['used'] + item['remaining'] + item['reserved'] == item['opening'] for item in acoustic_recheck_report['channels'])
    assert [item['opening'] for item in acoustic_recheck_report['channels']] == list(total.listening_route_channels)


def test_exposure_per_group_does_not_mix_observed_groups(listening_route_desk):
    from meterdistrict.zone_impact.audit import water_loss_estimate_exposure_by_group
    from meterdistrict.leak_workorders.service import prepare_listening_route, propose_listening_route_line
    choices = [propose_listening_route_line(row, listening_route_desk.forecasts[key], listening_route_desk.gauge_edition_window.gauge_edition_frozen_at) for key,row in list(listening_route_desk.active_district_watchs.items())[:18]]
    sheet = prepare_listening_route(choices, listening_route_desk.listening_route_capacity(12))
    night_flow_receipt_outcomes = {row.propose_listening_route_line.key: 1.0 for row in sheet.rows}
    acoustic_recheck_report = water_loss_estimate_exposure_by_group(sheet.rows, night_flow_receipt_outcomes)
    assert sum(item['orders'] for item in acoustic_recheck_report.values()) == 18
    assert all(item['accepted'] <= item['orders'] for item in acoustic_recheck_report.values())
    assert all(-1e-6 <= item['share'] <= 1 for item in acoustic_recheck_report.values())
    assert sum(item['accepted'] for item in acoustic_recheck_report.values()) == len(sheet.listening_route_selected())


def test_negative_wait_window_or_release_before_availability_is_refused():
    from meterdistrict.zone_impact.audit import decision_lag, order_key
    from datetime import datetime, timezone
    with pytest.raises(ValueError, match='negative_dispatch_window'):
        order_key(1, -1, 'bad')
    with pytest.raises(ValueError, match='release_before_availability'):
        decision_lag(datetime(2026,10,1,tzinfo=timezone.utc), datetime(2026,9,30,tzinfo=timezone.utc))
    assert order_key(2, 4, 'b') < order_key(1, 1, 'a')
