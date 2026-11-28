"""夜间派工及复核清单的业务约束测试。"""

from dataclasses import replace
from datetime import timedelta

import pytest

from meterdistrict.settings import DEFAULT_BUDGET, CHANNEL_LIMITS, AREA_LIMIT, COHORTS
from meterdistrict.workflow import ListeningRouteDesk
from meterdistrict.zone_logs.contracts import NightFlowReceipt
from meterdistrict.night_dispatch.service import build_checklist, export_checklist_csv
from meterdistrict.night_dispatch.routing import (
    route_plan, route_row, typical_row_band, overwide_threshold, disposition_counts,
)
from meterdistrict.night_dispatch.guards import guard_capacity
from meterdistrict.night_dispatch.freeze_ledger import register_late_events, chosen_revision
from meterdistrict.night_dispatch.arbitration import (
    arbitrate, find_contention, POLICY_RISK_FIRST, POLICY_EVIDENCE_FIRST,
)
from meterdistrict.night_dispatch.drift import disposition_signature, rerun_consistency
from meterdistrict.night_dispatch.contracts import (
    DISPOSITION_FORMAL_LEAK, DISPOSITION_EVIDENCE_TOPUP,
    DISPOSITION_BACKUP_QUEUE, DISPOSITION_HELD,
)


@pytest.fixture(scope='module')
def checklist(listening_route_desk):
    return build_checklist(listening_route_desk, DEFAULT_BUDGET)


# ---------- 四路去向：正式查漏 / 补证 / 候补 / 留置 ----------

def test_every_ticket_gets_exactly_one_of_four_dispositions(listening_route_desk, checklist):
    keys = set(listening_route_desk.active_district_watchs)
    assert {d.key for d in checklist.dispositions} == keys
    assert all(d.disposition in {
        DISPOSITION_FORMAL_LEAK, DISPOSITION_EVIDENCE_TOPUP,
        DISPOSITION_BACKUP_QUEUE, DISPOSITION_HELD,
    } for d in checklist.dispositions)
    assert sum(checklist.counts.values()) == len(keys)


def test_disposition_matches_underlying_ledger_status(listening_route_desk, checklist):
    plan = {row['key']: row for row in listening_route_desk.listening_route(DEFAULT_BUDGET)['rows']}
    for item in checklist.dispositions:
        base = plan[item.key]
        if base['status'] == 'held' and base['reason'] == 'requires_evidence':
            assert item.disposition == DISPOSITION_EVIDENCE_TOPUP
        elif base['status'] == 'scheduled':
            assert item.disposition == DISPOSITION_FORMAL_LEAK
        elif base['status'] == 'queued':
            assert item.disposition == DISPOSITION_BACKUP_QUEUE
        else:
            assert item.disposition == DISPOSITION_HELD


# ---------- 学校正式查漏必须带备用班组 ----------

def test_school_formal_leak_always_carries_backup_team(checklist):
    school_formal = [d for d in checklist.dispositions
                     if d.is_school and d.disposition == DISPOSITION_FORMAL_LEAK]
    assert school_formal
    for item in school_formal:
        assert item.backup_team_attached
        # 主听班组之外还有备用位（报价首路为 2）。
        assert item.quoted_resource_units[0] >= 2
        assert item.resource_units[0] >= 2


def test_school_without_backup_cannot_be_routed_formal(listening_route_desk, listening_route_eligible):
    # 构造一个学校单但报价只有单班组，路由必须拒绝而不是静默派正式查漏。
    row = _plan_row(listening_route_desk, listening_route_eligible.key)
    row = {**row, 'cohort': COHORTS[2], 'status': 'scheduled', 'reason': 'assigned', 'costs': (1, 1, 1)}
    with pytest.raises(ValueError, match='school_formal_leak_without_backup'):
        route_plan([row])


# ---------- 补证不得记作正式查漏，且不消耗资源 ----------

def test_evidence_topup_is_never_formal_and_consumes_nothing(checklist):
    topups = [d for d in checklist.dispositions if d.evidence_topup]
    assert topups
    for item in topups:
        assert item.disposition == DISPOSITION_EVIDENCE_TOPUP
        assert item.disposition != DISPOSITION_FORMAL_LEAK
        assert item.resource_units == (0, 0, 0)
        assert item.reason == 'requires_evidence'


def test_hard_holds_remain_held_instead_of_topup(checklist):
    hard = [d for d in checklist.dispositions if d.disposition == DISPOSITION_HELD]
    assert hard
    assert all(d.reason in {'custody_locked', 'missing_clearance', 'missed_window', 'school_access_closed'}
               for d in hard)
    assert all(not d.evidence_topup for d in hard)


