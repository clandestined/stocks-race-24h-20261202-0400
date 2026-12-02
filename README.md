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
* **Buy** when the close falls more than **80 bps** below that average
  (`log(close / SMA240) < -0.0080`). Each entry is **50% of equity**,
  bought in **5 equal tranches 4 bars apart** (averages the fill across
  the dip instead of catching one print).
* **Sell** the whole position when the close rises more than **30 bps**
  above the average, or after **240 bars** held.
* **No new buys in the last hour** of the window (scored bar ≥ 1380):
  a position opened there has no time to mean-revert before the
  window's final flattening sells it. Pending tranches are cancelled
  there too.
* **Loss cooldown:** after a losing exit, no new buy of that symbol
  for **60 bars** — a loss means the dip had not bottomed.
* **Circuit breaker** (race-day insurance; never fired on the dev
  window, whose worst 60-minute drop was −227 bps): if any asset falls
  more than **250 bps in 60 bars**, sell everything and pause new buys
  for 60 bars. The check runs *before* any pending buy tranche is
  sent, so a crash bar never opens a position it liquidates in the
  same reply.
* No stop-loss: deep dips that fall further are exactly the ones that
  revert hardest (adding one lost money in testing). Sells are never
  split: a split exit sold the second half lower in testing.

## Local results (dev window, official `grade-local`)

| metric | value |
|---|---|
| Net PnL | **+10.616 USDC** (+1.06%) |
| Trades | 27 (guardrail ≥ 20 ✓) |
| Max drawdown | 0.43% (guardrail ≤ 25% ✓) |
| Win rate | 0.80 (4 of 5 round trips) |
| Fees paid | 4.64 USDC |
| Net PnL at 2× fees | +5.96 USDC (still positive) |
| Determinism | L1 regrade reproduced byte for byte ✓ |

All five round trips were NVDAX dips bought ~$155–157 and sold
~$157–159 (+$2.67 to +$3.86 each, one −$1.98). QQQX/SPYX/TSLAX never
fell 80 bps below their 4-hour average on this window, so they never
traded — the rule is the same for all four symbols and will catch a
race-day dip in any of them.

## Robustness (offline backtests on the same dev bars)

* First half +7.15 USDC, second half +3.46 USDC (by round-trip close
  in the full run) — positive in both. As standalone 720-bar windows
  the halves read +7.15 / −1.16: the second half alone is dominated
  by the single losing trip, a cold-restart artefact, not a regime
  failure.
* Neighbouring parameters all profit: buy −75/−80/−85/−90 bps with
  sell +25/+30/+35/+40 bps give +$7.3 to +$13.3 (all 27 trades). The
  edge is a plateau, not a knife-edge (it does collapse at buy −60
  bps or sell +50/+60 bps, and at SMA 300 — all avoided by a wide
  margin).
* 6-hour blocks: +0.00 / +7.15 / +2.67 / +0.80 USDC.
* Block bootstrap of the dev bars (60-min blocks resampled with
  replacement, 200 draws, returns-stitched): 27.0% of resamples pass
  the full guardrails (PnL > 0 and ≥ 20 trades), 53.0% end profitable;
  120-min blocks: 23.5% pass, 47.5% profitable. The original bot
  scored 21.7% / 18.3% on the same draws.
* 10 synthetic stress regimes (trend ±200 bp/day, vol ×2 / ×0.5,
  flash crash + recovery, +300 bp gap, NVDAX-only crash, shuffled
  60-min blocks, grind down + vol ×1.5, flat): 6/10 pass, vs 3/10
  for the original bot. The four failures are the crash regimes
  (dip-buying into a −400/−500 bp crash loses $14–20 even with the
  breaker), the halved-vol regime (no dip reaches −80 bps, 0 trades)
  and the shuffled-blocks regime (12 trades, −$6.40).
* A vol-normalized threshold was tested and rejected: nine variants
  (rolling 240-bar return-vol scaling of the buy, and of buy+sell,
  K = 0.5–1.0, plus static per-symbol scaling) all lost money on the
  dev window (−$3.6 to −$11.1). The quiet symbols' whole deviation
  range barely exceeds one round trip's cost, and rescaling destroys
  even the NVDAX leg, so fixed thresholds carry the guardrail margin
  instead (27 trades vs the 20 minimum).

## Run locally

```sh
# needs python3.13 on PATH for the kit grader; the bot itself runs on 3.12+
node /path/to/kit/cli/makefun.mjs grade-local --kit /path/to/kit \
  --bot . --driver process --worktree
```

## License

MIT
