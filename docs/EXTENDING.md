# 扩展指南

## 1. 新策略

继承 `aiquant.core.strategy.BaseStrategy`，实现
`generate(bars_by_code, ctx) -> list[Signal]`，用 `@register` 自注册
（见 `examples/custom_strategy.py`）。牢记：输入已按日截断，不要在
`generate()` 里读文件/发网络请求取行情——数据归 `DataProvider`。

## 2. 新数据源

实现 `aiquant.data.provider.DataProvider` 的 `get_bars/codes`
（`get_batch/trade_dates` 有默认实现）：

```python
from aiquant.data.provider import DataProvider
from aiquant.core.types import Bar

class MyProvider(DataProvider):
    def codes(self): ...
    def get_bars(self, code, tail=None): ...  # 升序返回 list[Bar]
```

自带实现：`MemoryProvider`（字典，测试用）、`CsvProvider`
（`<dir>/<CODE>.csv`，表头 `date,open,high,low,close,vol`）、
`SqliteProvider`（只读表 `daily_bars(code,date,open,high,low,close,vol)`）、
`RemoteProvider`（`aiquant.data.remote`，只读 REST：`/api/kline` 等，
默认接入公开行情源，网页 SYS 页可换任意兼容地址）。三源在网页设置页
一键切换；策略也可直接粘贴到 SYS 页代码框验证/试运行/保存（禁 import，
见 `aiquant.web.custom_strategy`）。

## 3. 市场规则

`MarketModel(cfg)` 三种覆盖，按优先级：`overrides[code]` >
最长匹配的 `prefix_kinds[prefix]` > `defaults`。
字段：`kind/t0/limit_pct/stamp_tax/transfer_fee/lot_size`
（`lot_size=0` 表示可买小数份额）。

```python
MarketModel({
  "prefix_kinds": {"crypto:": {"kind": "crypto", "t0": True,
                               "limit_pct": 1.0, "lot_size": 0}},
  "overrides": {"MYCODE": {"t0": True, "limit_pct": 0.20, "lot_size": 1}},
})
```

## 4. 费用模型

改 `FeeModel(commission_rate, commission_min, stamp_tax_rate,
transfer_fee_rate)` 或整体替换 `PaperExecutor(fees=...)` 的费率对象
（需提供 `fee_for(side, amount, instrument)`）。

## 5. 券商（网页设置页接入，默认关闭）

框架已内置三家适配器（`aiquant.brokers`，均实现 `Broker` 的
`place_order/order_status/positions/cash`）：

- **Binance**：现货 REST，标准库 HMAC 签名；网页填 Key/Secret 与
  Base URL（测试网 `testnet.binance.vision` 可先联调）。
- **OKX**：v5 REST，HMAC+Passphrase 签名；可开模拟盘头。
- **长桥**：走官方 Python SDK（需自装 `longbridge`/`longport`），
  未装时网页会明确提示。

在 SYS 页选经纪商、填凭据、保存、点「测试连接（只读）」验证；
下单始终拒绝除非设置里同时启用连接+实盘并输入 `LIVE`。
密钥只存本地 `cqquant-settings.local.json`（0600），接口只回掩码。
上实盘前仍须自行完成：密钥隔离、风控前置（复用 `RiskManager`）、
幂等与对账、合规审查，并先在模拟盘长期验证。

## 6. 外部预测器（平台概率 / 本地 predect）

`aiquant.predictors` 是黑盒概率源：平台客户端只读取 `prob_up` 与阈值等
元数据字段，本地命令适配器只运行你在设置里填的命令模板并回收报告文本。
策略侧用 `platform_prob_example`，通过注入的
`prob_provider(code, signal_date)` 消费概率——回测只允许注入历史概率序列，
当前快照概率只用于网页「预测」面板，禁止拿现值回填历史（防未来函数）。

## 7. 自定义指标

在 `aiquant.factors.technical` 的风格上新增纯函数
（输入 list、输出与输入对齐的 list，窗口不足填 `None`），
策略层按下标取 `[-1]`。需要向量化时在你自己的模块里用 numpy。
