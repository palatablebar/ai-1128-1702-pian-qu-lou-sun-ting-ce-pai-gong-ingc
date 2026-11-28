from dataclasses import dataclass
from datetime import datetime, timedelta

from ..zone_logs.contracts import DistrictWatch, NightFlowReceipt


@dataclass(frozen=True, slots=True)
class GaugeEditionWindow:
    acoustic_recheck_holdout_start: datetime
    acoustic_recheck_holdout_end: datetime
    gauge_edition_frozen_at: datetime
    embargo_hours: int

    def __post_init__(self):
        dates = (self.acoustic_recheck_holdout_start, self.acoustic_recheck_holdout_end, self.gauge_edition_frozen_at)
        if any(point.utcoffset() is None for point in dates):
            raise ValueError('window_timezone_required')
        if not self.acoustic_recheck_holdout_start < self.acoustic_recheck_holdout_end <= self.gauge_edition_frozen_at or self.embargo_hours < 0:
            raise ValueError('window_order')

    @property
    def water_loss_estimate_fit_end(self):
        return self.acoustic_recheck_holdout_start - timedelta(hours=self.embargo_hours)


@dataclass(frozen=True, slots=True)
class DistrictWatchEvidence:
    district_watch: DistrictWatch
    night_flow_receipt: NightFlowReceipt

    @property
    def target(self):
        return self.night_flow_receipt.value


@dataclass(frozen=True, slots=True)
class DistrictWatchWindowedPopulation:
    water_loss_estimate_training: tuple[DistrictWatchEvidence, ...]
    acoustic_recheck_holdout: tuple[DistrictWatchEvidence, ...]
    active_district_watchs: tuple[DistrictWatch, ...]
    excluded: dict[str, int]
    gauge_edition_window: GaugeEditionWindow

    def counts(self):
        return {
            'training': len(self.water_loss_estimate_training), 'holdout': len(self.acoustic_recheck_holdout),
            'current': len(self.active_district_watchs), 'excluded': dict(sorted(self.excluded.items())),
        }
