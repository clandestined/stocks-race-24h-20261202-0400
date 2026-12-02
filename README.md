# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/clandestined/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/clandestined/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A tokenized-stock trading bot for the make.fun bounty
`stocks-race-24h-20261202-0400`: trade NVDAX, QQQX, SPYX and TSLAX
(xStocks on Solana, Raydium CLMM) minute by minute on $1,000 of paper
money, long-only, for the highest net PnL over 24 hours.

## Entry point

`main.py` (Python 3.13, standard library only, no network,
deterministic). It speaks `agent-fun/bars-replay/v1` on stdin/stdout:
one `hello`, one batch per minute, one reply per batch echoing its
`seq`. The wire handling lives in `vendor/makefun_bars.py` (a copy of
the kit's `sdk/makefun_bars.py`); the strategy is `main.py`.

## Strategy: buy the dip against a slow baseline

A full round trip costs ~42 bps (10 bps fee + 5 bps slippage + pool
impact), so 1-minute momentum scalping bleeds fees on every whipsaw —
all five house baselines that trade often lose $30–65 on the dev
window. The dev window's moves are slow drifts with ~100–200 bps
hourly swings, mostly on NVDAX/TSLAX, so this bot does the opposite:
few, patient trades that clear the cost with room to spare.

* **Baseline:** the 240-bar (4-hour) simple moving average of the close.
* **Buy** when the close falls more than **85 bps** below that average
  (`log(close / SMA240) < -0.0085`). Each entry is **50% of equity**,
  bought in **4 equal tranches 6 bars apart** (averages the fill across
  the dip instead of catching one print).
* **Sell** the whole position when the close rises more than **40 bps**
  above the average, or after **240 bars** held.
* **No new buys in the last hour** of the window (scored bar ≥ 1380):
  a position opened there has no time to mean-revert before the
  window's final flattening sells it.
* **Circuit breaker** (race-day insurance; never fired on the dev
  window, whose worst 60-minute drop was −227 bps): if any asset falls
  more than **250 bps in 60 bars**, sell everything and pause new buys
  for 60 bars.
* No stop-loss: deep dips that fall further are exactly the ones that
  revert hardest (adding one lost money in testing). Sells are never
  split: a split exit sold the second half lower in testing.

## Local results (dev window, official `grade-local`)

| metric | value |
|---|---|
| Net PnL | **+11.567 USDC** (+1.16%) |
| Trades | 24 (guardrail ≥ 20 ✓) |
| Max drawdown | 0.57% (guardrail ≤ 25% ✓) |
| Win rate | 0.80 (4 of 5 round trips) |
| Fees paid | 5.05 USDC |
| Net PnL at 2× fees | +6.51 USDC (still positive) |
| Determinism | L1 regrade reproduced byte for byte ✓ |

All four completed round trips were NVDAX dips bought ~$155–157 and
sold ~$157–159 (+$3.18 to +$4.24 each). QQQX/SPYX/TSLAX never fell
85 bps below their 4-hour average on this window, so they never
traded — the rule is the same for all four symbols and will catch a
race-day dip in any of them.

## Robustness (offline backtests on the same dev bars)

* First half +7.70 USDC, second half +3.85 USDC — positive in both.
* Neighbouring parameters all profit: buy −80/−90 bps with sell
  +20/+30/+40 bps give +$6.0 to +$11.8; SMA 120/180/240 give
  +$4.1/+$7.3/+$11.6. The edge is a plateau, not a knife-edge
  (it does collapse at buy −60 bps or sell +50/+60 bps, and at
  SMA 300 — all avoided by a wide margin).
* 6-hour blocks: +0.00 / +8.56 / +3.40 / +3.39 USDC.

## Run locally

```sh
# needs python3.13 on PATH for the kit grader; the bot itself runs on 3.12+
node /path/to/kit/cli/makefun.mjs grade-local --kit /path/to/kit \
  --bot . --driver process --worktree
```

## License

MIT
