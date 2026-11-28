from dataclasses import dataclass, field

# 四种正式去向。补证与正式查漏严格分离，补证绝不记作正式查漏。
DISPOSITION_FORMAL_LEAK = 'formal_leak_survey'      # 正式查漏（消耗三路资源）
DISPOSITION_EVIDENCE_TOPUP = 'evidence_topup'       # 补证（不消耗资源，不计正式查漏）
DISPOSITION_BACKUP_QUEUE = 'backup_queue'           # 候补（零额度演练或容量不足时排队）
DISPOSITION_HELD = 'held'                           # 留置（不消耗资源，保留单号与版本）

DISPOSITIONS = (
    DISPOSITION_FORMAL_LEAK,
    DISPOSITION_EVIDENCE_TOPUP,
    DISPOSITION_BACKUP_QUEUE,
    DISPOSITION_HELD,
)

# 与既有派工状态的映射，保证复核清单和底层台账去向一致。
PLAN_STATUS_TO_DISPOSITION = {
    'scheduled': DISPOSITION_FORMAL_LEAK,
    'queued': DISPOSITION_BACKUP_QUEUE,
    'held': DISPOSITION_HELD,
}

# 哪些留置原因属于证据不足，应改走补证而不是长期留置。
EVIDENCE_HOLD_REASONS = frozenset({'requires_evidence'})
# 其余留置原因是现场/门禁/时窗类硬约束，保持留置。
HARD_HOLD_REASONS = frozenset({
    'custody_locked',       # 带水作业锁定
    'missing_clearance',    # 闭窗未取得
    'missed_window',        # 已过停水截止
    'school_access_closed', # 学校双班组预约窗不足
})


@dataclass(frozen=True, slots=True)
class RoutingDisposition:
    """单张单据在夜间复核清单上的最终去向。"""
    key: str
    pressure_sector: str
    customer_class: str
    logger_revision: int
    disposition: str
    plan_status: str
    reason: str
    rule: str
    required_teams: int
    resource_units: tuple[int, ...]
    quoted_resource_units: tuple[int, ...]
    remaining_hours: float
    forecast: float
    review_band: tuple[float, float]
    fallback: str | None
    is_school: bool
    backup_team_attached: bool
    high_risk: bool
    band_overwide: bool
    evidence_topup: bool
    deadline: str

    def serialize(self):
        return {
            'key': self.key, 'area': self.pressure_sector, 'cohort': self.customer_class,
            'revision': self.logger_revision, 'disposition': self.disposition,
            'plan_status': self.plan_status, 'reason': self.reason, 'rule': self.rule,
            'required_teams': self.required_teams, 'resource_units': list(self.resource_units),
            'quoted_resource_units': list(self.quoted_resource_units),
            'remaining_hours': self.remaining_hours, 'forecast': round(self.forecast, 4),
            'review_band': [round(self.review_band[0], 4), round(self.review_band[1], 4)],
            'fallback': self.fallback, 'is_school': self.is_school,
            'backup_team_attached': self.backup_team_attached, 'high_risk': self.high_risk,
            'band_overwide': self.band_overwide, 'evidence_topup': self.evidence_topup,
            'deadline': self.deadline,
        }


@dataclass(frozen=True, slots=True)
class LateRevisionEntry:
    """冻结之后才到达、被冻结时刻排除的修订或回执，仅登记不进计划。"""
    key: str
    kind: str                 # revision | receipt
    logger_revision: int
    observed_at: str
    received_at: str
    frozen_at: str
    note: str

    def serialize(self):
        return {
            'key': self.key, 'kind': self.kind, 'revision': self.logger_revision,
            'observed_at': self.observed_at, 'received_at': self.received_at,
            'frozen_at': self.frozen_at, 'note': self.note,
        }


@dataclass(frozen=True, slots=True)
class CapacityGuard:
    """三路资源、片区限额与全局额度的守恒校验结果。"""
    ok: bool
    budget: int
    spent: int
    remaining: int
    channel_opening: tuple[int, ...]
    channel_used: tuple[int, ...]
    channel_remaining: tuple[int, ...]
    channel_reserved: tuple[int, ...]
    area_limit: int
    area_usage: dict[str, int]
    violations: tuple[str, ...] = field(default=())

    def serialize(self):
        return {
            'ok': self.ok, 'budget': self.budget, 'spent': self.spent, 'remaining': self.remaining,
            'channel_opening': list(self.channel_opening), 'channel_used': list(self.channel_used),
            'channel_remaining': list(self.channel_remaining),
            'channel_reserved': list(self.channel_reserved), 'area_limit': self.area_limit,
            'area_usage': dict(sorted(self.area_usage.items())), 'violations': list(self.violations),
        }


@dataclass(frozen=True, slots=True)
class ArbitrationVerdict:
    """高风险漏点与过宽回验区间争班时的系统裁决。"""
    policy: str               # risk_first | evidence_first
    winner_key: str
    loser_key: str
    contested_channel: int
    winner_priority: float
    loser_priority: float
    rationale: str
    consequences: dict

    def serialize(self):
        return {
            'policy': self.policy, 'winner_key': self.winner_key, 'loser_key': self.loser_key,
            'contested_channel': self.contested_channel,
            'winner_priority': round(self.winner_priority, 4),
            'loser_priority': round(self.loser_priority, 4),
            'rationale': self.rationale, 'consequences': self.consequences,
        }


@dataclass(frozen=True, slots=True)
class DriftRerun:
    """样本分布偏移后的一致性重跑结果。"""
    drift_detected: bool
    drift_signals: tuple[str, ...]
    same_dispositions: bool
    same_version: bool
    document_digest: str
    disposition_signature: str
    changed_keys: tuple[str, ...]

    def serialize(self):
        return {
            'drift_detected': self.drift_detected, 'drift_signals': list(self.drift_signals),
            'same_dispositions': self.same_dispositions, 'same_version': self.same_version,
            'document_digest': self.document_digest,
            'disposition_signature': self.disposition_signature,
            'changed_keys': list(self.changed_keys),
        }


@dataclass(frozen=True, slots=True)
class NightDispatchChecklist:
    frozen_at: str
    budget: int
    document_digest: str
    dispositions: tuple[RoutingDisposition, ...]
    capacity_guard: CapacityGuard
    late_registry: tuple[LateRevisionEntry, ...]
    arbitration: ArbitrationVerdict | None
    drift: DriftRerun | None
    counts: dict[str, int]

    def serialize(self):
        return {
            'frozen_at': self.frozen_at, 'budget': self.budget,
            'document_digest': self.document_digest,
            'counts': dict(sorted(self.counts.items())),
            'dispositions': [item.serialize() for item in self.dispositions],
            'capacity_guard': self.capacity_guard.serialize(),
            'late_registry': [item.serialize() for item in self.late_registry],
            'arbitration': self.arbitration.serialize() if self.arbitration else None,
            'drift': self.drift.serialize() if self.drift else None,
        }
