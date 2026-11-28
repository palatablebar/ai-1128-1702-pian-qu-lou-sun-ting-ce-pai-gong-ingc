from dataclasses import replace

import pytest

from meterdistrict.pipe_signals.scaling import district_watch_percentile, district_watch_scale_for
from meterdistrict.pipe_signals.service import describe_water_loss_estimate_inputs, encode_district_watch, fit_district_watch_reference
from meterdistrict.settings import COHORTS, SIGNALS


def test_trap_32_constant_signal_keeps_nonzero_scale():
    # TRAP-32
    name, _, minimum, maximum = SIGNALS[1]
    estimate_district_watch = district_watch_scale_for([minimum] * 10, SIGNALS[1])
    assert estimate_district_watch.span > 0
    assert estimate_district_watch.position(minimum) == 0
    assert estimate_district_watch.position(maximum) > 0
    assert estimate_district_watch.lower == minimum == estimate_district_watch.upper


def test_trap_37_missing_flag_has_its_own_feature(listening_route_desk, visible):
    # TRAP-37
    ref = listening_route_desk.water_loss_estimate_model.district_watch_reference
    blank = replace(visible, values=(None, *visible.values[1:]))
    refilled = replace(visible, values=(ref.district_watch_scales[0].center, *visible.values[1:]))
    a, b = encode_district_watch(ref, blank), encode_district_watch(ref, refilled)
    assert a.vector[0] == b.vector[0] == 0
    assert a.vector[3] == 1 and b.vector[3] == 0
    assert SIGNALS[0][0] in a.missing
    assert SIGNALS[0][0] not in b.missing


def test_unknown_group_has_all_zero_one_hot(listening_route_desk, visible):
    ref = listening_route_desk.water_loss_estimate_model.district_watch_reference
    row = replace(visible, customer_class='新工业区')
    district_watch_vector = encode_district_watch(ref, row)
    assert not district_watch_vector.water_loss_estimate_known_group
    assert district_watch_vector.water_loss_estimate_group_support == 0
    assert sum(district_watch_vector.vector[-len(COHORTS):]) == 0
    assert len(district_watch_vector.vector) == len(ref.names)


def test_fit_requires_training_data_only_and_minimum_size(listening_route_desk):
    with pytest.raises(ValueError, match='too_few_training_tickets'):
        fit_district_watch_reference([listening_route_desk.district_watch_population.water_loss_estimate_training[0].district_watch])
    for field in describe_water_loss_estimate_inputs(listening_route_desk.water_loss_estimate_model.district_watch_reference)['training_bounds'].values():
        assert field['nonmissing'] <= len(listening_route_desk.district_watch_population.water_loss_estimate_training)
        assert field['p05'] <= field['center'] <= field['p95']


def test_scale_detects_all_missing_training_column():
    field = SIGNALS[2]
    with pytest.raises(ValueError, match=f'training_signal_empty:{field[0]}'):
        district_watch_scale_for([None, None, None], field)


@pytest.mark.parametrize(('cut', 'expected'), [(0, 2), (.25, 5), (.5, 8), (.75, 10), (1, 12)])
def test_percentile_linear_interpolation(cut, expected):
    assert district_watch_percentile([8, 12, 2], cut) == expected


def test_counterfactual_preserves_other_feature_coordinates(listening_route_desk, visible):
    district_watch_reference = listening_route_desk.water_loss_estimate_model.district_watch_reference
    original = encode_district_watch(district_watch_reference, visible)
    changed = encode_district_watch(district_watch_reference, visible, (0, district_watch_reference.district_watch_scales[0].center))
    assert changed.vector[0] == 0.0
    assert changed.vector[1:3] == original.vector[1:3]
    assert changed.vector[-3:] == original.vector[-3:]


def test_outside_reference_is_recorded_before_clipping(listening_route_desk, visible):
    district_watch_reference = listening_route_desk.water_loss_estimate_model.district_watch_reference
    row = replace(visible, values=(1e9, visible.values[1], visible.values[2]))
    result = encode_district_watch(district_watch_reference, row)
    assert result.vector[0] == 5
    assert SIGNALS[0][0] in result.water_loss_estimate_out_of_reference


