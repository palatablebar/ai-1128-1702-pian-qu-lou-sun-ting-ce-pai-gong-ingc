from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from .zone_logs.service import load_district_watch_packet
from .meter_cutoffs.contracts import GaugeEditionWindow
from .meter_cutoffs.service import trace_gauge_edition, reconstruct_district_watch_history
from .pipe_signals.service import describe_water_loss_estimate_inputs, explain_indicators
from .leak_elastic.service import fit, estimate_district_watch
from .acoustic_holdout.service import replay_listening_route, review_water_loss_estimate
from .leak_workorders.contracts import ListeningRouteCapacity
from .leak_workorders.service import prepare_listening_route, propose_listening_route_line
from .zone_impact.service import compare, districts, listening_route_physical_readout, balance_listening_route
from .listening_register.export import digest
from .settings import AREA_LIMIT, CHANNELS, CHANNEL_LIMITS, DEFAULT_BUDGET, SIGNALS, TARGET_NAME
from .settings import EVALUATION_END, FREEZE, VALIDATION_START, EMBARGO_HOURS, MODEL_LABEL, CAPACITY_LABEL

ROOT = Path(__file__).resolve().parents[2]


class ListeningRouteDesk:
    def __init__(self, records=ROOT / 'sample_data', gauge_edition_window=None):
        self.gauge_edition_window = gauge_edition_window or GaugeEditionWindow(VALIDATION_START, EVALUATION_END, FREEZE, EMBARGO_HOURS)
        self.district_watch_intake, night_flow_receipts, self.night_flow_receipt_rejections = load_district_watch_packet(records)
        # 保留全量回执（含冻结后到达项），供夜间复核清单登记迟到回执。
        self.night_flow_receipts = night_flow_receipts
        self.district_watch_population = reconstruct_district_watch_history(self.district_watch_intake.records, night_flow_receipts, self.gauge_edition_window)
        self.water_loss_estimate_model = fit(self.district_watch_population.water_loss_estimate_training)
        self.acoustic_recheck_report = replay_listening_route(self.water_loss_estimate_model, self.district_watch_population.acoustic_recheck_holdout)
        self.active_district_watchs = {row.key: row for row in self.district_watch_population.active_district_watchs}
        self.water_loss_estimates = {key: estimate_district_watch(self.water_loss_estimate_model, district_watch, attribution=True) for key, district_watch in self.active_district_watchs.items()}
        self.forecasts = {key: review_water_loss_estimate(self.active_district_watchs[key], water_loss_estimate, self.acoustic_recheck_report)
                          for key, water_loss_estimate in self.water_loss_estimates.items()}
        self.replay = lru_cache(maxsize=16)(self._replay)

    def _replay(self, budget):
        return compare(self.water_loss_estimate_model, self.acoustic_recheck_report, self.district_watch_population.acoustic_recheck_holdout, self.listening_route_capacity(budget)).json()

    def listening_route_capacity(self, budget):
        if not isinstance(budget, int) or not 0 <= budget <= 150:
            raise ValueError('budget_out_of_range')
        return ListeningRouteCapacity(budget, CHANNEL_LIMITS, AREA_LIMIT)

    def listening_route(self, budget=DEFAULT_BUDGET):
        listening_route_capacity = self.listening_route_capacity(budget)
        choices = [propose_listening_route_line(row, self.forecasts[key], self.gauge_edition_window.gauge_edition_frozen_at) for key, row in self.active_district_watchs.items()]
        listening_route = prepare_listening_route(choices, listening_route_capacity)
        audit = balance_listening_route(listening_route, listening_route_capacity)
        rows = []
        for item in listening_route.rows:
            key = item.propose_listening_route_line.key
            rows.append({**item.district_watch_reference(), **self.forecasts[key].serialize(),
                         'revision': self.active_district_watchs[key].logger_revision, 'impact': self.active_district_watchs[key].water_loss_rank,
                         'operational_evidence': listening_route_physical_readout(self.active_district_watchs[key], self.forecasts[key].chosen, item, self.water_loss_estimate_model.district_watch_reference)})
        return {'budget': budget, 'freeze': self.gauge_edition_window.gauge_edition_frozen_at.isoformat(), 'audit': audit,
                'model_validated': self.acoustic_recheck_report.usable, 'rows': rows, 'districts': districts(listening_route)}

    def preview_listening_route(self, budget=DEFAULT_BUDGET):
        listening_route = self.listening_route(budget)
        return {'plan': listening_route, 'document': digest(listening_route), 'backcheck': self.acoustic_recheck_report.serialize(),
                'replay': self.replay(budget), 'dataset': self.district_watch_population.counts(),
                'model': MODEL_LABEL, 'capacity_label': CAPACITY_LABEL, 'target': TARGET_NAME, 'channels': CHANNELS}

    def survey(self):
        return {'counts': self.district_watch_population.counts(), 'retries': self.district_watch_intake.district_watch_retries,
                'rejected': [asdict(entry) for entry in self.district_watch_intake.district_watch_rejections],
                'invalid_receipts': [asdict(entry) for entry in self.night_flow_receipt_rejections]}

    def detail(self, key):
        if key not in self.active_district_watchs:
            evidence = trace_gauge_edition(self.district_watch_population, key)
            return {'key': key, 'evidence': evidence} if evidence else None
        row = self.active_district_watchs[key]
        measurements = {label: value for (_, label, *_), value in zip(SIGNALS, row.values, strict=True)}
        return {'key': key, 'area': row.pressure_sector, 'cohort': row.customer_class, 'due_at': row.stop_service_limit.isoformat(),
                'evidence': trace_gauge_edition(self.district_watch_population, key), 'measurements': measurements,
                'indicators': explain_indicators(self.water_loss_estimate_model.district_watch_reference, row),
                'estimator': self.water_loss_estimates[key].display(), 'review': self.forecasts[key].serialize()}

    def listening_route_channel_audit(self):
        from .zone_impact.service import operations_readout
        from .leak_workorders.service import prepare_listening_route, propose_listening_route_line
        choices = [propose_listening_route_line(row, self.forecasts[key], self.gauge_edition_window.gauge_edition_frozen_at) for key, row in self.active_district_watchs.items()]
        sheet = prepare_listening_route(choices, self.listening_route_capacity(DEFAULT_BUDGET))
        night_flow_receipt_outcomes = {key: water_loss_estimate.value for key, water_loss_estimate in self.water_loss_estimates.items()}
        return operations_readout(sheet, night_flow_receipt_outcomes)

    def features(self):
        return describe_water_loss_estimate_inputs(self.water_loss_estimate_model.district_watch_reference)

    def water_loss_estimate_stability(self, key):
        from .leak_elastic.service import water_loss_estimate_sensitivity
        district_watch = self.active_district_watchs.get(key)
        return water_loss_estimate_sensitivity(self.water_loss_estimate_model, district_watch) if district_watch else None

    def stamps(self, key):
        from .meter_cutoffs.service import district_watch_offered_versions
        return district_watch_offered_versions(self.district_watch_population, self.district_watch_intake.records, key)

    def acoustic_recheck_signal_summary(self):
        from .pipe_signals.service import drift_report
        from .acoustic_holdout.service import acoustic_recheck_register
        return {'population': drift_report(self.district_watch_population.water_loss_estimate_training, self.active_district_watchs.values()),
                'cohorts': acoustic_recheck_register(self.active_district_watchs.values(), self.water_loss_estimates, self.acoustic_recheck_report)}

    def alternatives(self, before, after):
        from .leak_workorders.service import scenario
        listening_route_candidates = [propose_listening_route_line(row, self.forecasts[key], self.gauge_edition_window.gauge_edition_frozen_at) for key, row in self.active_district_watchs.items()]
        return scenario(listening_route_candidates, self.listening_route_capacity(before), self.listening_route_capacity(after))
