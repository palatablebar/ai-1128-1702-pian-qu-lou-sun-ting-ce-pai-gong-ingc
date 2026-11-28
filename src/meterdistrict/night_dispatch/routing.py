"""去向路由：把冻结时刻的派工台账映射为四类正式去向。

去向与底层计划状态严格对应，并叠加两条业务不变量：
1. 学校水区的正式查漏必须带备用听音班组（报价含备用位且显式标记）。
2. 证据不足单改走补证，补证不消耗资源、永远不记作正式查漏。

resource_units 是实际消耗（仅正式查漏非零）；quoted_resource_units 保留候选
渠道报价，供系统裁决判断争班，但不计入容量账。
"""

from statistics import median

from ..settings import COHORTS, TARGET_MAX
from .contracts import (
    RoutingDisposition,
    PLAN_STATUS_TO_DISPOSITION,
    EVIDENCE_HOLD_REASONS,
    DISPOSITION_FORMAL_LEAK,
    DISPOSITION_EVIDENCE_TOPUP,
    DISPOSITION_BACKUP_QUEUE,
    DISPOSITION_HELD,
)

SCHOOL_COHORT = COHORTS[2]
# 行带宽超过当前群体典型（中位数）带宽的该倍数，即判为过宽回验区间。
OVERWIDE_RELATIVE_FACTOR = 1.1
# 绝对兜底：群体不足时，超过目标量程该比例也算过宽。
OVERWIDE_ABSOLUTE_RATIO = 0.35
# 预测夜间超额流量达到该阈值视为高风险漏点。
HIGH_RISK_FORECAST = 40.0


def is_school(row) -> bool:
    return row['cohort'] == SCHOOL_COHORT


def band_width(row) -> float:
    return max(0.0, float(row['upper']) - float(row['lower']))


def typical_row_band(plan_rows):
    """当前群体实际回验带宽的中位数，作为过宽判定的数据驱动基准。"""
    widths = [band_width(row) for row in plan_rows]
    return median(widths) if widths else None


def overwide_threshold(typical_band=None):
    if typical_band and typical_band > 0:
        return typical_band * OVERWIDE_RELATIVE_FACTOR
    return TARGET_MAX * OVERWIDE_ABSOLUTE_RATIO


def is_band_overwide(row, typical_band=None) -> bool:
    return band_width(row) > overwide_threshold(typical_band)


def is_high_risk(row) -> bool:
    return float(row['forecast']) >= HIGH_RISK_FORECAST


def _base_disposition(row) -> str:
    status, reason = row['status'], row['reason']
    if status == 'held' and reason in EVIDENCE_HOLD_REASONS:
        return DISPOSITION_EVIDENCE_TOPUP
    return PLAN_STATUS_TO_DISPOSITION[status]


def route_row(row, typical_band=None) -> RoutingDisposition:
    disposition = _base_disposition(row)
    school = is_school(row)
    quoted_units = tuple(row['costs'])
    # 只有正式查漏真正占用三路资源；补证/候补/留置均不消耗，资源位清零。
    resource_units = quoted_units if disposition == DISPOSITION_FORMAL_LEAK else (0, 0, 0)
    # 学校正式查漏必须带备用听音班组：主听班组之外还要有备用位。
    backup_attached = school and disposition == DISPOSITION_FORMAL_LEAK and quoted_units[0] >= 2
    return RoutingDisposition(
        key=row['key'], pressure_sector=row['area'], customer_class=row['cohort'],
        logger_revision=row['revision'], disposition=disposition, plan_status=row['status'],
        reason=row['reason'], rule=row['rule'], required_teams=row['demand'],
        resource_units=resource_units, quoted_resource_units=quoted_units,
        remaining_hours=row['remaining_hours'],
        forecast=float(row['forecast']), review_band=(float(row['lower']), float(row['upper'])),
        fallback=row.get('fallback'), is_school=school, backup_team_attached=backup_attached,
        high_risk=is_high_risk(row), band_overwide=is_band_overwide(row, typical_band),
        evidence_topup=disposition == DISPOSITION_EVIDENCE_TOPUP,
        deadline=row.get('deadline') or '',
    )


def route_plan(plan_rows, deadlines=None, typical_band=None):
    deadlines = deadlines or {}
    if typical_band is None:
        typical_band = typical_row_band(plan_rows)
    routed = []
    for row in plan_rows:
        if row['key'] in deadlines:
            row = {**row, 'deadline': deadlines[row['key']]}
        routed.append(route_row(row, typical_band))
    _assert_invariants(tuple(routed))
    return tuple(routed)


def _assert_invariants(dispositions):
    for item in dispositions:
        if item.disposition == DISPOSITION_FORMAL_LEAK:
            # 不变量一：学校正式查漏必带备用班组。
            if item.is_school and not item.backup_team_attached:
                raise ValueError(f'school_formal_leak_without_backup:{item.key}')
        if item.evidence_topup:
            # 不变量二：补证不得记作正式查漏，且不消耗任何资源。
            if item.disposition == DISPOSITION_FORMAL_LEAK or any(item.resource_units):
                raise ValueError(f'evidence_topup_misrouted:{item.key}')
        if item.disposition not in {
            DISPOSITION_FORMAL_LEAK, DISPOSITION_EVIDENCE_TOPUP,
            DISPOSITION_BACKUP_QUEUE, DISPOSITION_HELD,
        }:
            raise ValueError(f'unknown_disposition:{item.key}')


def disposition_counts(dispositions):
    counts = {DISPOSITION_FORMAL_LEAK: 0, DISPOSITION_EVIDENCE_TOPUP: 0,
              DISPOSITION_BACKUP_QUEUE: 0, DISPOSITION_HELD: 0}
    for item in dispositions:
        counts[item.disposition] += 1
    return counts
