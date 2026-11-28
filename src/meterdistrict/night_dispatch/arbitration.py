"""系统裁决：高风险漏点与过宽回验区间争班。

夜间三路资源有限，当一个已确认的高风险漏点和一个回验区间过宽、需要先补
证据的单据竞争同一条渠道时，系统按显式策略裁决，并把两种选择的后果都计
算出来，使「选错后果可见」。

- risk_first（默认）：先保确认风险。高风险是已被模型和读数支持的确认风险，
  过宽区间只代表证据不充分，先补证据会让确认漏点错过夜间停水窗。
- evidence_first：先补证据。让证据不足单先取得可靠回验，再决定是否派正式查漏。

争用基于候选渠道报价（quoted_resource_units）判断，与实际容量账分离。
"""

from .contracts import (
    ArbitrationVerdict,
    DISPOSITION_FORMAL_LEAK,
    DISPOSITION_BACKUP_QUEUE,
    DISPOSITION_EVIDENCE_TOPUP,
)
from .routing import HIGH_RISK_FORECAST

POLICY_RISK_FIRST = 'risk_first'
POLICY_EVIDENCE_FIRST = 'evidence_first'
POLICIES = (POLICY_RISK_FIRST, POLICY_EVIDENCE_FIRST)


def _contention(risk_item, evidence_item):
    """返回两者报价中共同需要的第一条渠道下标，无争用返回 None。"""
    for index, (risk_cost, evidence_cost) in enumerate(
        zip(risk_item.quoted_resource_units, evidence_item.quoted_resource_units, strict=True)
    ):
        if risk_cost > 0 and evidence_cost > 0:
            return index
    return None


def _band(item):
    lower, upper = item.review_band
    return upper - lower


def find_contention(dispositions):
    """找出最突出的一对争班单据：确认高风险 vs 过宽回验区间。

    确认风险方取本夜未获派而进入候补的高风险单（已派正式查漏的不存在争用，
    硬留置单受现场/门禁约束而非渠道争用，均排除）；过宽方取需要补证或候补、
    回验区间过宽的单据。两者报价中共同需要的渠道即争班渠道。
    """
    high_risk = sorted(
        (d for d in dispositions if d.high_risk and d.disposition == DISPOSITION_BACKUP_QUEUE),
        key=lambda d: (-d.forecast, d.key),
    )
    overwide = sorted(
        (d for d in dispositions if d.band_overwide
         and d.disposition in (DISPOSITION_EVIDENCE_TOPUP, DISPOSITION_BACKUP_QUEUE)),
        key=lambda d: (-_band(d), d.key),
    )
    candidates = []
    for risk_item in high_risk:
        for evidence_item in overwide:
            if evidence_item.key == risk_item.key:
                continue
            channel = _contention(risk_item, evidence_item)
            if channel is None:
                continue
            candidates.append((risk_item.forecast, _band(evidence_item),
                               channel, risk_item, evidence_item))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], -item[1], item[3].key, item[4].key))
    _, _, channel, risk_item, evidence_item = candidates[0]
    return risk_item, evidence_item, channel


def arbitrate(dispositions, policy=POLICY_RISK_FIRST):
    if policy not in POLICIES:
        raise ValueError('unknown_arbitration_policy')
    contention = find_contention(dispositions)
    if contention is None:
        return None
    risk_item, evidence_item, channel = contention

    risk_priority = round(risk_item.forecast, 4)
    evidence_priority = round(_band(evidence_item), 4)

    if policy == POLICY_RISK_FIRST:
        winner, loser = risk_item, evidence_item
        rationale = '确认高风险漏点优先占用渠道，过宽回验单转补证/候补，避免漏点错过夜间停水窗'
    else:
        winner, loser = evidence_item, risk_item
        rationale = '先补证据取得可靠回验，确认风险单让渡本次渠道并改候补，存在漏点失控风险'

    consequences = {
        'selected_policy': policy,
        'high_risk_threshold': HIGH_RISK_FORECAST,
        'risk_first': {
            'winner': risk_item.key,
            'confirmed_risk_covered': True,
            'evidence_delay_keys': [evidence_item.key],
            'foregone_forecast_if_evidence_first': risk_priority,
            'note': '若改先补证据，确认漏点本夜无人核验，超额流量风险持续',
        },
        'evidence_first': {
            'winner': evidence_item.key,
            'confirmed_risk_covered': False,
            'deferred_risk_keys': [risk_item.key],
            'deferred_forecast': risk_priority,
            'note': '确认漏点被推迟，夜间停水窗内未核验，风险敞口外显',
        },
    }

    return ArbitrationVerdict(
        policy=policy, winner_key=winner.key, loser_key=loser.key,
        contested_channel=channel, winner_priority=risk_priority,
        loser_priority=evidence_priority, rationale=rationale, consequences=consequences,
    )
