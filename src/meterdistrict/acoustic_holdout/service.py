from collections import defaultdict

from ..leak_elastic.service import estimate_district_watch_batch
from ..settings import COHORTS, TARGET_MAX, MIN_GROUP, CLASSIFIER
from .contracts import AcousticRecheckReport, AcousticRecheck
from .validation import water_loss_estimate_calibration_bins, water_loss_estimate_metric_name, summarize


def replay_listening_route(water_loss_estimate_fit, acoustic_recheck_holdout):
    estimates = estimate_district_watch_batch(water_loss_estimate_fit, (example.district_watch for example in acoustic_recheck_holdout))
    all_pairs = []
    groups = defaultdict(list)
    for example, water_loss_estimate in zip(acoustic_recheck_holdout, estimates, strict=True):
        actual_estimate = (example.target, water_loss_estimate)
        all_pairs.append(actual_estimate)
        groups[example.district_watch.customer_class].append(actual_estimate)
    combined = summarize(all_pairs)
    acceptable = combined.count >= 16 and combined.water_loss_estimate_error <= combined.water_loss_estimate_baseline_error * 1.05
    reason = ('backcheck_ok' if acceptable else 'holdout_too_small' if combined.count < 16
              else 'baseline_better')
    if acceptable and CLASSIFIER and len({actual for actual, _ in all_pairs}) < 2:
        acceptable, reason = False, 'holdout_single_class'
    return AcousticRecheckReport(combined, {group: summarize(groups[group]) for group in COHORTS},
                     water_loss_estimate_calibration_bins(all_pairs), acceptable, reason, water_loss_estimate_metric_name())


def review_water_loss_estimate(district_watch, water_loss_estimate, acoustic_recheck_report):
    evidence = water_loss_estimate.feature_evidence
    group = acoustic_recheck_report.groups.get(district_watch.customer_class)
    reason = None
    requires_review = False
    if not evidence.water_loss_estimate_known_group or evidence.water_loss_estimate_group_support < MIN_GROUP:
        reason, requires_review = 'unknown_or_sparse_cohort', True
    elif len(evidence.missing) >= 2:
        reason, requires_review = 'insufficient_readings', True
    elif len(evidence.water_loss_estimate_out_of_reference) >= 2:
        reason, requires_review = 'outlying_signals', True
    elif not acoustic_recheck_report.usable:
        reason = acoustic_recheck_report.reason
    elif group.count >= MIN_GROUP and group.water_loss_estimate_error > group.water_loss_estimate_baseline_error * 1.25:
        reason = 'local_baseline_better'
    chosen = water_loss_estimate.water_loss_estimate_baseline if reason else water_loss_estimate.value
    band = group.water_loss_estimate_error_width if group and group.count >= MIN_GROUP else acoustic_recheck_report.overall.water_loss_estimate_error_width
    width = band if band is not None else TARGET_MAX
    lower, upper = max(0.0, chosen - width), min(TARGET_MAX, chosen + width)
    # Blend expected severity with the holdout-based upper scenario.
    water_loss_estimate_exposure = .70 * chosen + .30 * upper if reason is None else upper
    return AcousticRecheck(chosen, lower, upper, reason, requires_review, water_loss_estimate_exposure)


def acoustic_recheck_register(district_watchs, water_loss_estimates, acoustic_recheck_report):
    result = defaultdict(lambda: {'tickets': 0, 'manual': 0, 'fallback': 0, 'flags': {}})
    for row in district_watchs:
        decision = review_water_loss_estimate(row, water_loss_estimates[row.key], acoustic_recheck_report)
        group = result[row.customer_class]
        group['tickets'] += 1
        if decision.requires_review:
            group['manual'] += 1
        if decision.fallback is not None:
            group['fallback'] += 1
            group['flags'][decision.fallback] = group['flags'].get(decision.fallback, 0) + 1
    return dict(result)


def acoustic_log_eligibility(acoustic_recheck_report):
    reasons = []
    if not acoustic_recheck_report.usable:
        reasons.append(acoustic_recheck_report.reason)
    if acoustic_recheck_report.overall.count < 16:
        reasons.append('holdout_under_sixteen')
    if acoustic_recheck_report.overall.water_loss_estimate_error > acoustic_recheck_report.overall.water_loss_estimate_baseline_error:
        reasons.append('model_worse_than_historical_baseline')
    if any(group.count < MIN_GROUP for group in acoustic_recheck_report.groups.values()):
        reasons.append('cohort_support_incomplete')
    return {'blocked': bool(reasons), 'reasons': reasons, 'metric': acoustic_recheck_report.metric,
            'count': acoustic_recheck_report.overall.count, 'model_loss': acoustic_recheck_report.overall.water_loss_estimate_error,
            'baseline_loss': acoustic_recheck_report.overall.water_loss_estimate_baseline_error}