# ---------- 三路资源、片区限额、截止时间守恒 ----------

def test_capacity_guard_conserves_three_channels_and_budget(listening_route_desk, checklist):
    guard = checklist.capacity_guard
    assert guard.ok and not guard.violations
    plan_audit = listening_route_desk.listening_route(DEFAULT_BUDGET)['audit']
    assert guard.spent + guard.remaining == guard.budget == plan_audit['capacity']
    for index, opening in enumerate(guard.channel_opening):
        assert guard.channel_used[index] + guard.channel_remaining[index] + guard.channel_reserved[index] == opening
    assert guard.channel_opening == CHANNEL_LIMITS
    assert all(used <= AREA_LIMIT for used in guard.area_usage.values())


def test_guard_detects_overdrawn_channel(listening_route_desk):
    plan = listening_route_desk.listening_route(DEFAULT_BUDGET)
    dispositions = route_plan(plan['rows'])
    bad_audit = {**plan['audit'], 'channels_used': (99, 8, 8), 'unused': 0}
    guard = guard_capacity(bad_audit, dispositions, AREA_LIMIT, CHANNEL_LIMITS)
    assert not guard.ok
    assert any('channel_used_mismatch' in v or 'channel_not_conserved' in v for v in guard.violations)


def test_formal_leaks_never_break_stop_service_deadline(checklist):
    for item in checklist.dispositions:
        if item.disposition == DISPOSITION_FORMAL_LEAK:
            assert item.remaining_hours >= 0


# ---------- 冻结前修订与迟到修订/回执 ----------

def test_freeze_picks_only_pre_freeze_revision(listening_route_desk):
    frozen = listening_route_desk.gauge_edition_window.gauge_edition_frozen_at
    # 1702-0625 有 rev1（08:36）和 rev2（11:30），均在 12:00 冻结前，应取 rev2。
    chosen = chosen_revision(listening_route_desk.district_watch_intake.records, '1702-0625', frozen)
    assert chosen is not None and chosen.logger_revision == 2
    active = listening_route_desk.active_district_watchs['1702-0625']
    assert active.logger_revision == 2


def test_late_revisions_and_receipts_are_registered_not_dispatched(listening_route_desk, checklist):
    frozen = listening_route_desk.gauge_edition_window.gauge_edition_frozen_at
    kinds = {entry.kind for entry in checklist.late_registry}
    # 样本里 1702-0620 在 12:04 到达，晚于 12:00 冻结。
    late_rev = next(e for e in checklist.late_registry if e.kind == 'revision')
    assert late_rev.key == '1702-0620'
    assert late_rev.received_at > frozen.isoformat()
    # 迟到单不进当前派工清单。
    assert '1702-0620' not in {d.key for d in checklist.dispositions}

    # 追加一张冻结后回执，应作为 receipt 留痕但不改变去向。
    key = next(iter(listening_route_desk.active_district_watchs))
    receipt = NightFlowReceipt(
        key=key, logger_revision=1,
        night_flow_receipt_confirmed_at=frozen + timedelta(hours=1),
        dispatch_received=frozen + timedelta(minutes=5), value=42.0,
    )
    registry = register_late_events(
        listening_route_desk.district_watch_intake.records,
        listening_route_desk.night_flow_receipts + (receipt,),
        set(listening_route_desk.active_district_watchs), frozen,
    )
    assert 'receipt' in {e.kind for e in registry}
    assert kinds.issubset({e.kind for e in registry})


# ---------- 系统裁决：高风险 vs 过宽回验争班，选错后果可见 ----------

def test_arbitration_prefers_confirmed_risk_by_default(checklist):
    verdict = checklist.arbitration
    assert verdict is not None and verdict.policy == POLICY_RISK_FIRST
    winner = next(d for d in checklist.dispositions if d.key == verdict.winner_key)
    loser = next(d for d in checklist.dispositions if d.key == verdict.loser_key)
    assert winner.high_risk
    assert loser.band_overwide
    # 两种策略的后果都要外显。
    cons = verdict.consequences
    assert cons['risk_first']['confirmed_risk_covered'] is True
    assert cons['evidence_first']['confirmed_risk_covered'] is False
    assert cons['evidence_first']['deferred_forecast'] == pytest.approx(winner.forecast)


def test_evidence_first_policy_defers_the_confirmed_risk(checklist):
    alt = arbitrate(checklist.dispositions, POLICY_EVIDENCE_FIRST)
    assert alt is not None
    default = checklist.arbitration
    assert alt.winner_key == default.loser_key and alt.loser_key == default.winner_key
    assert alt.consequences['evidence_first']['deferred_risk_keys'] == [default.winner_key]


