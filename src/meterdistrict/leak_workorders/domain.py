from ..settings import COHORTS



def listening_route_protected_units(listening_route_capacity):
    """保留位与调度可用位分别记账。"""
    protected = (0, 0, 0)
    return tuple(min(available, amount) for available, amount in zip(listening_route_capacity.listening_route_channels, protected, strict=True))


def listening_route_eligibility(district_watch, hours):
    """学校水区必须安排备用听音班组。"""
    flow, delta, years = district_watch.values
    school = district_watch.customer_class == COHORTS[2]
    echo_repeat = (delta or 0) > 38 and (years or 0) > 21
    teams = 2 if school else 1
    if school and hours < 5:
        return (teams, 1, 1), 'school_access_closed', '双班组同步预约需要五小时', .9
    return (teams, 1, 2 if echo_repeat else 1), None, '双班组听测' if school else '长管段多点复核', 1.2 if echo_repeat and (flow or 0) > 32 else 1.0


def prioritize(district_watch, remaining, listening_route_resource_units, estimated_adverse, multiplier):
    """对持续漏失按难约复测、在管年限和覆盖班组计算每班组能核验的漏失。"""
    risk = estimated_adverse / 80
    if not any(listening_route_resource_units):
        return .1 * district_watch.water_loss_rank
    flow, pressure, pipe_age = (value if value is not None else 0 for value in district_watch.values)
    persistent_flow = max(0, flow - .25 * pressure) / 65
    repeat_factor = 1 + pipe_age / 76 + max(0, 12 - remaining) / 48
    return (.1 + risk * .8 + persistent_flow * .2) * district_watch.water_loss_rank * repeat_factor * multiplier / listening_route_resource_units[0]
