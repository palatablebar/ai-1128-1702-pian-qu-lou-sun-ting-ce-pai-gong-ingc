# 片区漏损听测派工

供水查漏班组用这套服务处理待决单据。优先验证持续漏损，控制夜间停水影响。模型采用弹性网回归，预估「夜间超额流量」，派工阶段执行「学校水区必须安排备用听音班组」。通水试运行片区留置复核，原单号与版本保留在台账中。

## 从样例单据走一遍

```sh
docker compose up -d --build --wait
docker compose exec -T app python -m meterdistrict.cli plan --summary
docker compose exec -T app pytest -q
```

运行 `docker compose exec -T app python -m meterdistrict.cli --help` 查看业务命令。按下方接口回读待办、预览和签发。

## 接口

| 路径 | 结果 |
| --- | --- |
| `GET /healthz` | 进程状态、可见单据和登记版本 |
| `GET /api/inbox` | 来源摘要、冲突隔离行和迟到排除统计 |
| `POST /api/inbox/check` | 校验外部 CSV 文本，返回可接受和隔离数量 |
| `GET /api/plan?budget=0` | 零额度演练，留置保留，合规单转候补 |
| `GET /api/tickets/{key}` | 业务读数、点时版本、模型估值和退回原因 |
| `GET /api/model/backcheck` | 留出窗与历史中位数或正例率基线对照 |
| `GET /api/plan.csv` | 导出全量去向 |
| `GET /api/night-dispatch` | 夜间派工及复核清单：正式查漏/补证/候补/留置四路去向、容量守卫、迟到留痕、系统裁决、漂移重跑 |
| `GET /api/night-dispatch.csv` | 导出夜间复核清单 |
| `POST /api/releases` | 提交 `budget`、`document`、`expected_version`、`operator` 签发 |
| `GET /api/releases/{version}` | 固定版本的完整计划 |

[数据与模型约定](docs/SPEC.md) · [模块与边界](docs/DEPTH.md) · [运行和签发](docs/OPERATIONS.md) · [夜间派工复核](docs/NIGHT_DISPATCH.md) · [样例数据](sample_data/README.md)。
