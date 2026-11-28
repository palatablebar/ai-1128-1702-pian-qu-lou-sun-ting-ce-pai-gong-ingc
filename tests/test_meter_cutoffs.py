from dataclasses import replace
from datetime import timedelta

import pytest

from meterdistrict.zone_logs.contracts import NightFlowReceipt
from meterdistrict.zone_logs.service import load_district_watch_packet
from meterdistrict.meter_cutoffs.contracts import GaugeEditionWindow
from meterdistrict.meter_cutoffs.service import reconstruct_district_watch_history
from meterdistrict.workflow import ROOT


def test_trap_41_future_revision_is_not_visible(listening_route_desk, visible):
    # TRAP-41
    later = replace(visible, logger_revision=visible.logger_revision + 1, dispatch_received=listening_route_desk.gauge_edition_window.gauge_edition_frozen_at + timedelta(seconds=1))
    result = reconstruct_district_watch_history([visible, later], [], listening_route_desk.gauge_edition_window)
    assert result.active_district_watchs == (visible,)
    now = replace(later, dispatch_received=listening_route_desk.gauge_edition_window.gauge_edition_frozen_at)
    result = reconstruct_district_watch_history([visible, now], [], listening_route_desk.gauge_edition_window)
    assert result.active_district_watchs == (now,)


def test_trap_42_training_label_at_cutoff_is_mature(listening_route_desk):
    # TRAP-42
    sample = listening_route_desk.district_watch_population.water_loss_estimate_training[2]
    edge = replace(sample.night_flow_receipt, dispatch_received=listening_route_desk.gauge_edition_window.water_loss_estimate_fit_end)
    future = replace(edge, dispatch_received=edge.dispatch_received + timedelta(microseconds=1))
    visible = reconstruct_district_watch_history([sample.district_watch], [edge], listening_route_desk.gauge_edition_window)
    excluded = reconstruct_district_watch_history([sample.district_watch], [future], listening_route_desk.gauge_edition_window)
    assert visible.water_loss_estimate_training[0].night_flow_receipt == edge
    assert not excluded.water_loss_estimate_training
    assert excluded.excluded == {'late_receipt': 1}


def test_training_and_holdout_partition_disjoint(listening_route_desk):
    customer_class = listening_route_desk.district_watch_population
    assert not {p.district_watch.key for p in customer_class.water_loss_estimate_training} & {p.district_watch.key for p in customer_class.acoustic_recheck_holdout}
    assert max(p.district_watch.sample_clock for p in customer_class.water_loss_estimate_training) < listening_route_desk.gauge_edition_window.water_loss_estimate_fit_end
    assert min(p.district_watch.sample_clock for p in customer_class.acoustic_recheck_holdout) >= listening_route_desk.gauge_edition_window.acoustic_recheck_holdout_start
    for pair in customer_class.water_loss_estimate_training:
        assert pair.night_flow_receipt.dispatch_received <= listening_route_desk.gauge_edition_window.water_loss_estimate_fit_end
        assert pair.night_flow_receipt.night_flow_receipt_confirmed_at > pair.district_watch.sample_clock


def test_trap_23_embargo_membership_is_half_open(listening_route_desk, visible):
    # TRAP-23
    embargo = listening_route_desk.gauge_edition_window.water_loss_estimate_fit_end
    historical = replace(visible, night_stage='history', sample_clock=embargo, dispatch_received=embargo)
    result = reconstruct_district_watch_history([historical], [], listening_route_desk.gauge_edition_window)
    assert result.excluded == {'embargo': 1}
    next_phase = replace(historical, sample_clock=listening_route_desk.gauge_edition_window.acoustic_recheck_holdout_start,
                         dispatch_received=listening_route_desk.gauge_edition_window.acoustic_recheck_holdout_start)
    assert reconstruct_district_watch_history([next_phase], [], listening_route_desk.gauge_edition_window).excluded == {'no_receipt': 1}


