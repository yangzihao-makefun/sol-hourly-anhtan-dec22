#!/usr/bin/env python3
"""Slow tide rider: a patient hourly Solana paper bot.

Only two berths, filled by the strongest 24-bar trend in
the universe, held up to thirty bars. The wide 25% target
and 12% stop let a real trend breathe instead of being
shaken out by one noisy hour; a position whose day-long
trend rolls under zero is sold whatever its age. Equal
equity slices, trimmed by weight cap and pool impact.
Deterministic throughout, ties broken by symbol name.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK = 24
MAX_HOLD = 30
SLOTS = 2
TAKE_PROFIT = 1.25
STOP_LOSS = 0.88
SLIPPAGE_BPS = 120

tide = {}
since = {}


def observe(batch):
    symbols = []
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        window = tide.setdefault(symbol, deque(maxlen=LOOKBACK + 1))
        window.append(int(bar["c"]))
        symbols.append(symbol)
    return symbols


def trend(symbol):
    window = tide.get(symbol)
    if not window or len(window) <= LOOKBACK or window[0] <= 0:
        return None
    return window[-1] / window[0] - 1.0


def on_batch(state, batch):
    symbols = observe(batch)
    if state.warming_up:
        return []
    caps = state.hello["caps"]
    floor = int(state.hello["fees"]["min_notional_quote_units"])
    orders = []
    aboard = set(state.positions)
    for symbol in symbols:
        position = state.positions.get(symbol)
        if position is None:
            continue
        worth = state.value(symbol, position.qty)
        age = state.seq - since.get(symbol, state.seq)
        slope = trend(symbol)
        if (worth >= position.cost * TAKE_PROFIT
                or worth <= position.cost * STOP_LOSS
                or age >= MAX_HOLD
                or (slope is not None and slope < 0)):
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": position.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            aboard.discard(symbol)
            since.pop(symbol, None)
    hopefuls = []
    for symbol in symbols:
        if symbol in aboard:
            continue
        slope = trend(symbol)
        if slope is not None and slope > 0.02:
            hopefuls.append((-slope, symbol))
    hopefuls.sort()
    cash = state.cash
    berths = min(SLOTS, caps["max_open_positions"]) - len(aboard)
    for _slope, symbol in hopefuls:
        if berths <= 0 or len(orders) >= caps["max_orders_per_bar"]:
            break
        ticket = min(state.equity // SLOTS, cash, state.weight_room(symbol))
        if state.impact_bps(symbol, ticket) > 100:
            ticket //= 2
        if ticket < floor:
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": ticket,
                       "max_slippage_bps": SLIPPAGE_BPS})
        since[symbol] = state.seq
        cash -= ticket
        berths -= 1
    return orders[:caps["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)

# Revision pass Dec 22: two-berth concentration re-checked
# against drawdown guardrail; strategy unchanged.
