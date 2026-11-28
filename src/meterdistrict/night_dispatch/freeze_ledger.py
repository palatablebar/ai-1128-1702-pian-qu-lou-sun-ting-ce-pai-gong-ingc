"""冻结前修订与迟到修订/回执登记。

冻结时刻只选择可见修订；冻结之后到达的修订和回执不进计划，只在清单上
留痕，保证「采用冻结前修订、迟到修订记录和回执留清单」可追溯。
"""

from ..zone_logs.contracts import DistrictWatch
from .contracts import LateRevisionEntry


def _iso(value):
    return value.isoformat() if value is not None else None


def register_late_events(records, receipts, active_keys, frozen_at):
    """返回冻结时刻之后才可见、因而被排除的修订与回执。

    records: 全部原始单据（含重复/修订）。
    receipts: 全部历史回执。
    active_keys: 冻结时刻仍在当前窗口的业务单号集合（含因迟到而不可见的单）。

    凡是当前窗口业务单号在冻结之后才被系统接收的修订或回执，都登记留痕；
    这些事件本版计划不可见，只用于追溯，不参与派工。
    """
    entries = []
    frozen = frozen_at
    current_keys = {r.key for r in records if r.night_stage == 'current'} | set(active_keys)

    for record in records:
        if record.key not in current_keys:
            continue
        # 冻结之后才被系统接收的修订：迟到修订。
        if record.dispatch_received > frozen:
            entries.append(LateRevisionEntry(
                key=record.key, kind='revision', logger_revision=record.logger_revision,
                observed_at=_iso(record.sample_clock), received_at=_iso(record.dispatch_received),
                frozen_at=_iso(frozen),
                note='冻结后到达的修订，本版计划不可见，仅登记留痕',
            ))

    for receipt in receipts:
        if receipt.key not in current_keys:
            continue
        if receipt.dispatch_received > frozen:
            entries.append(LateRevisionEntry(
                key=receipt.key, kind='receipt', logger_revision=receipt.logger_revision,
                observed_at=_iso(receipt.night_flow_receipt_confirmed_at),
                received_at=_iso(receipt.dispatch_received), frozen_at=_iso(frozen),
                note='冻结后到达的回执，本版计划不可见，仅登记留痕',
            ))

    return tuple(sorted(entries, key=lambda item: (item.received_at or '', item.key, item.kind)))


def visible_revisions_before_freeze(records, key, frozen_at):
    """某单号在冻结时刻可见的全部修订（用于复核冻结前修订选择）。"""
    return tuple(sorted(
        (r for r in records if r.key == key and r.dispatch_received <= frozen_at
         and r.sample_clock <= frozen_at),
        key=lambda r: (r.dispatch_received, r.logger_revision),
    ))


def chosen_revision(records, key, frozen_at) -> DistrictWatch | None:
    visible = visible_revisions_before_freeze(records, key, frozen_at)
    return visible[-1] if visible else None
