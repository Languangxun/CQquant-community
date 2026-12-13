"""Demo CLI: run the example strategy on synthetic data (or CSV bars).

    python -m aiquant.cli                 # synthetic demo
    python -m aiquant.cli --csv-dir data/my_bars
    python -m aiquant.cli --config config.example.toml
"""
import argparse

from .backtest.engine import run_backtest
from .core.config import load_config
from .data.provider import CsvProvider
from .data.synthetic import synthetic_provider
from .strategies.example_ma_cross import MaCrossExample


def build_parser():
    p = argparse.ArgumentParser(prog="aiquant-demo",
                                description="Framework demo (synthetic/CSV data only)")
    p.add_argument("--csv-dir", help="directory of <CODE>.csv daily bars")
    p.add_argument("--config", help="TOML config (see config.example.toml)")
    p.add_argument("--capital", type=float, default=None)
    p.add_argument("--seed", type=int, default=42)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config) if args.config else load_config()
    if args.capital is not None:
        cfg.capital = args.capital
    provider = CsvProvider(args.csv_dir) if args.csv_dir \
        else synthetic_provider(seed=args.seed)
    result = run_backtest(provider, MaCrossExample(), cfg=cfg)
    m = result.metrics
    print(f"codes={provider.codes()}  capital={cfg.capital:.2f}")
    print(f"final_asset={m['final_asset']:.2f}  total_return={m['total_return']:.2%}  "
          f"max_drawdown={m['max_drawdown']:.2%}  sharpe={m['sharpe']:.2f}")
    print(f"trades={m['n_trades']}  sells={m.get('n_sells', 0)}  "
          f"win_rate={m['win_rate']:.0%}")
    for t in result.trades[:20]:
        print(f"  {t.date} {t.side:4s} {t.code} {t.shares:g} @ {t.price:.2f} "
              f"fee={t.fee:.2f} {t.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
