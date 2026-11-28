# 夜间派工及复核清单

`night_dispatch` 子包在既有派工台账（`leak_workorders`、`listening_register`）之上，
把冻结时刻的每张当前单据落到四类**正式去向**，并登记修订、回执与系统裁决。
本包只读冻结时刻可见的数据，不改动底层模型与签发台账。

## 四类去向

| 去向 | 标识 | 含义 | 是否消耗三路资源 |
| --- | --- | --- | --- |
| 正式查漏 | `formal_leak_survey` | 夜间正式听测派工，对应台账 `scheduled` | 是 |
| 补证 | `evidence_topup` | 证据不足单（`requires_evidence`）先补齐读数/回验 | 否，永不记作正式查漏 |
| 候补 | `backup_queue` | 零额度演练或容量不足时排队，对应台账 `queued` | 否 |
| 留置 | `held` | 带水锁定、闭窗、过期、学校预约窗不足等硬约束 | 否 |

两条硬不变量在 `routing._assert_invariants` 强制：

1. **学校水区的正式查漏必须带备用听音班组**：报价首路（听音班组）≥2 且
   `backup_team_attached=true`，否则路由直接报错，不会静默派单。
2. **补证不得记作正式查漏**：补证单 `disposition=evidence_topup`、三路用量清零，
   与正式查漏互斥。

实际消耗记在 `resource_units`（仅正式查漏非零）；候选渠道报价保留在
`quoted_resource_units`，供裁决判断争班，但不计入容量账。

## 容量与截止守卫

`guards.guard_capacity` 独立复核：

- 全局额度：`spent + remaining = budget`；
- 三路资源逐路守恒：`opening = used + remaining + reserved`；
- 片区限额：每个 `pressure_sector` 的正式查漏数不超过 `AREA_LIMIT`；
- 截止时间：正式查漏单 `remaining_hours >= 0`，越过停水截止的单只能留置。

## 冻结前修订与迟到留痕

- 冻结时刻只选择可见修订（沿用 `meter_cutoffs` 的点时切片），例如 1702-0625
  取冻结前最新的 rev2。
- 冻结之后才到达的修订（如 1702-0620 在 12:04 到达，冻结于 12:00）和回执不进
  计划，由 `freeze_ledger.register_late_events` 登记在 `late_registry`，标明
  `kind=revision|receipt`、观测时刻、接收时刻与冻结时刻。

## 系统裁决：高风险漏点 vs 过宽回验区间

`arbitration` 在确认高风险漏点（预测夜间超额流量 ≥40）与回验区间过宽
（带宽 > 当前群体中位带宽 ×1.1）争同一条渠道时裁决：

- `risk_first`（默认）：先保确认风险，过宽单转补证/候补；
- `evidence_first`：先补证据，确认风险单让渡渠道并候补。

两种选择的后果都在 `consequences` 外显（确认风险是否被覆盖、被推迟的单号与
预测超额流量），选错后果可见，而不是只给一个布尔结论。

## 样本分布偏移重跑

漂移报告（PSI，`pipe_signals.drift`）任一信号进入 `review` 即触发重跑。
`drift.rerun_consistency` 比较两次同冻结窗结果的 document 摘要与去向签名：
确定性重跑必须 `same_dispositions=true`、`same_version=true`；若有去向漂移，
`changed_keys` 显式列出。

## 接口与命令

- `GET /api/night-dispatch?budget=&policy=risk_first|evidence_first&drift=true`
- `GET /api/night-dispatch.csv`
- `python -m meterdistrict.cli night-dispatch [--budget N] [--policy ...] [--no-drift] [--export f.csv]`
