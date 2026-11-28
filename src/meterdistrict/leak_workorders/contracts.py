from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ListeningRouteCapacity:
    total: int
    listening_route_channels: tuple[int, ...]
    area_limit: int

    def __post_init__(self):
        if self.total < 0 or self.area_limit < 1 or any(value < 0 for value in self.listening_route_channels):
            raise ValueError('invalid_capacity')


@dataclass(frozen=True, slots=True)
class ListeningRouteCandidate:
    key: str
    pressure_sector: str
    customer_class: str
    listening_route_resource_units: tuple[int, ...]
    required_teams: int
    listening_route_priority: float
    listening_route_hold_reason: str | None
    rule: str
    listening_route_hours_left: float
    water_loss_rank: int

    def __post_init__(self):
        if len(self.listening_route_resource_units) != 3 or self.required_teams < 1 or any(cost < 0 for cost in self.listening_route_resource_units):
            raise ValueError('invalid_work_cost')


@dataclass(frozen=True, slots=True)
class ListeningRouteLine:
    propose_listening_route_line: ListeningRouteCandidate
    status: str
    reason: str

    def district_watch_reference(self):
        item = self.propose_listening_route_line
        return {
            'key': item.key, 'area': item.pressure_sector, 'cohort': item.customer_class,
            'costs': item.listening_route_resource_units, 'demand': item.required_teams, 'status': self.status, 'reason': self.reason,
            'priority': round(item.listening_route_priority, 4), 'rule': item.rule, 'remaining_hours': item.listening_route_hours_left,
        }


@dataclass(frozen=True, slots=True)
class ListeningRoute:
    rows: tuple[ListeningRouteLine, ...]
    remaining: int
    listening_route_unused_channels: tuple[int, ...]
    listening_route_protected_units: tuple[int, ...]

    def listening_route_selected(self):
        return tuple(row for row in self.rows if row.status == 'scheduled')
