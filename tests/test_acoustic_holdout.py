from dataclasses import replace

import pytest

from meterdistrict.leak_elastic.service import estimate_district_watch
from meterdistrict.acoustic_holdout.service import replay_listening_route, review_water_loss_estimate
from meterdistrict.acoustic_holdout.validation import water_loss_estimate_calibration_bins, water_loss_estimate_error_band, loss
from meterdistrict.settings import CLASSIFIER, QUANTILE, TARGET_MAX


def test_trap_44_empty_reliability_bins_have_no_fake_zero(listening_route_desk):
    # TRAP-44
    calibration = water_loss_estimate_calibration_bins([])
    assert len(calibration) == 5
    assert all(item['size'] == 0 for item in calibration)
    assert all(item['predicted'] is None and item['observed'] is None for item in calibration)
    assert sum(item['size'] for item in listening_route_desk.acoustic_recheck_report.reliability) == len(listening_route_desk.district_watch_population.acoustic_recheck_holdout)


def test_sample_too_small_for_release_quality(listening_route_desk, visible):
    tiny = replay_listening_route(listening_route_desk.water_loss_estimate_model, listening_route_desk.district_watch_population.acoustic_recheck_holdout[:2])
    assert not tiny.usable
    assert tiny.reason == 'holdout_too_small'
    assert tiny.overall.count == 2
    acoustic_recheck = review_water_loss_estimate(visible, estimate_district_watch(listening_route_desk.water_loss_estimate_model, visible), tiny)
    assert acoustic_recheck.fallback
    assert 0 <= acoustic_recheck.lower <= acoustic_recheck.chosen <= acoustic_recheck.upper <= TARGET_MAX


def test_trap_43_unknown_cohort_cannot_be_automatically_dispatched(listening_route_desk, visible):
    # TRAP-43
    unknown = replace(visible, customer_class='迁入待验')
    water_loss_estimate = estimate_district_watch(listening_route_desk.water_loss_estimate_model, unknown)
    result = review_water_loss_estimate(unknown, water_loss_estimate, listening_route_desk.acoustic_recheck_report)
    assert result.requires_review
    assert result.fallback == 'unknown_or_sparse_cohort'
    assert result.chosen == water_loss_estimate.water_loss_estimate_baseline


def test_two_missing_signals_route_to_manual_review(listening_route_desk, listening_route_eligible):
    district_watch = replace(listening_route_eligible, values=(None, None, listening_route_eligible.values[-1]))
    water_loss_estimate = estimate_district_watch(listening_route_desk.water_loss_estimate_model, district_watch)
    evidence = review_water_loss_estimate(district_watch, water_loss_estimate, listening_route_desk.acoustic_recheck_report)
    assert evidence.fallback == 'insufficient_readings'
    assert evidence.requires_review is True


def test_report_compares_against_the_same_holdout(listening_route_desk):
    backtest = listening_route_desk.acoustic_recheck_report
    assert sum(group.count for group in backtest.groups.values()) == backtest.overall.count
    assert backtest.overall.water_loss_estimate_error >= 0
    assert backtest.overall.water_loss_estimate_baseline_error > 0
    assert backtest.usable
    assert backtest.overall.water_loss_estimate_error < backtest.overall.water_loss_estimate_baseline_error


def test_non_symmetric_quantile_loss_or_symmetric_baseline():
    under, over = loss(1.0, .5), loss(.5, 1.0)
    if QUANTILE is None:
        assert under == over == (.25 if CLASSIFIER else .5)
    else:
        assert under == pytest.approx(.425)
        assert over == pytest.approx(.075)


def test_uncertainty_band_uses_order_statistic():
    assert water_loss_estimate_error_band([]) is None
    assert water_loss_estimate_error_band([7, 1, 4, 2], .5) == 4
    assert water_loss_estimate_error_band([.2], .9) == .2


def test_extreme_probabilities_land_in_last_bin(listening_route_desk, visible):
    predicted = replace(estimate_district_watch(listening_route_desk.water_loss_estimate_model, visible), value=TARGET_MAX)
    bins = water_loss_estimate_calibration_bins([(TARGET_MAX, predicted)])
    assert bins[-1]['size'] == 1
    assert bins[-1]['observed'] == TARGET_MAX
    assert bins[-1]['predicted'] == TARGET_MAX


def test_replace_gate_names_each_blocker_instead_of_boole(listening_route_desk):
    from meterdistrict.acoustic_holdout.service import acoustic_log_eligibility
    assert not acoustic_log_eligibility(listening_route_desk.acoustic_recheck_report)['blocked']
    weak = replace(listening_route_desk.acoustic_recheck_report, overall=replace(listening_route_desk.acoustic_recheck_report.overall, water_loss_estimate_error=listening_route_desk.acoustic_recheck_report.overall.water_loss_estimate_baseline_error + 1))
    gate = acoustic_log_eligibility(weak)
    assert gate['blocked'] and 'model_worse_than_historical_baseline' in gate['reasons']
    assert gate['count'] == weak.overall.count
    assert gate['model_loss'] == weak.overall.water_loss_estimate_error
    assert gate['baseline_loss'] == weak.overall.water_loss_estimate_baseline_error
