from math import isfinite

from .scaling import district_watch_clip_scaled

DERIVED_SIGNALS = (('pressure_normalized_leak', '以压力工况修正的低谷流量', (0, 1)), ('aging_pressure_exposure', '管年与压差叠加负荷', (1, 2)))


def _indicators(values):
    min_flow, pressure_delta, pipe_years = values
    pressure_normalized_leak = min_flow / (1 + pressure_delta / 55)
    aging_pressure_exposure = pipe_years * pressure_delta / 55
    return pressure_normalized_leak, aging_pressure_exposure


def derived_profile(district_watch_scales, values):
    centers = tuple(scale.center for scale in district_watch_scales)
    filled = tuple(center if raw is None else raw for raw, center in zip(values, centers, strict=True))
    raw_indicators = _indicators(filled)
    reference_indicators = _indicators(centers)
    width = 65
    return tuple({'signal': name, 'label': label, 'value': round(value, 5),
                   'uses_imputation': any(values[index] is None for index in indices),
                   'feature': district_watch_clip_scaled((value - center) / max(minimum_width, abs(center)))}
                 for (name, label, indices), value, center, minimum_width in zip(
                     DERIVED_SIGNALS, raw_indicators, reference_indicators, (width / 6, .5), strict=True)
                 if isfinite(value))
