from collections import defaultdict
from math import isfinite
from statistics import fmean, median

import numpy as np

from ..pipe_signals.service import encode_district_watch, fit_district_watch_reference
from ..settings import CLASSIFIER, SIGNALS, TARGET_MAX
from .contracts import WaterLossEstimateFit, WaterLossEstimate
from .estimator import fit_water_loss_estimate_estimator


def historical_reference(night_flow_receipt_outcomes):
    ordered = sorted(night_flow_receipt_outcomes)
    trimmed = len(ordered) // 10
    usable = ordered[trimmed:len(ordered) - trimmed]
    return fmean(usable)


def fit(district_watch_history):
    pairs = tuple(district_watch_history)
    if len(pairs) < 24:
        raise ValueError('insufficient_fit_history')
    district_watch_reference = fit_district_watch_reference(pair.district_watch for pair in pairs)
    night_flow_receipt_outcomes = [pair.target for pair in pairs]
    if CLASSIFIER and len(set(night_flow_receipt_outcomes)) < 2:
        raise ValueError('single_class_history')
    if not all(isfinite(value) and 0 <= value <= TARGET_MAX for value in night_flow_receipt_outcomes):
        raise ValueError('outcome_outside_target')
    pooled = historical_reference(night_flow_receipt_outcomes)
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair.district_watch.customer_class].append(pair.target)
    baselines = {group: (historical_reference(values) * len(values) + 6 * pooled) / (len(values) + 6)
                 for group, values in grouped.items()}
    matrix = np.asarray([encode_district_watch(district_watch_reference, pair.district_watch).vector for pair in pairs], dtype=float)
    water_loss_estimate_model = fit_water_loss_estimate_estimator(matrix, np.asarray(night_flow_receipt_outcomes))
    return WaterLossEstimateFit(water_loss_estimate_model, district_watch_reference, pooled, baselines, len(pairs))


def bulk(water_loss_estimate_fit, entries):
    array = np.asarray(entries, dtype=float)
    water_loss_estimate = water_loss_estimate_fit.water_loss_estimate_estimator.predict_proba(array)[:, 1] if CLASSIFIER else water_loss_estimate_fit.water_loss_estimate_estimator.predict(array)
    return np.clip(water_loss_estimate, 0, TARGET_MAX).tolist()


def estimate_district_watch(water_loss_estimate_fit, district_watch, attribution=False):
    actual = encode_district_watch(water_loss_estimate_fit.district_watch_reference, district_watch)
    variants = [actual.vector]
    if attribution:
        for index, scale in enumerate(water_loss_estimate_fit.district_watch_reference.district_watch_scales):
            variants.append(encode_district_watch(water_loss_estimate_fit.district_watch_reference, district_watch, (index, scale.center)).vector)
    predicted, *counterfactual = bulk(water_loss_estimate_fit, variants)
    if not isfinite(predicted):
        raise ValueError('nonfinite_prediction')
    differences = [(signal[1], predicted - result) for signal, result in zip(SIGNALS, counterfactual)]
    ordered = tuple(sorted(differences, key=lambda item: (-abs(item[1]), item[0])))
    return WaterLossEstimate(district_watch.key, predicted, water_loss_estimate_fit.baseline_for(district_watch.customer_class), actual, ordered)


def estimate_district_watch_batch(water_loss_estimate_fit, district_watchs):
    rows = tuple(district_watchs)
    if not rows:
        return ()
    encodings = [encode_district_watch(water_loss_estimate_fit.district_watch_reference, district_watch) for district_watch in rows]
    values = bulk(water_loss_estimate_fit, [item.vector for item in encodings])
    return tuple(WaterLossEstimate(row.key, value, water_loss_estimate_fit.baseline_for(row.customer_class), district_watch_vector, ())
                 for row, value, district_watch_vector in zip(rows, values, encodings, strict=True))


def water_loss_estimate_sensitivity(water_loss_estimate_fit, district_watch, fractions=(.1, .25)):
    from .sensitivity import signed_perturbations, summarize_perturbation
    base = estimate_district_watch(water_loss_estimate_fit, district_watch).value
    result = []
    for field, district_watch_observed, raw_probes, probes in signed_perturbations(district_watch, water_loss_estimate_fit.district_watch_reference, fractions):
        variations = estimate_district_watch_batch(water_loss_estimate_fit, probes)
        result.append({'signal': field, **summarize_perturbation(base, variations, raw_probes, fractions, district_watch_observed)})
    return {'key': district_watch.key, 'base': base, 'signals': result}


def spot_effect(water_loss_estimate_fit, district_watchs, chosen):
    from .spotcheck import group_effect
    return group_effect(water_loss_estimate_fit, district_watchs, chosen)


def worst_cases(water_loss_estimate_fit, acoustic_recheck_holdout, limit=6):
    if not 1 <= limit <= 20:
        raise ValueError('invalid_failure_limit')
    rows = []
    for pair in acoustic_recheck_holdout:
        result = estimate_district_watch(water_loss_estimate_fit, pair.district_watch)
        error = abs(result.value - pair.target)
        water_loss_estimate_baseline = abs(result.water_loss_estimate_baseline - pair.target)
        if error > water_loss_estimate_baseline:
            rows.append({'key': pair.district_watch.key, 'cohort': pair.district_watch.customer_class,
                         'estimate': round(result.value, 3), 'baseline': round(result.water_loss_estimate_baseline, 3),
                         'residual': round(result.value - pair.target, 3), 'miss': round(error, 3)})
    return sorted(rows, key=lambda row: (-row['miss'], row['key']))[:limit]