def test_invalid_arbitration_policy_rejected(checklist):
    with pytest.raises(ValueError, match='unknown_arbitration_policy'):
        arbitrate(checklist.dispositions, 'no_such_policy')


def test_no_contention_returns_none_when_bands_are_tight():
    # 全部带宽都很窄、无过宽单时，不应产生裁决。
    desk = ListeningRouteDesk()
    plan = desk.listening_route(DEFAULT_BUDGET)
    tight = []
    for row in plan['rows']:
        narrow = {**row, 'lower': row['forecast'] - 1, 'upper': row['forecast'] + 1}
        tight.append(narrow)
    dispositions = route_plan(tight)
    assert find_contention(dispositions) is None
    assert arbitrate(dispositions) is None


# ---------- 样本分布偏移重跑：保持一致去向和版本 ----------

def test_drift_rerun_keeps_same_dispositions_and_version(listening_route_desk, checklist):
    drift = checklist.drift
    assert drift is not None and drift.drift_detected  # 样本里 pipe_years 触发 review
    assert drift.same_dispositions and drift.same_version
    assert drift.changed_keys == ()
    # 重跑摘要与同预算计划的 document 摘要一致。
    plan = listening_route_desk.listening_route(DEFAULT_BUDGET)
    from meterdistrict.night_dispatch.drift import document_digest
    assert drift.document_digest == document_digest(plan)


def test_disposition_signature_changes_only_when_routing_changes(checklist):
    base = checklist.dispositions
    sig0 = disposition_signature(base)
    moved = tuple(reversed(base))  # 顺序变化不应改变签名
    assert disposition_signature(moved) == sig0
    target = next(d for d in base if d.disposition == DISPOSITION_FORMAL_LEAK)
    flipped = tuple(replace(d, disposition=DISPOSITION_BACKUP_QUEUE) if d.key == target.key else d
                    for d in base)
    assert disposition_signature(flipped) != sig0


def test_rerun_reports_changed_keys_on_real_disagreement(checklist):
    drift_report = [{'signal': 'pipe_years', 'state': 'review'}]
    base = checklist.dispositions
    target = next(d for d in base if d.disposition == DISPOSITION_FORMAL_LEAK)
    idx = next(i for i, d in enumerate(base) if d.key == target.key)
    changed = base[:idx] + (replace(target, disposition=DISPOSITION_HELD),) + base[idx + 1:]
    result = rerun_consistency(drift_report, base, changed, {'a': 1}, {'a': 2})
    assert result.drift_detected and result.changed_keys == (target.key,)
    assert result.same_dispositions is False and result.same_version is False


# ---------- 过宽回验区间的数据驱动判定 ----------

def test_overwide_threshold_is_relative_to_observed_median(listening_route_desk):
    plan = listening_route_desk.listening_route(DEFAULT_BUDGET)
    median_band = typical_row_band(plan['rows'])
    threshold = overwide_threshold(median_band)
    assert threshold > median_band
    widths = sorted({row['upper'] - row['lower'] for row in plan['rows']})
    # 只有最宽的一档被标记，窄档不被标记。
    widest = max(widths)
    assert widest > threshold and min(widths) <= threshold


# ---------- CSV 导出完整保留四类去向 ----------

def test_csv_export_keeps_all_rows_and_dispositions(checklist):
    import csv
    import io
    body = export_checklist_csv(checklist).lstrip('﻿')
    records = list(csv.DictReader(io.StringIO(body)))
    assert len(records) == len(checklist.dispositions)
    labels = {row['去向'] for row in records}
    assert {'正式查漏', '补证', '候补', '留置'} <= labels
    # 补证行的三路用量必须为 0。
    for row in records:
        if row['去向'] == '补证':
            assert row['三路用量'] == '0/0/0'
    # 学校正式查漏行带备用班组标记。
    for row in records:
        if row['分类'] == COHORTS[2] and row['去向'] == '正式查漏':
            assert row['学校备用班组'] == 'yes'


# ---------- 零额度演练：全部转候补/留置，不消耗资源 ----------

def test_zero_budget_routes_eligible_to_backup_without_spend(listening_route_desk):
    zero = build_checklist(listening_route_desk, 0, detect_drift=False)
    assert zero.capacity_guard.ok
    assert zero.capacity_guard.spent == 0
    assert zero.counts[DISPOSITION_FORMAL_LEAK] == 0
    assert zero.counts[DISPOSITION_BACKUP_QUEUE] > 0


def _plan_row(desk, key):
    """从真实计划里取一行，作为路由单测的可改写模板。"""
    row = next(item for item in desk.listening_route(DEFAULT_BUDGET)['rows'] if item['key'] == key)
    return dict(row)
