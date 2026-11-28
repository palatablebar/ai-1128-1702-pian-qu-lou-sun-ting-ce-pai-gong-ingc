from dataclasses import dataclass

from ..pipe_signals.contracts import DistrictWatchFeatureVector, DistrictWatchFeatureReference


@dataclass(frozen=True, slots=True)
class WaterLossEstimate:
    key: str
    value: float
    water_loss_estimate_baseline: float
    feature_evidence: DistrictWatchFeatureVector
    effects: tuple[tuple[str, float], ...]

    def display(self):
        return {
            'estimate': round(self.value, 4), 'baseline': round(self.water_loss_estimate_baseline, 4),
            'effects': [{'signal': name, 'delta': round(value, 4)} for name, value in self.effects],
            **self.feature_evidence.evidence(),
        }


@dataclass(frozen=True, slots=True)
class WaterLossEstimateFit:
    water_loss_estimate_estimator: object
    district_watch_reference: DistrictWatchFeatureReference
    pooled: float
    water_loss_estimate_group_reference: dict[str, float]
    water_loss_estimate_training_size: int

    def baseline_for(self, customer_class):
        return self.water_loss_estimate_group_reference.get(customer_class, self.pooled)


def names(district_watchs):
    return tuple(signal[0] for signal in SIGNALS)
