# BTC Ledger Bot

[![make.fun](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/imusic-487/btc-ledger-bot/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/imusic-487/btc-ledger-bot/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A deterministic trend-following bot for the make.fun competition
[BTC Ledger: Trade 14 Assets, Keep the Most BTC](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

It starts with 1 BTC and trades ETH, SOL and RAY against BTC on 15-minute candles.
Per asset it follows a fast (6h) vs slow (24h) EMA pair on the log close: it buys
30% of total holdings only into an established uptrend, and sells everything when
the trend turns or a 4% trailing stop is hit. An exact mirror of the replay ledger
(integer pBTC math, fills at the next open, 0.3% fee) tracks true holdings and the
equity peak, and a 2.5% drawdown guard sells all positions and pauses buys for 12h.

Practice window (Dec 1–4, 2026, 288 steps): **score 1.025012 BTC** (final 1.043647
BTC, worst drawdown 1.7855%, 5 trades) — vs 1.000000 for the hold baseline and
0.620892 for the momentum baseline. See [STRATEGY.md](STRATEGY.md) for the full
design and numbers.

Run it with Python 3.13, stdlib only, no network:

```sh
python3 main.py < candles.jsonl
```

One JSON candle per line in, one decision (`hold`, `buy`/`sell` with `pct`) per line
out, until stdin closes.
