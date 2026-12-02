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
  above the average, or after **240 bars** held, in **4 tranches
  1 bar apart** — each tranche a true equal share of what is still
  held (`held_qty // 4`), and the split stays armed until the position
  is actually gone, so a tranche rejected at the fill (`no_bar`) is
  re-split from the full remainder on the next bar instead of being
  stranded until the hold timeout.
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
  threshold**, and the cancellation now runs **before** the exit loop,
  so a V-bounce bar sells the (partial) position instead of skipping
  the exit while tranches are still pending. The entry stamp is also
  never cleared on a bar a buy tranche was just sent, so a final
  tranche that has not filled yet cannot lose its exit timer.
* No stop-loss: deep dips that fall further are exactly the ones that
  revert hardest (adding one lost money in testing).

## Local results (dev window, official `grade-local`)

| metric | value |
|---|---|
| Net PnL | **+14.017 USDC** (+1.40%) |
| Trades | 54 (guardrail ≥ 20 ✓) |
| Max drawdown | 0.46% (guardrail ≤ 25% ✓) |
| Win rate | 0.80 (4 of 5 round trips) |
| Fees paid | 4.80 USDC |
| Net PnL at 2× fees | +9.19 USDC (still positive) |
| Determinism | L1 regrade reproduced byte for byte ✓ |

All five round trips were NVDAX dips bought ~$155–157 and sold
~$157–159 (+$5.57, +$4.13, +$3.44, +$3.11 each, one −$2.23).
QQQX/SPYX/TSLAX never fell 80 bps below their 4-hour average on this
window, so they never traded — the rule is the same for all four
symbols and will catch a race-day dip in any of them. The symmetric
TWAP (buy 8 tranches / 2 bars apart, sell 4 tranches / 1 bar apart)
is what lifts the dev score from +$10.62 / 27 trades: T3's re-spar
round 2 verified it in the official fill model (+$12.49 / 46 trades,
bootstrap pass 25.0% → 46.5%), and re-spar round 3's 4-tranche exit
lifts it further to +$14.02 / 54 trades (bootstrap pass 46.5% →
50.0%), exactly as round 3 predicted (+$14.02 / 54).

## Robustness (offline backtests on the same dev bars)

* First half +9.70 USDC, second half +4.32 USDC (by round-trip close
  in the full run) — positive in both. As standalone 720-bar windows
  the halves read +9.70 / −0.65: the second half alone is dominated
  by the single losing trip, a cold-restart artefact, not a regime
  failure.
* Neighbouring parameters all profit: buy −75/−80/−85/−90 bps with
  sell +25/+30/+35/+40 bps give +$10.6 to +$14.7 (53–54 trades), and
  buy splits 7/9, gaps 1/3, sell splits 1/3 and sell gap 2 give
  +$11.1 to +$15.4. The edge is a plateau, not a knife-edge (it does
  collapse at buy −60 bps or sell +50/+60 bps, and at SMA 300 — all
  avoided by a wide margin). SELL_SPLIT 1/3 score +$11.07 / +$13.63
  against the shipped 4's +$14.02.
* 6-hour blocks: +0.00 / +9.70 / +3.44 / +0.88 USDC.
* Block bootstrap of the dev bars (60-min blocks resampled with
  replacement, 200 draws, returns-stitched): 50.0% of resamples pass
  the full guardrails (PnL > 0 and ≥ 20 trades), 54.5% end profitable;
  120-min blocks: 47.5% pass, 50.5% profitable. The previous commit
  scored 49.5% / 54.0% and 46.0% / 49.0% on the same draws.
* 10 synthetic stress regimes (trend ±200 bp/day, vol ×2 / ×0.5,
  flash crash + recovery, +300 bp gap, NVDAX-only crash, shuffled
  60-min blocks, grind down + vol ×1.5, flat): 5/10 pass, same count
  as the previous commit, but every passing regime scores higher
  (uptrend +12.15, vol ×2 +13.44, gap +10.78, grind +7.19, and the
  downtrend now passes at +0.14) and the choppy regime now clears the
  trade bar (21 trades, −$6.26). The five failures are the crash
  regimes (dip-buying into a −400/−500 bp crash loses $15–18 even
  with the breaker), the halved-vol regime (no dip reaches −80 bps,
  0 trades), the flat regime (0 trades) and the shuffled-blocks
  regime.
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
* T3's re-spar round 3 found two more live-race bugs, both fixed and
  verified against synthetic repros (the old code fails all four,
  the new code passes all four): (1) the pend_sell state machine
  deleted the split on send, before the fill was confirmed, so a
  tranche rejected at the fill (no_bar) stranded its share until the
  240-bar hold timeout — fixed by sizing every tranche from what is
  actually still held and keeping pend_sell armed until the position
  is gone (repro: tranche-1 no_bar retries with the full remainder
  and exits on the next fill; tranche-2 no_bar retries the next bar);
  (2) the exit loop skipped symbols with pend_buy armed before the
  recovery cancellation ran, and the entry stamp was cleared on a bar
  a final buy tranche was just sent — fixed by cancelling pend_buy
  before the exit loop and guarding the stamp pop with
  bought_this_bar (repro: a +40 bps V-bounce bar now sells while
  tranches are pending; a final tranche followed by a +40 bps bar
  exits within a few bars instead of ~240 bars later).
* A vol-normalized threshold was tested and rejected: nine variants
  (rolling 240-bar return-vol scaling of the buy, and of buy+sell,
  K = 0.5–1.0, plus static per-symbol scaling) all lost money on the
  dev window (−$3.6 to −$11.1). The quiet symbols' whole deviation
  range barely exceeds one round trip's cost, and rescaling destroys
  even the NVDAX leg, so fixed thresholds carry the guardrail margin
  instead (54 trades vs the 20 minimum).

## Run locally

```sh
# needs python3.13 on PATH for the kit grader; the bot itself runs on 3.12+
node /path/to/kit/cli/makefun.mjs grade-local --kit /path/to/kit \
  --bot . --driver process --worktree
```

## License

MIT
