# 架构说明

## 数据流（回测与模拟盘同链）

```
provider.get_bars(code) → [Bar...]（升序）
  → 逐日截断 bars[:T]
  → strategy.generate(bars_by_code, {"date": T, "universe": [...]}) → [Signal]
  → 次日开盘价执行（T+1；标的无下一根 K 则信号作废）
  → RiskManager.check_buy/check_sell → RiskDecision
  → PaperExecutor（费用）→ PaperAccount（批次 FIFO，T+1 解锁）→ Trade
  → 收盘标记估值 → equity_curve → metrics
```

## 关键不变量

1. **因果性**：`generate` 永远只收到日期 ≤ T 的 K 线。策略代码即便想偷看
   未来也拿不到数据（见 `tests/test_framework.py::test_strategy_receives_only_past_bars`）。
2. **T+1 执行**：T 日收盘信号最早在该标的下一根 K 的开盘成交。
3. **风控独立**：是否成交、成交多少只由 `RiskManager` 决定；策略的
   `target_pct` 只是请求，会被单票上限/最小单/整手/现金裁剪。
4. **规则可插拔**：T+0/T+1、涨跌停、税费、每手股数都来自 `MarketModel`
   配置，不在引擎里硬编码某个市场。
5. **订单可审计**：每笔意图经历 `REQUESTED → VALIDATED/REJECTED/NO_CHANGE
   → FILLED`，写入 `OrderJournal`。

## 模块边界

| 可以依赖 | 不应依赖 |
|---|---|
| `core` → 标准库 | 任何层 → 具体数据源/券商 SDK/密钥 |
| `factors.technical` → `core.types` | 策略 → 文件/网络 I/O 取行情 |
| `data` → `core.types` | 回测引擎 → 策略内部状态 |

## 有意不做（框架边界）

- 行情下载器、券商实盘下单、LLM 决策、组合优化、分钟/tick 级撮合：
  都应作为新实现挂在已有接口后（`DataProvider` / `Broker` / 策略层），
  而不是改核心语义。日内需求需先明确条与成交口径再扩展 `Bar` 与引擎。
