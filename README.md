# CQquant-community

开源社区版量化框架 + 网页面板（原 ai-quant 社区骨架的更名版；Python 包名仍为
`aiquant` 以兼容已有导入，发行名/界面名/目录名均为 **CQquant-community**）。

把量化研究/模拟盘拆成可插拔的几层：数据源（三选一，网页可换）、策略（内置选择
或网页粘贴自定义）、风控、模拟账户；可选经纪商适配（Binance/OKX/长桥）。
**日常操作全部在网站上完成，命令行仅用于启动服务。**

> ⚠️ 本仓库不含密钥与真实账户；示例策略是教学示例，合成数据是确定性随机游走。
> **模拟盘/回测结果不代表未来收益；框架不构成投资建议。** 上实盘须由你自行审计
> 风控、密钥保管、合规与券商规则，并自担风险；经纪商下单默认关闭。

![CQquant-community 网页面板总览](docs/assets/dashboard-top.png)

*面板总览（远程真实数据 + 示例策略回测；结果仅为演示，不代表未来表现）。*

## 架构

信号只取决于 T 日及以前的数据，T+1 才执行——回测与模拟盘共用同一条链：

```
DataProvider ──Bar──▶ Strategy.generate(bars[:T], ctx) ──Signal──▶ RiskManager
   (Memory/CSV/SQLite)      BaseStrategy + 注册表                  (独立预交易门)
                                                                        │
                              PaperAccount ◀── PaperExecutor ◀ fills ┘
                              (cash/持仓/T+1)   (费用/订单日志)
回测引擎_backtest/engine.py_：逐日截断喂信号、次日开盘成交、收盘估值出净值曲线
```

| 层 | 模块 | 职责 |
|---|---|---|
| 类型 | `aiquant.core.types` | `Bar / Signal / OrderIntent / Trade / Position`（标准库 dataclass） |
| 策略 | `aiquant.core.strategy` | `BaseStrategy.generate()` 契约 + 全局注册表（装饰器自注册） |
| 因子 | `aiquant.factors.technical` | 教科书指标：SMA/EMA/RSI/ATR/收益（纯 Python，无 numpy 依赖） |
| 数据 | `aiquant.data.provider` / `aiquant.data.remote` | Memory/CSV/SQLite + 远程只读 REST（网页可切换三源） |
| 规则 | `aiquant.trading.instruments` | `MarketModel`：T+0/T+1、涨跌停、印花税/过户费、每手股数，可配置覆盖 |
| 风控 | `aiquant.risk.manager` | 独立拦截层：持仓数/单票上限/最小单/整手/现金/可卖股数/涨跌停 |
| 执行 | `aiquant.trading.{account,executor,orders}` | 模拟账户（FIFO 批次+T+1 解锁）/ 成交与费用 / 订单生命周期日志 |
| 回测 | `aiquant.backtest` | 因果逐日回测（T 日信号→T+1 开盘成交）+ 收益/回撤/Sharpe 指标 |
| 券商 | `aiquant.brokers`（Binance/OKX/Longbridge） | 协议 `aiquant.broker.Broker` 的三家适配器；网页填密钥、测连接、下单需显式 LIVE |
| 面板 | `aiquant.web` | 标准库 HTTP 服务 + 终端面板；SYS 页管数据源/策略/经纪商/参数 |

设计取舍：核心零第三方依赖（Python ≥3.10；配置用标准库 `tomllib`，
Python ≥3.11 直接可用），刻意能在树莓派/CI 上跑。需要向量化时在你
自己的因子/数据源层加 numpy/pandas，不要反向污染核心接口。

## 快速开始

```bash
cd CQquant-community
python3 examples/quickstart.py          # 合成数据 + 示例策略回测，无需安装
python3 -m pytest -q                    # 框架自检
python3 -m pip install -e .             # 可选：安装后用 aiquant-demo
python3 -m aiquant.cli --seed 7         # 或：aiquant-demo --csv-dir <你的CSV目录>
```

