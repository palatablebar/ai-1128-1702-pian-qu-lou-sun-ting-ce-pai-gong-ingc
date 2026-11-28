# 模块与边界

领域 AI/ML / 传统ML。学校水区必须安排备用听音班组。模型是弹性网回归。

## 功能模块

| 模块 | 职责 | 子包 | 核心源码 | 独立验证 |
| --- | --- | --- | --- | --- |
| M1 | 单据接收与隔离 | zone_logs | `src/meterdistrict/zone_logs/service.py` `src/meterdistrict/zone_logs/contracts.py` | `tests/test_zone_logs.py` |
| M2 | 时点修订与回执切片 | meter_cutoffs | `src/meterdistrict/meter_cutoffs/service.py` `src/meterdistrict/meter_cutoffs/contracts.py` | `tests/test_meter_cutoffs.py` |
| M3 | 信号编码与样本分布 | pipe_signals | `src/meterdistrict/pipe_signals/service.py` `src/meterdistrict/pipe_signals/contracts.py` | `tests/test_pipe_signals.py` |
| M4 | 模型训练和单据估值 | leak_elastic | `src/meterdistrict/leak_elastic/service.py` `src/meterdistrict/leak_elastic/contracts.py` | `tests/test_leak_elastic.py` |
| M5 | 基线回验与拒识 | acoustic_holdout | `src/meterdistrict/acoustic_holdout/service.py` `src/meterdistrict/acoustic_holdout/contracts.py` | `tests/test_acoustic_holdout.py` |
| M6 | 工位和容量分派 | leak_workorders | `src/meterdistrict/leak_workorders/service.py` `src/meterdistrict/leak_workorders/contracts.py` | `tests/test_leak_workorders.py` |
| M7 | 渠道会计和历史效果回放 | zone_impact | `src/meterdistrict/zone_impact/service.py` `src/meterdistrict/zone_impact/contracts.py` | `tests/test_zone_impact.py` |
| M8 | 签发事务、重试与归档 | listening_register | `src/meterdistrict/listening_register/service.py` `src/meterdistrict/listening_register/contracts.py` | `tests/test_listening_register.py` |

## 边界复核

| 编号 | 业务或模型后果 | 处理位置 | 验证用例 |
| --- | --- | --- | --- |
| TRAP-31 | 非有限标签会污染拟合 | `src/meterdistrict/leak_elastic/service.py` | `tests/test_leak_elastic.py::test_trap_31_nonfinite_training_target_is_rejected` |
| TRAP-32 | 常量读数导致缩放除零 | `src/meterdistrict/pipe_signals/service.py` | `tests/test_pipe_signals.py::test_trap_32_constant_signal_keeps_nonzero_scale` |
| TRAP-37 | 缺失和真实中位数不可混成一类 | `src/meterdistrict/pipe_signals/service.py` | `tests/test_pipe_signals.py::test_trap_37_missing_flag_has_its_own_feature` |
| TRAP-41 | 未来修订污染当时计划 | `src/meterdistrict/meter_cutoffs/service.py` | `tests/test_meter_cutoffs.py::test_trap_41_future_revision_is_not_visible` |
| TRAP-42 | 未成熟标签进训练窗 | `src/meterdistrict/meter_cutoffs/service.py` | `tests/test_meter_cutoffs.py::test_trap_42_training_label_at_cutoff_is_mature` |
| TRAP-43 | 未知类别静默自动派工 | `src/meterdistrict/acoustic_holdout/service.py` | `tests/test_acoustic_holdout.py::test_trap_43_unknown_cohort_cannot_be_automatically_dispatched` |
| TRAP-44 | 空校准桶显示假零 | `src/meterdistrict/acoustic_holdout/service.py` | `tests/test_acoustic_holdout.py::test_trap_44_empty_reliability_bins_have_no_fake_zero` |
| TRAP-51 | 相同冻结窗重复拟合漂移 | `src/meterdistrict/leak_elastic/service.py` | `tests/test_leak_elastic.py::test_trap_51_retraining_same_frozen_window_is_reproducible` |
| TRAP-54 | 批推理顺序影响个单结果 | `src/meterdistrict/leak_elastic/service.py` | `tests/test_leak_elastic.py::test_trap_54_batch_order_does_not_change_a_forecast` |
| TRAP-19 | 裁决顺序随输入排序变化 | `src/meterdistrict/leak_workorders/service.py` | `tests/test_leak_workorders.py::test_trap_19_priority_is_order_independent` |
| TRAP-23 | 隔离窗边界被重复归档 | `src/meterdistrict/meter_cutoffs/service.py` | `tests/test_meter_cutoffs.py::test_trap_23_embargo_membership_is_half_open` |
| TRAP-26 | 旧版本覆盖签发 | `src/meterdistrict/listening_register/service.py` | `tests/test_listening_register.py::test_trap_26_stale_version_preserves_signed_document` |
