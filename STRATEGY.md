# STRATEGY.md — BTC Ledger bot

Entry for [BTC Ledger: Trade 14 Assets, Keep the Most BTC](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
(protocol `agent-fun/btc-ledger/v1`). The bot starts with 1 BTC and trades ETH, SOL
and RAY against BTC on 15-minute candles. Score = final BTC × (1 − worst drawdown),
so a deep drawdown costs exactly as much as a lost gain — the whole strategy is built
around that product, not around maximising final BTC alone.

## How it decides

Per asset, the bot keeps two EMAs of the log close: fast (24 candles = 6h) and slow
(96 candles = 24h). It buys only when the trend is established, and it exits the
moment the trend turns.

**Buy** (one position per asset, 30% of total holdings, no pyramiding), when all hold:

- fast log-EMA exceeds slow log-EMA by at least 0.50% (a real uptrend in BTC terms,
  not 15-minute noise);
- the last 1-hour log return is non-negative;
- the last 8-hour log return exceeds 0.10%;
- at least 24 candles (6h) have been seen, so the slow EMA is meaningful;
- no drawdown-guard cooldown is active (see below).

**Sell 100%** of the position when any of these holds:

- fast log-EMA falls 0.10% below slow log-EMA (trend reversal);
- the close drops 4% below the highest close seen since entry (trailing stop);
- the equity drawdown guard fires (see below).

Otherwise it holds. An asset with no candle at a step gets no decision; a missing
candle also means a pending order for that asset never filled, and the bot's ledger
mirror accounts for that.

## Risk controls

- **Ledger mirror.** The bot replicates the replay ledger exactly (integer pBTC math,
  fills at the next candle's open, 0.3% fee, order-rejection rules) from its own
  decisions and the candles it receives. It therefore always knows its true total
  holdings E (BTC balance + positions at latest close) and its running equity peak,
  and sizes every buy as exactly 30% of E.
- **Drawdown guard.** If equity falls more than 2.5% below its running peak, the bot
  sells every position and pauses new buys for 48 steps (12h). The pause is
  time-limited on purpose: a latched guard would sit out the next rally entirely.
- **One position per asset, fixed size.** No adding to winners: adding into a winner
  also adds into the drawdown when the trend turns. Maximum exposure is 90% of
  holdings (3 × 30%), and in practice the bot is usually flat or in one to three
  positions.
- **Deterministic.** No randomness, no wall clock, no network, Python 3.13 stdlib only.
  The same input lines always produce the same decisions, so the two grading runs
  agree byte for byte.

## Practice-window numbers (2026-12-01T00:15Z – 2026-12-04T00:00Z, 288 steps)

Graded with a faithful local replay of the harness ledger (exact integer pBTC math,
fill at next open, 0.3% fee, score = floor(F × (1 − D))):

| Bot | Score (BTC) | Final BTC | Worst drawdown | Trades |
| --- | --- | --- | --- | --- |
| **This bot** | **1.025012** | **1.043647** | **1.7855%** | **5** |
| hold (kit baseline) | 1.000000 | 1.000000 | 0.0000% | 0 |
| momentum (kit baseline, node) | 0.620892 | 0.787967 | 21.2032% | 440 |
| momentum-python (kit baseline) | 0.620892 | 0.787967 | 21.2032% | 440 |

The bot's 5 trades: one losing RAY round-trip (buy step 125, sell step 182) in the
flat first half, then three entries into the day-2 rally — ETH step 233, RAY step 235,
SOL step 243 — all held to the closing sale. Per-6-hour-block equity change (BTC):
blocks 0–4 flat (no trades), block 5 −0.0038, block 6 +0.0020, block 7 −0.0070,
block 8 flat, block 9 +0.0068, block 10 +0.0347, block 11 +0.0139. The gain is spread
across three 6-hour blocks and three assets, not a single candle; the early losing
trade shows the bot also trades (and loses a little) outside the rally. Two runs of
the bot on the practice window give byte-identical decision logs.

## Why this should survive the unseen final window

The parameters sit on a flat plateau, not a sharp optimum: neighbouring settings
(trend threshold 0.004–0.005, size 28–30%, fast/slow spans 16/64, 24/96 and 32/128)
all score 1.016–1.025 on the practice window, while the losing variants (chasing
every candle like the momentum baseline, or a 1.5% drawdown guard that fires on
noise) score well below 1.0. If the final window is flat, the bot mostly holds and
scores near 1.0; if it trends, the EMA pair plus the trailing stop is designed to
catch the move and exit when it turns. Nothing in the design depends on the practice
window's specific rally timing.
