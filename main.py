"""stocks-race-24h-20261202-0400: dip-buying mean-reversion bot.

Strategy
--------
Long-only, one rule per asset (NVDAX, QQQX, SPYX, TSLAX):

* Baseline: the 240-bar simple moving average of the close.
* Buy when the close falls more than 80 bps below that average
  (log(close / SMA240) < -0.0080): a dip against a slow baseline.
  Each entry is 50% of equity, bought in 8 equal tranches 2 bars apart
  (averages the fill across the dip instead of catching one print).
* Sell the whole position when the close rises more than 30 bps above
  the average (log(close / SMA240) > +0.0030), or after 240 bars held,
  in 4 tranches 1 bar apart. The sell sits 10 bps below the original
  +40: on the dev window the best reversion peaked at +40.6 bps, so +40
  was a knife-edge; +30 banks weaker reversions instead of holding
  them to the timeout.
* No new buys in the last hour of the window (scored bar >= 1380):
  a position opened there has no time to mean-revert before the
  window's final flattening sells it. Pending tranches are cancelled
  there too: a tranche filled past the cutoff is pure flatten risk.
* After a losing exit, no new buy of that symbol for 60 bars: a loss
  means the dip had not bottomed, and re-entering at once re-buys
  the same falling knife.
* Circuit breaker (race-day insurance, never fired on the dev window):
  if any asset falls more than 250 bps in 60 bars, sell everything and
  pause new buys for 60 bars. The check runs BEFORE any pending buy
  tranche is sent, so a crash bar never opens a new position it
  liquidates in the same reply. If the breaker's sell is rejected at
  the fill (no_bar), the liquidation is RETRIED on subsequent bars
  while the cooldown runs, instead of leaving the position trapped
  for the full 60 bars.
* Exits are decided BEFORE pending buy tranches are sent, and a bar
  never carries both a buy and a sell of the same symbol: the old
  order let a final tranche and a sell go out in one reply, leaving
  the tranche as an orphan position at the peak of a V-bounce.
  Pending tranches are also cancelled once the price has recovered
  above the sell threshold: the dip is over, stop buying into it.

Why this shape: a full round trip costs ~42 bps (10 bps fee + 5 bps
slippage + pool impact), so 1-minute momentum scalping bleeds fees on
every whipsaw (all five house baselines that trade often lose $30-65
on the dev window). The dev window's moves are slow drifts with
~100-200 bps hourly swings, mostly on NVDAX/TSLAX; buying a deep dip
against a 4-hour average and selling the reversion clears the cost
with room to spare, while turnover stays low (about 54 trades).

Costs are the whole game, so there is no stop-loss:
deep dips that fall further are exactly the ones that revert hardest.
Exits are split in 4 only because each later tranche fills one bar
later at a still-reverting price; buys are split in 8 for the same
averaging reason. Each sell tranche is a true equal share of what is
still held (held_qty // SELL_SPLIT), and the split state is kept armed
until the position is actually gone: a tranche rejected at the fill
(no_bar) is re-split from the full remainder on the next bar, never
stranded until the hold timeout.

Robustness (see README): neighbouring buy/sell thresholds all profit
on the dev window (+$7.3 to +$13.3); the edge is a plateau, not a
knife-edge. A vol-normalized threshold was tested and REJECTED: nine
variants (rolling and static per-symbol scaling, buy-only and
buy+sell) all lost money on the dev window (-$3.6 to -$11.1) — the
quiet symbols' whole deviation range barely exceeds one round trip's
cost, and rescaling destroys even the NVDAX leg. Fixed thresholds
with a symmetric 8-tranche buy / 4-tranche sell carry the guardrail margin instead.

Determinism: pure function of the hello + batches. No clock, no
environment, no randomness, no network. Integer price/sum arithmetic
for the average; one float log per symbol per bar. Stdlib only.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- tuned on the dev window, checked for robustness (see README) ---
SMA_BARS = 240            # slow baseline length, in 1-minute bars
BUY_DEV_BPS = -80         # buy when log(close / SMA) < -80 bps
SELL_DEV_BPS = 30         # sell when log(close / SMA) > +30 bps
HOLD_MAX_BARS = 240       # or sell after this many bars held
MAX_WEIGHT_BPS = 5000     # 50% of equity per asset (== caps.max_weight_bps)
BUY_SPLIT = 8             # tranches per entry
SPLIT_GAP_BARS = 2        # bars between buy tranches
SELL_SPLIT = 4            # tranches per exit
SELL_GAP_BARS = 1         # bars between sell tranches
LATE_CUTOFF_BAR = 1380    # no new buys once the scored bar reaches this
BREAKER_DROP_BPS = -250   # 60-bar log drop that trips the circuit breaker
BREAKER_LOOKBACK = 60     # bars for the breaker drop
BREAKER_COOLDOWN = 60     # bars with no new buys after a trip
LOSS_COOLDOWN_BARS = 60   # bars with no new buy of a symbol after a losing exit
MAX_SLIPPAGE_BPS = 1000   # wide: fills are ~5 bps + impact; never the binding reject

# dev in bps, from integer raw prices: 10000 * log(now * n / rolling_sum)
def _dev_bps(now, rolling_sum, n):
    return 10000.0 * math.log(now * n / rolling_sum)


class Bot:
    def __init__(self):
        self.closes = {}       # symbol -> list[int] of raw closes, oldest first
        self.roll = {}         # symbol -> int, sum of the last SMA_BARS closes
        self.entry_seq = {}    # symbol -> seq of the first buy decision
        self.pend_buy = {}     # symbol -> [tranches_left, amount_micro, next_seq]
        self.pend_sell = {}    # symbol -> [tranches_left, next_seq]
        self.breaker_liquidating = False  # trip sell sent, position may still exist
        self.cool_until = -1   # seq before which no new buys (breaker)
        self.loss_until = {}   # symbol -> seq before which no new buy (after a loss)
        self.min_notional = 1000000
        self.warmup_bars = 0
        self.max_orders = 16

    def on_hello(self, state):
        self.warmup_bars = state.warmup_bars
        self.min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        self.max_orders = int(state.hello["caps"]["max_orders_per_bar"])
        for s in state.hello["symbols"]:
            self.closes[s["symbol"]] = []
            self.roll[s["symbol"]] = 0

    def _note_close(self, state, batch):
        # Only the bars this batch actually carries (a symbol with no bar
        # this minute keeps its last close; appending state.close() again
        # would double-count it).
        for bar in batch.get("bars", []):
            symbol = bar["symbol"]
            hist = self.closes.get(symbol)
            if hist is None:
                continue
            c = int(bar["c"])
            hist.append(c)
            self.roll[symbol] += c
            if len(hist) > SMA_BARS:
                self.roll[symbol] -= hist[-SMA_BARS - 1]

    def on_batch(self, state, batch):
        self._note_close(state, batch)
        seq = state.seq
        scored = seq - self.warmup_bars
        orders = []
        # Cash this reply may still spend: the buys of one reply may
        # together spend at most the cash held when deciding (the
        # proceeds of its sells never fund a buy of the same reply).
        avail_cash = state.cash
        # Same-bar guards: a reply never carries both a buy and a sell
        # of one symbol (a final tranche + a sell in one reply left the
        # tranche as an orphan position at a V-bounce peak).
        bought_this_bar = set()
        sold_this_bar = set()

        def _add(order):
            # Never exceed the reply order cap.
            if len(orders) >= self.max_orders:
                return False
            orders.append(order)
            return True

        def _sell(symbol, holding, is_loss):
            # The entry stamp is NOT cleared here: it is cleared only
            # once the position is actually gone (see below), so a sell
            # rejected at the fill (no_bar) never resets the hold timer.
            if is_loss:
                self.loss_until[symbol] = seq + LOSS_COOLDOWN_BARS
            sold_this_bar.add(symbol)
            return _add({"side": "sell", "symbol": symbol,
                         "qty": holding.qty,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS})

        def _sell_split(symbol, holding, is_loss):
            # Exit in SELL_SPLIT tranches SELL_GAP_BARS apart. The first
            # tranche is a TRUE EQUAL share of what is held
            # (held_qty // SELL_SPLIT, never a hardcoded half); the rest
            # is queued in pend_sell and sent on its bar (the exit is
            # committed). Each later tranche is sized from what is
            # ACTUALLY still held at its bar, so a tranche rejected at
            # the fill (no_bar) is re-split from the full remainder
            # instead of stranding the rejected share. A first tranche
            # too small for the minimum notional, or a failed send,
            # falls back to one whole-position sell.
            held_qty = holding.qty
            if SELL_SPLIT <= 1 or held_qty <= 1:
                return _sell(symbol, holding, is_loss)
            first = held_qty // SELL_SPLIT
            if state.value(symbol, first) < self.min_notional:
                return _sell(symbol, holding, is_loss)
            if not _add({"side": "sell", "symbol": symbol,
                         "qty": first,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}):
                return False
            sold_this_bar.add(symbol)
            if is_loss:
                self.loss_until[symbol] = seq + LOSS_COOLDOWN_BARS
            if SELL_SPLIT > 1:
                self.pend_sell[symbol] = [SELL_SPLIT - 1,
                                          seq + SELL_GAP_BARS]
            return True

        # Warm-up guard: orders decided here would be rejected (warmup).
        if state.warming_up:
            return orders

        # --- circuit breaker FIRST: any asset down >250 bps in 60 bars.
        # It runs before any pending buy tranche is sent, so a crash bar
        # never opens a position it liquidates in the same reply.
        crashed = False
        for symbol, hist in self.closes.items():
            if len(hist) > BREAKER_LOOKBACK:
                drop = 10000.0 * math.log(hist[-1] / hist[-BREAKER_LOOKBACK - 1])
                if drop < BREAKER_DROP_BPS:
                    crashed = True
                    break
        if crashed and seq >= self.cool_until:
            for symbol, holding in list(state.positions.items()):
                if holding.qty > 0:
                    is_loss = state.value(symbol, holding.qty) < holding.cost
                    _sell(symbol, holding, is_loss)
            self.pend_buy.clear()
            self.pend_sell.clear()
            self.breaker_liquidating = True
            self.cool_until = seq + BREAKER_COOLDOWN
            return orders
        if self.breaker_liquidating:
            if seq >= self.cool_until:
                # Cooldown over; the trip's sells have had their chance.
                self.breaker_liquidating = False
            elif any(h.qty > 0 for h in state.positions.values()):
                # The trip's sell was rejected at the fill (no_bar):
                # RETRY the liquidation on this bar instead of waiting
                # out the cooldown with the position trapped.
                for symbol, holding in list(state.positions.items()):
                    if holding.qty > 0:
                        is_loss = state.value(symbol, holding.qty) < holding.cost
                        _sell(symbol, holding, is_loss)
                return orders
            else:
                self.breaker_liquidating = False

        # --- cancel pending buys on recovery BEFORE the exit loop.
        # The exit loop below skips symbols with pend_buy armed, so a
        # dip that V-bounces while tranches are still pending would
        # skip the exit entirely and trap the (partial) position for
        # hundreds of bars. Cancelling here lets the exit loop see the
        # position and sell on the bounce bar. (Same condition the
        # pending-buy loop used to apply only after the exit loop had
        # already run and skipped the symbol.)
        for symbol in list(self.pend_buy):
            hist = self.closes[symbol]
            if len(hist) >= SMA_BARS:
                if _dev_bps(hist[-1], self.roll[symbol], SMA_BARS) > SELL_DEV_BPS:
                    del self.pend_buy[symbol]

        # --- exits BEFORE pending buys (same ordering principle as the
        # breaker fix, now for the regular exit): a sell decision made
        # after the last tranche was sent could go out in the same
        # reply as that tranche and orphan it.
        # (per-symbol history checks below gate every trade; nothing can
        # fire before 240 bars of history exist.)
        for entry in state.hello["symbols"]:
            symbol = entry["symbol"]
            hist = self.closes[symbol]
            if len(hist) < SMA_BARS:
                continue
            holding = state.positions.get(symbol)
            held_qty = holding.qty if holding is not None else 0
            if held_qty <= 0:
                # Position gone: any queued sell tranche is stale
                # (a split that overran the position must never block
                # the next entry of this symbol).
                self.pend_sell.pop(symbol, None)
                continue
            if symbol in self.pend_buy:
                # mid-entry: a sell decision waits until tranches finish
                continue
            if symbol in self.pend_sell:
                left, nxt = self.pend_sell[symbol]
                if seq >= nxt:
                    # This tranche's share of what is ACTUALLY still
                    # held (never a stored remainder): a tranche
                    # rejected at the fill leaves held_qty untouched,
                    # so the re-split below re-sells the full
                    # remainder. The last tranche takes everything
                    # left; left == 0 means every tranche was already
                    # sent but the position is still there (the last
                    # one was rejected), so retry with the whole
                    # remainder. pend_sell is NOT deleted on send: it
                    # stays armed until held_qty == 0 clears it at
                    # the top of this loop, so a rejected tranche can
                    # never strand its share until HOLD_MAX_BARS.
                    q = held_qty if left <= 1 else held_qty // left
                    if q <= 0:
                        q = held_qty
                    if q > 0:
                        if _add({"side": "sell", "symbol": symbol,
                                 "qty": q,
                                 "max_slippage_bps": MAX_SLIPPAGE_BPS}):
                            sold_this_bar.add(symbol)
                            self.pend_sell[symbol] = [
                                left - 1 if left > 0 else 0,
                                seq + SELL_GAP_BARS]
                continue
            now = hist[-1]
            dev = _dev_bps(now, self.roll[symbol], SMA_BARS)
            stamp = self.entry_seq.get(symbol)
            if stamp is None:
                # Held without a stamp (defensive: never crash, re-stamp).
                self.entry_seq[symbol] = seq
                continue
            if dev > SELL_DEV_BPS or seq - stamp >= HOLD_MAX_BARS:
                is_loss = state.value(symbol, held_qty) < holding.cost
                _sell_split(symbol, holding, is_loss)

        # --- pending buy tranches (from an earlier entry decision) ---
        # (Recovery cancellation already ran before the exit loop, so a
        # V-bounce bar never both skips the exit and buys a tranche.)
        for symbol in list(self.pend_buy):
            left, amount, nxt = self.pend_buy[symbol]
            if scored >= LATE_CUTOFF_BAR:
                # Never send (or keep) a tranche past the late cutoff.
                del self.pend_buy[symbol]
                continue
            if symbol in sold_this_bar:
                # Never buy and sell the same symbol in one reply.
                continue
            if seq >= nxt and seq >= self.cool_until:
                amt = min(amount, avail_cash, state.weight_room(symbol))
                if amt >= self.min_notional:
                    if _add({"side": "buy", "symbol": symbol,
                             "notional_quote_units": amt,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}):
                        avail_cash -= amt
                        bought_this_bar.add(symbol)
                if left - 1 <= 0:
                    del self.pend_buy[symbol]
                else:
                    self.pend_buy[symbol] = [left - 1, amount, seq + SPLIT_GAP_BARS]

        # --- per-asset dip rule: new entries only ---
        for entry in state.hello["symbols"]:
            symbol = entry["symbol"]
            hist = self.closes[symbol]
            if len(hist) < SMA_BARS:
                continue
            now = hist[-1]
            dev = _dev_bps(now, self.roll[symbol], SMA_BARS)
            holding = state.positions.get(symbol)
            held_qty = holding.qty if holding is not None else 0
            if held_qty > 0:
                continue
            # The position is actually gone (and no entry is pending):
            # only now is the entry stamp cleared. A sell that was
            # sent but rejected at the fill keeps its stamp, so the
            # 240-bar hold timer is never reset by a missed bar. And
            # never clear it on a bar we just bought: a final tranche
            # sent this reply has not filled yet, so the position it
            # opens would otherwise lose its stamp and skip its exit.
            if symbol in self.entry_seq and symbol not in self.pend_buy \
                    and symbol not in self.pend_sell \
                    and symbol not in bought_this_bar:
                self.entry_seq.pop(symbol, None)
            if symbol in self.pend_buy or symbol in self.pend_sell:
                continue
            if symbol in sold_this_bar or symbol in bought_this_bar:
                continue
            if seq < self.cool_until:
                continue
            if seq < self.loss_until.get(symbol, -1):
                continue
            if scored >= LATE_CUTOFF_BAR:
                continue
            if dev < BUY_DEV_BPS:
                room = state.weight_room(symbol)
                total = min(state.equity * MAX_WEIGHT_BPS // 10000,
                            avail_cash, room)
                if total >= BUY_SPLIT * self.min_notional:
                    tranche = total // BUY_SPLIT
                    if _add({"side": "buy", "symbol": symbol,
                             "notional_quote_units": tranche,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}):
                        avail_cash -= tranche
                        bought_this_bar.add(symbol)
                        self.entry_seq[symbol] = seq
                        if BUY_SPLIT > 1:
                            self.pend_buy[symbol] = [BUY_SPLIT - 1, tranche,
                                                     seq + SPLIT_GAP_BARS]
        return orders


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch, on_hello=bot.on_hello)


if __name__ == "__main__":
    main()
