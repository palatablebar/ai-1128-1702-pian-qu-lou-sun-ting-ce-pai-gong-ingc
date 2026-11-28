from collections import Counter

from .contracts import DistrictWatchFeatureVector, DistrictWatchFeatureReference
from .scaling import fit_district_watch_scales, district_watch_clip_scaled
from .indicators import DERIVED_SIGNALS, derived_profile
from ..settings import SIGNALS, COHORTS


def fit_district_watch_reference(district_watchs) -> DistrictWatchFeatureReference:
    rows = tuple(district_watchs)
    if len(rows) < 12:
        raise ValueError('too_few_training_tickets')
    names = tuple(signal[0] for signal in SIGNALS)
    out = (*names, *(f'missing:{name}' for name in names),
           *(item[0] for item in DERIVED_SIGNALS),
           *(f'cohort:{name}' for name in COHORTS))
    return DistrictWatchFeatureReference(fit_district_watch_scales(rows), dict(Counter(r.customer_class for r in rows)), out)


def describe_water_loss_estimate_inputs(district_watch_reference: DistrictWatchFeatureReference):
    return {
        'cohort_support': district_watch_reference.support,
        'feature_order': district_watch_reference.names,
        'training_bounds': {
            name: {'center': stats.center, 'scale': stats.span, 'p05': stats.lower,
                   'p95': stats.upper, 'nonmissing': stats.nonmissing}
            for (name, *_), stats in zip(SIGNALS, district_watch_reference.district_watch_scales, strict=True)
        },
    }


def encode_district_watch(district_watch_reference: DistrictWatchFeatureReference, district_watch, replacement=None):
    values = list(district_watch.values)
    if replacement is not None:
        index, value = replacement
        values[index] = value
    normalized = []
    missing = []
    beyond = []
    district_watch_missing_flags = []
    for item, scale, (name, *_) in zip(values, district_watch_reference.district_watch_scales, SIGNALS, strict=True):
        if item is None:
            missing.append(name)
            normalized.append(0.0)
            district_watch_missing_flags.append(1.0)
        else:
            normalized.append(district_watch_clip_scaled(scale.position(item)))
            district_watch_missing_flags.append(0.0)
            if not scale.covers(item):
                beyond.append(name)
    interactions = [trace['feature'] for trace in derived_profile(district_watch_reference.district_watch_scales, values)]
    known = district_watch.customer_class in district_watch_reference.support
    cohort_encoding = [float(known and district_watch.customer_class == name) for name in COHORTS]
    return DistrictWatchFeatureVector(tuple([*normalized, *district_watch_missing_flags, *interactions, *cohort_encoding]), tuple(missing), tuple(beyond), known,
                    district_watch_reference.support.get(district_watch.customer_class, 0))


def drift_report(water_loss_estimate_training, active_district_watchs):
    from .drift import population
    return population((pair.district_watch for pair in water_loss_estimate_training), active_district_watchs)


def dispersion_report(district_watch_population):
    from .dispersion import target_spread
    labels = {pair.district_watch.customer_class for pair in district_watch_population.water_loss_estimate_training}
    spread = target_spread(district_watch_population.water_loss_estimate_training)
    return {'support': len(district_watch_population.water_loss_estimate_training), 'total_groups': len(labels),
            'groups': {name: {'value': value, 'supported': name in labels} for name, value in sorted(spread.items())}}


def explain_indicators(district_watch_reference, district_watch):
    return derived_profile(district_watch_reference.district_watch_scales, district_watch.values)
