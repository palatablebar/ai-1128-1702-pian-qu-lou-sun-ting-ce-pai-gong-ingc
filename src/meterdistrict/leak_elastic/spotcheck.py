from collections import defaultdict
from math import fsum

from .service import estimate_district_watch_batch


def group_effect(water_loss_estimate_fit, district_watchs, chosen):
    rows = tuple(district_watchs)
    if len(rows) < 4:
        raise ValueError('too_few_spot_rows')
    estimates = estimate_district_watch_batch(water_loss_estimate_fit, (row for row in rows))
    buckets = defaultdict(list)
    for row, estimate in zip(rows, estimates, strict=True):
        buckets[row.customer_class].append(estimate.value - estimate.water_loss_estimate_baseline)
    result = []
    for customer_class in sorted(buckets):
        values = buckets[customer_class]
        result.append({'cohort': customer_class, 'rows': len(values), 'mean_shift': round(fsum(values) / len(values), 5)})
    ordered = {entry['cohort']: entry for entry in result}
    if chosen not in ordered:
        raise ValueError('unknown_spot_group')
    return {'chosen': chosen, 'groups': result, 'completed': ordered[chosen]['rows'] >= 2}
