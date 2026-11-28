"""夜间派工及复核清单组装服务。"""

import csv
import io

from ..settings import AREA_LIMIT, CHANNEL_LIMITS
from .contracts import NightDispatchChecklist
from .routing import route_plan, disposition_counts
from .guards import guard_capacity
from .freeze_ledger import register_late_events
from .arbitration import arbitrate, POLICY_RISK_FIRST
from .drift import rerun_consistency, document_digest


def _deadlines(desk):
    frozen_at = desk.gauge_edition_window.gauge_edition_frozen_at
    out = {}
    for key, row in desk.active_district_watchs.items():
        out[key] = row.stop_service_limit.isoformat()
    return out, frozen_at


def build_checklist(desk, budget, arbitration_policy=POLICY_RISK_FIRST, detect_drift=True):
    plan = desk.listening_route(budget)
    deadlines, frozen_at = _deadlines(desk)
    dispositions = route_plan(plan['rows'], deadlines)

    guard = guard_capacity(plan['audit'], dispositions, AREA_LIMIT, CHANNEL_LIMITS)

    active_keys = set(desk.active_district_watchs)
    late_registry = register_late_events(
        desk.district_watch_intake.records,
        desk.night_flow_receipts if hasattr(desk, 'night_flow_receipts') else (),
        active_keys, frozen_at,
    )

    verdict = arbitrate(dispositions, arbitration_policy)

    drift_result = None
    if detect_drift:
        drift_report = desk.acoustic_recheck_signal_summary()['population']
        rerun_plan = desk.listening_route(budget)
        rerun_dispositions = route_plan(rerun_plan['rows'], deadlines)
        drift_result = rerun_consistency(
            drift_report, dispositions, rerun_dispositions, plan, rerun_plan,
        )

    digest = document_digest(plan)
    return NightDispatchChecklist(
        frozen_at=frozen_at.isoformat(), budget=budget, document_digest=digest,
        dispositions=dispositions, capacity_guard=guard, late_registry=late_registry,
        arbitration=verdict, drift=drift_result, counts=disposition_counts(dispositions),
    )


CHECKLIST_COLUMNS = (
    '单据', '片区', '分类', '去向', '台账状态', '原因', '规则', '班组需求',
    '三路用量', '渠道报价', '剩余小时', '预测超额流量', '回验区间', '高风险', '回验过宽',
    '学校备用班组', '补证单', '停水截止', '采用修订',
)

DISPOSITION_LABELS = {
    'formal_leak_survey': '正式查漏',
    'evidence_topup': '补证',
    'backup_queue': '候补',
    'held': '留置',
}


def export_checklist_csv(checklist: NightDispatchChecklist):
    sheet = io.StringIO(newline='')
    writer = csv.writer(sheet)
    writer.writerow(CHECKLIST_COLUMNS)
    for item in checklist.dispositions:
        band = f"{item.review_band[0]:g}~{item.review_band[1]:g}"
        writer.writerow([
            item.key, item.pressure_sector, item.customer_class,
            DISPOSITION_LABELS[item.disposition], item.plan_status, item.reason, item.rule,
            item.required_teams, '/'.join(map(str, item.resource_units)),
            '/'.join(map(str, item.quoted_resource_units)),
            f'{item.remaining_hours:g}', f'{item.forecast:g}', band,
            'yes' if item.high_risk else 'no', 'yes' if item.band_overwide else 'no',
            'yes' if item.backup_team_attached else ('n/a' if not item.is_school else 'no'),
            'yes' if item.evidence_topup else 'no', item.deadline, item.logger_revision,
        ])
    return '\ufeff' + sheet.getvalue()