from ..settings import SIGNALS


def physical_projection(district_watch, water_loss_estimate, listening_route_channels, centers=(33.5, 29.0, 19.5)):
    district_watchs = tuple(value if value is not None else fallback for value, fallback in zip(district_watch.values, centers, strict=True))
    night_flow, pressure_delta, pipe_years = district_watchs
    repeat_samples = max(1, listening_route_channels[2])
    reference_flow = max(0, night_flow - pressure_delta / 5)
    liters_at_risk = max(0, water_loss_estimate - .15 * reference_flow) * repeat_samples
    visit_hours = listening_route_channels[0] + repeat_samples / 3
    return {'excess_flow_m3': liters_at_risk, 'repeat_points': repeat_samples,
            'crew_hours': visit_hours, 'pipe_age_weighted_hours': visit_hours * (1 + pipe_years / 38)}


def listening_route_dispatch_evidence(district_watch, water_loss_estimate, assigned, centers, enabled=True):
    """Return the native proof attached to a decision and its immutable release."""
    substituted = tuple(spec[1] for value, spec in zip(district_watch.values, SIGNALS, strict=True) if value is None)
    if not enabled:
        physical = {}
    else:
        physical = physical_projection(district_watch, water_loss_estimate, assigned, centers)
    return {'name': '漏损核验机会', 'unit': '立方米', 'missing_inputs': substituted,
             'quantities': {metric: round(quantity, 4) for metric, quantity in physical.items()}}