def test_conflicting_outcomes_not_picked_by_input_order(listening_route_desk):
    pair = listening_route_desk.district_watch_population.water_loss_estimate_training[4]
    a, b = pair.night_flow_receipt, replace(pair.night_flow_receipt, value=pair.night_flow_receipt.value + 1)
    x = reconstruct_district_watch_history([pair.district_watch], [a, b], listening_route_desk.gauge_edition_window)
    y = reconstruct_district_watch_history([pair.district_watch], [b, a], listening_route_desk.gauge_edition_window)
    assert not x.water_loss_estimate_training and not y.water_loss_estimate_training
    assert x.excluded == y.excluded == {'conflicting_receipts': 1}


def test_no_cross_phase_revision_can_promote_a_work_order(listening_route_desk, visible):
    wrong_phase = replace(visible, logger_revision=2, night_stage='history')
    result = reconstruct_district_watch_history([visible, wrong_phase], [], listening_route_desk.gauge_edition_window)
    assert not result.active_district_watchs
    assert result.excluded == {'mixed_phase_revision': 1}


def test_point_in_time_evidence_does_not_read_the_reinspection(listening_route_desk):
    district_watch_intake, night_flow_receipts, _ = load_district_watch_packet(ROOT / 'sample_data')
    pair = next(row for row in listening_route_desk.district_watch_population.water_loss_estimate_training if any(r.key == row.district_watch.key and r.logger_revision == 2 for r in district_watch_intake.records))
    active_district_watchs = listening_route_desk.detail(pair.district_watch.key)['evidence']
    assert active_district_watchs['revision'] == 1
    assert active_district_watchs['known_target'] == pair.night_flow_receipt.value
    assert active_district_watchs['role'] == 'training'


def test_naive_or_inverted_window_refused(listening_route_desk):
    gauge_edition_window = listening_route_desk.gauge_edition_window
    with pytest.raises(ValueError, match='window_order'):
        GaugeEditionWindow(gauge_edition_window.acoustic_recheck_holdout_end, gauge_edition_window.acoustic_recheck_holdout_start, gauge_edition_window.gauge_edition_frozen_at, 5)
    with pytest.raises(ValueError, match='window_timezone_required'):
        replace(gauge_edition_window, gauge_edition_frozen_at=gauge_edition_window.gauge_edition_frozen_at.replace(tzinfo=None))


def test_area_history_excludes_future_and_unlabelled_orders(listening_route_desk):
    from meterdistrict.meter_cutoffs.service import district_watch_dispatch_history
    pressure_sector = next(iter(sorted({row.pressure_sector for row in listening_route_desk.active_district_watchs.values()})))
    before = district_watch_dispatch_history(listening_route_desk.district_watch_population, listening_route_desk.district_watch_intake.records, pressure_sector)
    assert before['area'] == pressure_sector
    assert before['rows']
    for row in before['rows']:
        assert row['observed_at'] < listening_route_desk.gauge_edition_window.gauge_edition_frozen_at.isoformat()
        assert row['status'] in {'matured', 'waiting_evidence'}
    with pytest.raises(ValueError, match='invalid_history_limit'):
        district_watch_dispatch_history(listening_route_desk.district_watch_population, listening_route_desk.district_watch_intake.records, pressure_sector, 0)


def test_revision_diff_does_not_invent_an_unseen_revision(listening_route_desk):
    from meterdistrict.meter_cutoffs.service import compare_gauge_editions
    second = next(row for row in listening_route_desk.district_watch_intake.records if row.logger_revision>1)
    first = next(row for row in listening_route_desk.district_watch_intake.records if row.key==second.key and row.logger_revision==1)
    result = compare_gauge_editions(first, second)
    assert result['key'] == first.key
    assert result['to'] > result['from']
    assert any(item['field']=='impact' for item in result['changes'])
    assert result['received_gap_hours'] == pytest.approx((second.dispatch_received-first.dispatch_received).total_seconds()/3600)
    with pytest.raises(ValueError, match='revision_not_forward'):
        compare_gauge_editions(second, first)
    with pytest.raises(ValueError, match='different_work_orders'):
        other = next(row for row in listening_route_desk.district_watch_intake.records if row.key!=first.key and row.logger_revision==1)
        compare_gauge_editions(first, replace(other, logger_revision=2))
