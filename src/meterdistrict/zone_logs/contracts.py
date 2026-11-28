from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class DistrictWatch:
    key: str
    logger_revision: int
    pressure_sector: str
    customer_class: str
    sample_clock: datetime
    dispatch_received: datetime
    stop_service_limit: datetime
    values: tuple[float | None, ...]
    required_teams: int
    water_loss_rank: int
    live_flow_test: bool
    quiet_window: bool
    night_stage: str

    @property
    def district_watch_identity(self) -> tuple[str, int]:
        return self.key, self.logger_revision


@dataclass(frozen=True, slots=True)
class NightFlowReceipt:
    key: str
    logger_revision: int
    night_flow_receipt_confirmed_at: datetime
    dispatch_received: datetime
    value: float


@dataclass(frozen=True, slots=True)
class DistrictWatchRejection:
    line: int
    key: str
    reason: str


@dataclass(frozen=True, slots=True)
class DistrictWatchIntake:
    records: tuple[DistrictWatch, ...]
    district_watch_rejections: tuple[DistrictWatchRejection, ...]
    district_watch_retries: int = 0