CSV 数据格式：目录下每只标的一个 `<CODE>.csv`，
表头 `date,open,high,low,close,vol`（`YYYY-MM-DD`）。SQLite 接口期望
表 `daily_bars(code,date,open,high,low,close,vol)`（只读）。见 `docs/EXTENDING.md`。

## 网页面板（终端风）

零依赖标准库服务（`src/aiquant/web/`），四页：总览（行情带/净值曲线/标的榜）、
标的详情（报价行/收盘图/字段表）、交易（持仓/成交/订单日志）、系统设置。
顶部为命令栏（如输入 `GP sh600519` 后按 `<GO>`），底部为编号功能键。

**网站上能做的事**（SYS 设置页）：数据源切换（远程行情 API 为默认真实标的：
茅台/腾讯/苹果/BTC 等，含连通测试、代码搜索、市场概览一键加标的；合成/本地
CSV 可选）；策略选择（含参数）与自定义策略代码粘贴、验证、试运行、保存；
外部预测（StockModel 平台概率客户端：填 Key 后预测快照/查余额/看模型列表，
按条计费；本地 predect 命令模板填你本机的桌面预测工具命令，一键取报告，
桌面代码不打包进本仓库）；经纪商凭据填写（币安/OKX/长桥）、只读连接测试、
下单（须启用+实盘+输入 LIVE）；运行参数修改后一键重跑回测。设置保存在本地
`cqquant-settings.local.json`（权限 0600，密钥不进 git、接口只回掩码）。

```bash
cd CQquant-community
PYTHONPATH=src python3 -m aiquant.web.app --port 8765   # 之后一切在浏览器里操作
# 安装后亦可用：cqquant-web --port 8765
```

接口：`GET /api/health|meta|settings|strategies`、
`GET|POST /api/backtest|settings`、`POST /api/source/test`、
`GET /api/source/search|markets`、`POST /api/strategies/preview`、
`POST /api/broker/test|order`。
设计为独立终端语言（纯黑+琥珀基础字色、数字等宽、2px 圆角、编号菜单与
三色键帽），不使用任何第三方品牌商标/Logo/素材。

## 写你自己的策略（3 步）

```python
from aiquant.core.strategy import BaseStrategy, register
from aiquant.core.types import Signal
from aiquant.factors.technical import sma

@register
class MyStrategy(BaseStrategy):
    name = "my_strategy"
    def generate(self, bars_by_code, ctx=None):
        out = []
        for code, bars in bars_by_code.items():
            if len(bars) < 21:
                continue
            ma20 = sma([b.close for b in bars], 20)[-1]
            if bars[-1].close > ma20:
                out.append(Signal(code=code, action="BUY", score=60.0,
                                  reason="close>MA20",
                                  signal_date=ctx["date"], target_pct=20.0))
        return out
```

完整模板见 `examples/custom_strategy.py`；扩展数据/券商/市场规则见
`docs/EXTENDING.md`；分层说明见 `docs/ARCHITECTURE.md`。

## 配置

复制 `config.example.toml` 为本地配置（本金、费用、风控上限等；
**不要把密钥写进入库的配置文件**，见 `SECURITY.md`）：

```bash
python3 -m aiquant.cli --config config.example.toml
```

## 目录

```
community/
├── pyproject.toml            # 可选安装/打包；核心零依赖
├── src/aiquant/              # 框架本体（见上表）
├── examples/                 # quickstart.py / custom_strategy.py
├── tests/                    # 因果性、风控、数据层冒烟测试
├── docs/                     # ARCHITECTURE.md / EXTENDING.md
└── config.example.toml
```

## 参与贡献

见 `CONTRIBUTING.md`。保持核心标准库-only；新增策略/数据请放
`examples/` 或你自己的仓库，通过接口接入，不要把私有数据/真实密钥
提交进来。

## 许可

MIT（见 `LICENSE`）。分层思想参考 MIT 项目 QUANTAXIS 与 zvt 的
接口形状（数据层 / 统一账户订单 / 可回测可实盘策略基类），未复制源码；
再分发时请保留本许可与归因说明。
