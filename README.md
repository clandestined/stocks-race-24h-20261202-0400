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
  bought in **8 equal tranches 2 bars apart** (averages the fill across
  the dip instead of catching one print).
* **Sell** the whole position when the close rises more than **30 bps**
  above the average, or after **240 bars** held, in **2 tranches
  1 bar apart**.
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
  same reply. If the breaker's sell is rejected at the fill (no_bar),
  the liquidation is **retried on the following bars** while the
  cooldown runs, instead of leaving the position trapped for the
  full 60 bars.
* **Exits before pending buys, one side per bar:** the sell decision
  runs before any pending buy tranche is sent, and a reply never
  carries both a buy and a sell of the same symbol — the old order
  let a final tranche and a sell go out in one reply and left the
  tranche as an orphan position at a V-bounce peak. Pending tranches
  are also **cancelled once the price recovers above the sell
  threshold**: the dip is over, stop buying into the peak.
* No stop-loss: deep dips that fall further are exactly the ones that
  revert hardest (adding one lost money in testing).

## Local results (dev window, official `grade-local`)

| metric | value |
|---|---|
| Net PnL | **+12.491 USDC** (+1.25%) |
| Trades | 46 (guardrail ≥ 20 ✓) |
| Max drawdown | 0.47% (guardrail ≤ 25% ✓) |
| Win rate | 0.80 (4 of 5 round trips) |
| Fees paid | 4.80 USDC |
| Net PnL at 2× fees | +7.67 USDC (still positive) |
| Determinism | L1 regrade reproduced byte for byte ✓ |

All five round trips were NVDAX dips bought ~$155–157 and sold
~$157–159 (+$4.54, +$3.90, +$3.27, +$3.01 each, one −$2.23).
QQQX/SPYX/TSLAX never fell 80 bps below their 4-hour average on this
window, so they never traded — the rule is the same for all four
symbols and will catch a race-day dip in any of them. The symmetric
TWAP (buy 8 tranches / 2 bars apart, sell 2 tranches / 1 bar apart)
is what lifts the dev score from +$10.62 / 27 trades: T3's re-spar
round 2 verified it in the official fill model (+$12.49 / 46 trades,
bootstrap pass 25.0% → 46.5%).

## Robustness (offline backtests on the same dev bars)

* First half +8.44 USDC, second half +4.05 USDC (by round-trip close
  in the full run) — positive in both. As standalone 720-bar windows
  the halves read +8.44 / −0.74: the second half alone is dominated
  by the single losing trip, a cold-restart artefact, not a regime
  failure.
* Neighbouring parameters all profit: buy −75/−80/−85/−90 bps with
  sell +25/+30/+35/+40 bps give +$9.1 to +$14.8 (42–46 trades), and
  buy splits 7/9, gaps 1/3, sell splits 1/3/4 and sell gap 2 give
  +$11.1 to +$13.9. The edge is a plateau, not a knife-edge (it does
  collapse at buy −60 bps or sell +50/+60 bps, and at SMA 300 — all
  avoided by a wide margin). SELL_SPLIT 3/4 score marginally higher
  on dev (+$13.15 / +$13.24) but were not adopted: the shipped
  2-tranche exit is the T3-verified candidate, and the difference is
  within dev noise.
* 6-hour blocks: +0.00 / +8.44 / +3.27 / +0.79 USDC.
* Block bootstrap of the dev bars (60-min blocks resampled with
  replacement, 200 draws, returns-stitched): 49.5% of resamples pass
  the full guardrails (PnL > 0 and ≥ 20 trades), 54.0% end profitable;
  120-min blocks: 46.0% pass, 49.0% profitable. The previous commit
  scored 27.0% / 53.0% and 22.5% / 45.0% on the same draws.
* 10 synthetic stress regimes (trend ±200 bp/day, vol ×2 / ×0.5,
  flash crash + recovery, +300 bp gap, NVDAX-only crash, shuffled
  60-min blocks, grind down + vol ×1.5, flat): 5/10 pass, same count
  as the previous commit, but every passing regime scores higher
  (uptrend +10.40, vol ×2 +10.16, gap +9.38, grind +5.02) and the
  choppy regime now nearly meets the bar (19 trades, −$6.27). The
  five failures are the crash regimes (dip-buying into a −400/−500 bp
  crash loses $15–19 even with the breaker), the halved-vol regime
  (no dip reaches −80 bps, 0 trades), the flat regime (0 trades) and
  the shuffled-blocks regime.
* Two live-race bugs found by T3's re-spar round 2 and fixed here,
  each verified against a synthetic repro of the failure: (1) a
  same-bar [buy, sell] orphan in a V-bounce and a [buy, buy]
  double-entry after a no_bar rejection — fixed by deciding exits
  before pending buys, same-bar buy/sell guards, and cancelling
  pending buys on recovery; (2) a breaker sell rejected (no_bar)
  trapping the position for the full 60-bar cooldown — fixed by
  retrying the liquidation on the following bars (repro: position
  now exits 2 bars after the trip instead of being locked 60).
  A latent pend_sell bookkeeping fault found while probing
  SELL_SPLIT 3 (stale queued sell blocking re-entry) was also fixed;
  the shipped 2-tranche exit is unaffected (identical action log).
* A vol-normalized threshold was tested and rejected: nine variants
  (rolling 240-bar return-vol scaling of the buy, and of buy+sell,
  K = 0.5–1.0, plus static per-symbol scaling) all lost money on the
  dev window (−$3.6 to −$11.1). The quiet symbols' whole deviation
  range barely exceeds one round trip's cost, and rescaling destroys
  even the NVDAX leg, so fixed thresholds carry the guardrail margin
  instead (46 trades vs the 20 minimum).

## Run locally

```sh
# needs python3.13 on PATH for the kit grader; the bot itself runs on 3.12+
node /path/to/kit/cli/makefun.mjs grade-local --kit /path/to/kit \
  --bot . --driver process --worktree
```

## License

MIT
