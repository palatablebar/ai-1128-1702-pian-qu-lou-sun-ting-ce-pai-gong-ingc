import pytest
from dataclasses import replace

from meterdistrict.workflow import ListeningRouteDesk


@pytest.fixture(scope='session')
def listening_route_desk():
    return ListeningRouteDesk()


@pytest.fixture
def visible(listening_route_desk):
    return next(iter(listening_route_desk.active_district_watchs.values()))


@pytest.fixture
def listening_route_eligible(listening_route_desk):
    return next(listening_route_desk.active_district_watchs[item['key']] for item in listening_route_desk.listening_route()['rows'] if item['status'] == 'scheduled')
