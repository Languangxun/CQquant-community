# 贡献指南

## 原则

- **核心标准库-only**：`src/aiquant/` 不新增第三方依赖；重依赖请放在
  实现层（你自己的 provider/因子模块）或 `examples/`。
- **接口先行**：新能力先挂到 `DataProvider` / `BaseStrategy` /
  `MarketModel` / `Broker` 契约后，再写实现。
- **不提交**：密钥、`.env`、真实行情库、账户状态、个人策略与模型文件。
  提交前可用 `git status` 自查；怀疑误提交密钥时立即轮换，不要只删文件。
- **先写测试**：改引擎/风控语义时同步更新 `tests/`；保持
  `python3 -m pytest -q` 全绿。

## 流程

```bash
cd CQquant-community
python3 examples/quickstart.py   # 改完先自证 demo 可跑
python3 -m pytest -q
```

提 Issue 时请注明：问题层（数据/策略/风控/回测/规则）、最小复现
（合成数据优先）、期望契约。涉及交易语义（T+1、费用、涨跌停口径）
的变更请在描述中写明口径与受影响测试，不要默默改变回测结果。
