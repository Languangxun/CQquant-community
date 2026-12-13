"""Summary metrics from an equity curve [(date, asset)] and trades."""
import math


def max_drawdown(equity_curve):
    peak, mdd = 0.0, 0.0
    for _d, v in equity_curve:
        peak = max(peak, v)
        if peak > 0:
            mdd = min(mdd, v / peak - 1.0)
    return mdd


def summarize(equity_curve, trades):
    if not equity_curve:
        return {"total_return": 0.0, "max_drawdown": 0.0, "sharpe": 0.0,
                "n_trades": 0, "win_rate": 0.0, "final_asset": 0.0}
    start, end = equity_curve[0][1], equity_curve[-1][1]
    rets = []
    for i in range(1, len(equity_curve)):
        prev, cur = equity_curve[i - 1][1], equity_curve[i][1]
        rets.append(cur / prev - 1.0 if prev else 0.0)
    sharpe = 0.0
    if len(rets) >= 2:
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
        sd = math.sqrt(var)
        sharpe = mean / sd * math.sqrt(252) if sd > 0 else 0.0
    sells = [t for t in trades if t.side == "SELL"]
    wins = [t for t in sells if t.realized_pnl > 0]
    return {
        "total_return": (end / start - 1.0) if start else 0.0,
        "max_drawdown": max_drawdown(equity_curve),
        "sharpe": sharpe,
        "n_trades": len(trades),
        "n_sells": len(sells),
        "win_rate": (len(wins) / len(sells)) if sells else 0.0,
        "final_asset": end,
    }