def test_population_counts_reconcile_to_training_and_live(listening_route_desk):
    acoustic_recheck_report = listening_route_desk.acoustic_recheck_signal_summary()
    populations = acoustic_recheck_report['population']
    assert {row['signal'] for row in populations} == {field[0] for field in SIGNALS}
    for row in populations:
        assert sum(row['reference']) == len(listening_route_desk.district_watch_population.water_loss_estimate_training)
        assert sum(row['current']) == len(listening_route_desk.active_district_watchs)
        assert row['missing_now'] == row['current'][-1]
        assert row['psi'] >= 0
        assert row['missing_then'] == row['reference'][-1]
    groups = acoustic_recheck_report['cohorts']
    assert sum(row['tickets'] for row in groups.values()) == len(listening_route_desk.active_district_watchs)
    assert any(row['manual'] for row in groups.values())


def test_population_index_uses_one_frozen_bin_definition():
    from meterdistrict.pipe_signals.drift import district_watch_cutpoints, district_watch_histogram, district_watch_population_distance
    water_loss_estimate_training = [0, 0, 1, 2, None, 1, 3]
    bins = district_watch_cutpoints(water_loss_estimate_training)
    clean = district_watch_histogram(bins, water_loss_estimate_training)
    drifted = district_watch_histogram(bins, [None] * len(water_loss_estimate_training))
    assert len(clean) == len(drifted)
    assert clean[-1] == 1
    assert drifted[-1] == len(water_loss_estimate_training)
    assert district_watch_population_distance(clean, clean) == 0
    assert district_watch_population_distance(clean, drifted) > .25
    assert district_watch_population_distance(clean, [0] * len(clean)) is None
    with pytest.raises(ValueError, match='incompatible'):
        district_watch_population_distance(clean, [1])


def test_group_dispersion_uses_shrinkage_and_names_supported_groups(listening_route_desk):
    acoustic_recheck_report = listening_route_desk.acoustic_recheck_signal_summary()
    spread = acoustic_recheck_report['cohorts']
    dispersion = __import__(f'meterdistrict.pipe_signals.service', fromlist=['dispersion_report']).dispersion_report(listening_route_desk.district_watch_population)
    assert dispersion['support'] == len(listening_route_desk.district_watch_population.water_loss_estimate_training)
    assert set(dispersion['groups']) == set(listening_route_desk.water_loss_estimate_model.district_watch_reference.support)
    assert all(0 <= value['value'] < 4 for value in dispersion['groups'].values())
    assert all(value['supported'] for value in dispersion['groups'].values())
    assert dispersion['total_groups'] == len({pair.district_watch.customer_class for pair in listening_route_desk.district_watch_population.water_loss_estimate_training})


def test_dispersion_refuses_single_row_or_negative_support(listening_route_desk):
    from meterdistrict.pipe_signals.dispersion import target_spread
    with pytest.raises(ValueError, match='invalid_spread_support'):
        target_spread(listening_route_desk.district_watch_population.water_loss_estimate_training, 0)
    with pytest.raises(ValueError, match='insufficient_target_rows'):
        target_spread(listening_route_desk.district_watch_population.water_loss_estimate_training[:1])


def test_group_effect_reports_counts_and_requires_live_rows(listening_route_desk):
    from meterdistrict.leak_elastic.service import spot_effect
    chosen = next(iter(listening_route_desk.active_district_watchs.values())).customer_class
    acoustic_recheck_report = spot_effect(listening_route_desk.water_loss_estimate_model, listening_route_desk.active_district_watchs.values(), chosen)
    assert acoustic_recheck_report['chosen'] == chosen
    assert sum(item['rows'] for item in acoustic_recheck_report['groups']) == len(listening_route_desk.active_district_watchs)
    assert all(item['rows'] > 0 for item in acoustic_recheck_report['groups'])
    with pytest.raises(ValueError, match='too_few_spot_rows'):
        spot_effect(listening_route_desk.water_loss_estimate_model, list(listening_route_desk.active_district_watchs.values())[:2], chosen)
