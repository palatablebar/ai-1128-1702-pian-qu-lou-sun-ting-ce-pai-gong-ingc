from dataclasses import replace
from datetime import timedelta

import pytest

from meterdistrict.leak_workorders.domain import listening_route_eligibility
from meterdistrict.leak_workorders.service import propose_listening_route_line
from meterdistrict.settings import COHORTS


@pytest.mark.parametrize('case', ((2, (34, 45, 25), 4, 'school_access_closed', (2, 1, 1)), (2, (34, 45, 25), 5, None, (2, 1, 2))))
def test_specific_domain_transition(case, listening_route_desk, listening_route_eligible):
    group, values, remaining, expected_hold, expected_channels = case
    due = listening_route_desk.gauge_edition_window.gauge_edition_frozen_at + timedelta(hours=remaining)
    row = replace(listening_route_eligible, customer_class=COHORTS[group], values=values, required_teams=3,
                  live_flow_test=False, quiet_window=True, stop_service_limit=due)
    listening_route_channels, hold, rule, multiplier = listening_route_eligibility(row, remaining)
    assert listening_route_channels == expected_channels
    assert hold == expected_hold
    assert rule.strip()
    assert multiplier > 0
    dispatched = propose_listening_route_line(row, listening_route_desk.forecasts[listening_route_eligible.key], listening_route_desk.gauge_edition_window.gauge_edition_frozen_at)
    assert dispatched.listening_route_resource_units == expected_channels
    assert dispatched.listening_route_hold_reason == expected_hold
    assert dispatched.rule == rule
    assert dispatched.listening_route_hours_left == remaining


def test_domain_hold_cannot_consume_capacity(listening_route_desk, listening_route_eligible):
    from meterdistrict.leak_workorders.service import prepare_listening_route
    config = listening_route_desk.listening_route_capacity(80)
    group, values, hours, hold, _ = (2, (34, 45, 25), 4, 'school_access_closed', (2, 1, 1))
    district_watch = replace(listening_route_eligible, customer_class=COHORTS[group], values=values, required_teams=3,
                      live_flow_test=False, quiet_window=True,
                      stop_service_limit=listening_route_desk.gauge_edition_window.gauge_edition_frozen_at + timedelta(hours=hours))
    acoustic_recheck = listening_route_desk.forecasts[listening_route_eligible.key]
    job = propose_listening_route_line(district_watch, acoustic_recheck, listening_route_desk.gauge_edition_window.gauge_edition_frozen_at)
    decision = prepare_listening_route([job], config)
    assert decision.rows[0].reason == hold
    assert decision.rows[0].status == 'held'
    assert decision.remaining == config.total
    assert tuple(a+b for a,b in zip(decision.listening_route_unused_channels,decision.listening_route_protected_units)) == config.listening_route_channels
