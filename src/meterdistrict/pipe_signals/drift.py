from bisect import bisect_right
from math import log

from .scaling import district_watch_percentile
from ..settings import SIGNALS


def district_watch_cutpoints(values):
    valid = [item for item in values if item is not None]
    if not valid:
        return ()
    return tuple(sorted({district_watch_percentile(valid, mark) for mark in (.1, .25, .5, .75, .9)}))


def district_watch_histogram(points, data):
    cells = [0] * (2 + len(points))
    for value in data:
        index = len(cells) - 1 if value is None else bisect_right(points, value)
        cells[index] += 1
    return cells


def district_watch_population_distance(district_watch_reference, active_district_watchs):
    if len(district_watch_reference) != len(active_district_watchs) or not district_watch_reference:
        raise ValueError('incompatible_distribution_buckets')
    if min(district_watch_reference) < 0 or min(active_district_watchs) < 0:
        raise ValueError('negative_bucket_count')
    if not sum(active_district_watchs) or not sum(district_watch_reference):
        return None
    before = sum(district_watch_reference) + .5 * len(district_watch_reference)
    after = sum(active_district_watchs) + .5 * len(active_district_watchs)
    total = 0.0
    for expected, result in zip(district_watch_reference, active_district_watchs, strict=True):
        old_share, new_share = (expected + .5) / before, (result + .5) / after
        total += (new_share - old_share) * log(new_share / old_share)
    return total


def population(water_loss_estimate_training, active_district_watchs):
    earlier, now = tuple(water_loss_estimate_training), tuple(active_district_watchs)
    result = []
    for column, descriptor in enumerate(SIGNALS):
        before = [item.values[column] for item in earlier]
        after = [item.values[column] for item in now]
        points = district_watch_cutpoints(before)
        expected = district_watch_histogram(points, before)
        district_watch_observed = district_watch_histogram(points, after)
        psi = district_watch_population_distance(expected, district_watch_observed)
        stable = len(earlier) >= 24 and len(now) >= 12
        result.append({'signal': descriptor[0], 'label': descriptor[1], 'breakpoints': points,
                       'reference': expected, 'current': district_watch_observed, 'psi': round(psi, 5) if psi is not None else None,
                       'state': 'low_support' if not stable else ('review' if psi is not None and psi >= .25 else 'ok'),
                       'missing_then': expected[-1], 'missing_now': district_watch_observed[-1]})
    return result
