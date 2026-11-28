from dataclasses import replace
from math import isfinite

import pytest

from meterdistrict.leak_elastic.service import fit, estimate_district_watch, estimate_district_watch_batch
from meterdistrict.settings import CLASSIFIER, SIGNALS, TARGET_MAX


def test_trap_54_batch_order_does_not_change_a_forecast(listening_route_desk):
    # TRAP-54
    live = list(listening_route_desk.active_district_watchs.values())
    forward = estimate_district_watch_batch(listening_route_desk.water_loss_estimate_model, live)
    reverse = {p.key: p.value for p in estimate_district_watch_batch(listening_route_desk.water_loss_estimate_model, reversed(live))}
    for district_watch, result in zip(live, forward, strict=True):
        direct = estimate_district_watch(listening_route_desk.water_loss_estimate_model, district_watch)
        assert result.key == district_watch.key
        assert result.value == pytest.approx(reverse[district_watch.key])
        assert result.value == pytest.approx(direct.value)


def test_effects_are_one_measurement_at_a_time(listening_route_desk, visible):
    result = estimate_district_watch(listening_route_desk.water_loss_estimate_model, visible, attribution=True)
    assert set(label for label, _ in result.effects) == {row[1] for row in SIGNALS}
    magnitudes = [abs(delta) for _, delta in result.effects]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert all(isfinite(delta) for delta in magnitudes)


def test_model_outcomes_in_declared_units(listening_route_desk):
    outputs = estimate_district_watch_batch(listening_route_desk.water_loss_estimate_model, listening_route_desk.active_district_watchs.values())
    assert all(0 <= item.value <= TARGET_MAX for item in outputs)
    assert len({round(item.value, 5) for item in outputs}) >= 3
    assert all(0 <= item.water_loss_estimate_baseline <= TARGET_MAX for item in outputs)


def test_empty_inputs_do_not_pass_to_estimator(listening_route_desk):
    assert estimate_district_watch_batch(listening_route_desk.water_loss_estimate_model, []) == ()
    with pytest.raises(ValueError, match='insufficient_fit_history'):
        fit(listening_route_desk.district_watch_population.water_loss_estimate_training[:2])


def test_trap_31_nonfinite_training_target_is_rejected(listening_route_desk):
    # TRAP-31
    district_watch_history = list(listening_route_desk.district_watch_population.water_loss_estimate_training[:80])
    sample = district_watch_history[0]
    district_watch_history[0] = replace(sample, night_flow_receipt=replace(sample.night_flow_receipt, value=float('nan')))
    with pytest.raises(ValueError, match='outcome_outside_target'):
        fit(district_watch_history)


def test_unknown_cohort_falls_back_to_pooled_value(listening_route_desk, visible):
    watch = replace(visible, customer_class='未纳入校验类别')
    result = estimate_district_watch(listening_route_desk.water_loss_estimate_model, watch)
    assert result.water_loss_estimate_baseline == listening_route_desk.water_loss_estimate_model.pooled
    assert not result.feature_evidence.water_loss_estimate_known_group


def test_trap_51_retraining_same_frozen_window_is_reproducible(listening_route_desk, visible):
    # TRAP-51
    second = fit(listening_route_desk.district_watch_population.water_loss_estimate_training)
    first_scored = estimate_district_watch(listening_route_desk.water_loss_estimate_model, visible, attribution=True)
    second_scored = estimate_district_watch(second, visible, attribution=True)
    assert first_scored.value == pytest.approx(second_scored.value)
    assert second.water_loss_estimate_training_size == listening_route_desk.water_loss_estimate_model.water_loss_estimate_training_size
    assert second.district_watch_reference.district_watch_scales == listening_route_desk.water_loss_estimate_model.district_watch_reference.district_watch_scales


def test_probe_keeps_units_and_respects_contract(listening_route_desk, listening_route_eligible):
    from meterdistrict.leak_elastic.service import water_loss_estimate_sensitivity
    result = water_loss_estimate_sensitivity(listening_route_desk.water_loss_estimate_model, listening_route_eligible)
    assert result['base'] == estimate_district_watch(listening_route_desk.water_loss_estimate_model, listening_route_eligible).value
    assert result['key'] == listening_route_eligible.key
    for series, (_, name, low, high), measured in zip(result['signals'], SIGNALS, listening_route_eligible.values, strict=True):
        assert series['signal'] == name
        if measured is None:
            assert not series['samples']
            assert series['swing'] is None
            continue
        assert len(series['samples']) == 4
        for sample in series['samples']:
            assert low <= sample['value'] <= high
            assert 0 <= sample['forecast'] <= TARGET_MAX
            assert sample['shift'] == pytest.approx(sample['forecast'] - result['base'], abs=1e-5)


@pytest.mark.parametrize('fraction', [-1, 0, .51, float('nan')])
def test_probe_rejects_out_of_contract_perturbation(listening_route_desk, listening_route_eligible, fraction):
    from meterdistrict.leak_elastic.service import water_loss_estimate_sensitivity
    with pytest.raises(ValueError, match='invalid_perturbation_fraction'):
        water_loss_estimate_sensitivity(listening_route_desk.water_loss_estimate_model, listening_route_eligible, (fraction,))


def test_worst_case_list_never_claims_cases_where_baseline_was_better(listening_route_desk):
    from meterdistrict.leak_elastic.service import worst_cases
    results = worst_cases(listening_route_desk.water_loss_estimate_model, listening_route_desk.district_watch_population.acoustic_recheck_holdout)
    assert len(results) <= 6
    assert all(row['miss'] > 0 for row in results)
    assert [row['miss'] for row in results] == sorted((row['miss'] for row in results), reverse=True)
    assert all(row['miss'] == round(abs(row['residual']), 3) for row in results)
    with pytest.raises(ValueError, match='invalid_failure_limit'):
        worst_cases(listening_route_desk.water_loss_estimate_model, listening_route_desk.district_watch_population.acoustic_recheck_holdout, 0)


def test_no_fabricated_spot_group_is_accepted(listening_route_desk):
    from meterdistrict.leak_elastic.service import spot_effect
    from meterdistrict.leak_elastic.spotcheck import group_effect
    with pytest.raises(ValueError, match='unknown_spot_group'):
        group_effect(listening_route_desk.water_loss_estimate_model, listening_route_desk.active_district_watchs.values(), '不存在的分类')
    acoustic_recheck_report = spot_effect(listening_route_desk.water_loss_estimate_model, listening_route_desk.active_district_watchs.values(), next(iter(listening_route_desk.active_district_watchs.values())).customer_class)
    assert all(isinstance(item['mean_shift'], float) for item in acoustic_recheck_report['groups'])
