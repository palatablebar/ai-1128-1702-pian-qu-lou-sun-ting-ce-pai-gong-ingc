"""容量与截止守卫：三路资源、片区限额、全局额度和停水截止时间。

复用底层台账的对账数字，额外在复核清单层做独立守恒校验，并核对每张
正式查漏单仍在停水截止时间之内。
"""

from collections import Counter

from .contracts import CapacityGuard, DISPOSITION_FORMAL_LEAK


def guard_capacity(plan_audit, dispositions, area_limit, channel_opening):
    violations = []
    formal = tuple(item for item in dispositions if item.disposition == DISPOSITION_FORMAL_LEAK)

    spent = sum(item.required_teams for item in formal)
    channel_used = [0, 0, 0]
    for item in formal:
        for index, cost in enumerate(item.resource_units):
            channel_used[index] += cost
    channel_remaining = [opening - used for opening, used in zip(channel_opening, channel_used, strict=True)]

    # 全局额度守恒。
    if spent != plan_audit['spent']:
        violations.append(f"budget_spend_mismatch:{spent}!={plan_audit['spent']}")
    if spent + plan_audit['unused'] != plan_audit['capacity']:
        violations.append('budget_not_conserved')
    if plan_audit['unused'] < 0:
        violations.append('negative_remaining_budget')

    # 三路资源逐路守恒：opening = used + remaining + reserved。
    reserved = tuple(plan_audit['reserved'])
    for index, opening in enumerate(channel_opening):
        if channel_used[index] != plan_audit['channels_used'][index]:
            violations.append(f'channel_used_mismatch:{index}')
        if channel_remaining[index] < 0:
            violations.append(f'channel_overdrawn:{index}')
        if channel_used[index] + channel_remaining[index] + reserved[index] != opening:
            violations.append(f'channel_not_conserved:{index}')

    # 片区限额。
    area_usage = Counter(item.pressure_sector for item in formal)
    for area, used in area_usage.items():
        if used > area_limit:
            violations.append(f'area_limit_exceeded:{area}')

    # 截止时间：正式查漏单不得越过停水截止。
    for item in formal:
        if item.remaining_hours is not None and item.remaining_hours < 0:
            violations.append(f'past_deadline:{item.key}')

    return CapacityGuard(
        ok=not violations, budget=plan_audit['capacity'], spent=spent,
        remaining=plan_audit['unused'], channel_opening=tuple(channel_opening),
        channel_used=tuple(channel_used), channel_remaining=tuple(channel_remaining),
        channel_reserved=reserved, area_limit=area_limit,
        area_usage=dict(area_usage), violations=tuple(violations),
    )
