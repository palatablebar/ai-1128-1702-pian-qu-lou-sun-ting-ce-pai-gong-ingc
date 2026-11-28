from math import floor
from statistics import median

from .contracts import Scale
from ..settings import SIGNALS


def district_watch_percentile(items, rank):
    if not items:
        raise ValueError('quantile_of_empty_signal')
    if not 0 <= rank <= 1:
        raise ValueError('invalid_quantile')
    ordered = sorted(items)
    offset = (len(ordered) - 1) * rank
    left = floor(offset)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (offset - left)


def district_watch_scale_for(values, field):
    name, _, low, high = field
    finite = [v for v in values if v is not None]
    if not finite:
        raise ValueError(f'training_signal_empty:{name}')
    mid = median(finite)
    spread = 2 * median(abs(value - mid) for value in finite)
    spread = max(spread, (high - low) / 120)
    return Scale(mid, spread, district_watch_percentile(finite, 0.05), district_watch_percentile(finite, 0.95), len(finite))


def fit_district_watch_scales(district_watchs):
    result = []
    for i, field in enumerate(SIGNALS):
        result.append(district_watch_scale_for((row.values[i] for row in district_watchs), field))
    return tuple(result)


def district_watch_clip_scaled(normalized, high=5.0):
    return max(-high, min(high, normalized))
