"""Hourly Solana mean-reversion bot for the make.fun Hourly Solana Trading Bot Sprint.

Strategy: long-only, two entry modes per symbol, both decided on a bar's close and
filled at the next bar's open (the harness's 1-bar latency).

  1. Oversold bounce: RSI(14) below 30 while the close sits under the lower
     Bollinger band (20 typical prices, 2 sigma). A sharp wash-out that is
     statistically stretched tends to snap back within a few hours.
  2. Uptrend pullback: the close is above its 24-bar EMA (the symbol is in an
     uptrend) but RSI(14) has dipped under 55 after a small 6-bar pullback
     (worse than -0.5%). Buys the dip inside a rising trend instead of
     chasing the top.

Exits (whole position, checked every bar): RSI(14) above 65, the position
worth 5% over its cost, worth 2.5% under its cost, or held for 24 bars.
Each buy risks 20% of equity, capped by the harness weight cap (25%) and
by the cash on hand. Slippage is capped at 100 bps so a fill far past the
close is refused and retried on the next bar while the signal still holds.

Why this shape: the seven symbols move as one market factor (hourly
correlations 0.6-1.0 on the dev window), so the edge is timing the factor,
not picking a winner. The bot stays mostly in cash in a falling market and
only steps in on stretched oversold prints or trend pullbacks, which is
what lets it beat buy-and-hold when the market falls, while the pullback
mode keeps it trading (and participating) when the market rises.

Deterministic: every decision is a pure function of the bars seen so far;
no clock, no environment, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- tunables (picked on the dev window, then checked for robustness on
#     sub-windows and on a sign-flipped copy of the window) ---
RSI_BARS = 14
RSI_OVERSOLD = 30
RSI_PULLBACK = 55
RSI_EXIT = 65
BAND_BARS = 20
BAND_SIGMAS = 2.0
EMA_BARS = 24
PULLBACK_DROP = 0.005        # 6-bar return worse than -0.5%
TAKE_PROFIT = 1.05           # position worth 5% over cost
STOP_LOSS = 0.975            # position worth 2.5% under cost
MAX_HOLD_BARS = 24
STAKE_FRACTION = 0.20        # of equity per buy
MAX_SLIPPAGE_BPS = 100

# Per-symbol price history, oldest first: closes, typical prices, highs, lows.
closes = {}
typical = {}
# The batch seq at which each open position was entered (for the max-hold exit).
entered_at = {}


def _price(state, symbol):
    """Latest close as a float in USDC, or None before the first bar."""
    bar = state.latest.get(symbol)
    if bar is None:
        return None
    scale = state.symbols[symbol]["price_scale"]
    return int(bar["c"]) / (10 ** scale)


def _typical(state, symbol):
    bar = state.latest.get(symbol)
    if bar is None:
        return None
    scale = state.symbols[symbol]["price_scale"]
    return (int(bar["h"]) + int(bar["l"]) + int(bar["c"])) / 3.0 / (10 ** scale)


def _rsi(hist):
    """RSI over the last RSI_BARS closes (simple average of gains/losses)."""
    if len(hist) < RSI_BARS + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(len(hist) - RSI_BARS, len(hist)):
        change = hist[i] - hist[i - 1]
        if change > 0:
            gains += change
        else:
            losses -= change
    if gains == 0.0 and losses == 0.0:
        return 50.0
    if losses == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + gains / losses)


def _bollinger_lower(hist):
    if len(hist) < BAND_BARS:
        return None
    window = hist[-BAND_BARS:]
    mean = sum(window) / BAND_BARS
    var = sum((x - mean) ** 2 for x in window) / BAND_BARS
    return mean - BAND_SIGMAS * (var ** 0.5)


def _ema(hist, n):
    if len(hist) < n:
        return None
    k = 2.0 / (n + 1)
    value = hist[0]
    for price in hist[1:]:
        value = price * k + value * (1.0 - k)
    return value


def _return(hist, n):
    if len(hist) <= n:
        return None
    return hist[-1] / hist[-n - 1] - 1.0


def on_batch(state, batch):
    if state.warming_up:
        return []
    # Record this batch's bars.
    for symbol in state.symbols:
        price = _price(state, symbol)
        tp = _typical(state, symbol)
        if price is None:
            continue
        closes.setdefault(symbol, []).append(price)
        typical.setdefault(symbol, []).append(tp)

    sells = []
    buys = []
    for symbol in state.symbols:
        hist = closes.get(symbol, [])
        if len(hist) < max(RSI_BARS + 1, BAND_BARS, EMA_BARS):
            continue
        price = hist[-1]
        rsi = _rsi(hist)
        held = state.positions.get(symbol)
        if held is not None:
            # Record the entry bar from the first batch the fill is visible
            # on, so a buy the market refused does not start the clock.
            if symbol not in entered_at:
                entered_at[symbol] = state.seq
            value = state.value(symbol, held.qty, int(state.latest[symbol]["c"]))
            age = state.seq - entered_at.get(symbol, state.seq)
            if (
                (rsi is not None and rsi > RSI_EXIT)
                or value >= held.cost * TAKE_PROFIT
                or value <= held.cost * STOP_LOSS
                or age >= MAX_HOLD_BARS
            ):
                sells.append(
                    {"side": "sell", "symbol": symbol, "qty": held.qty,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}
                )
                entered_at.pop(symbol, None)
            continue
        lower = _bollinger_lower(typical[symbol])
        ema = _ema(hist, EMA_BARS)
        ret6 = _return(hist, 6)
        oversold = (
            rsi is not None and lower is not None
            and rsi < RSI_OVERSOLD and price < lower
        )
        pullback = (
            ema is not None and price > ema
            and rsi is not None and rsi < RSI_PULLBACK
            and ret6 is not None and ret6 < -PULLBACK_DROP
        )
        if oversold or pullback:
            buys.append(symbol)

    return sells + _buy_orders(state, buys)


def _buy_orders(state, symbols):
    """Size buys from the cash on hand, split evenly, each capped at 20% of
    equity and at the weight room the caps leave."""
    if not symbols:
        return []
    orders = []
    per_buy = state.cash // len(symbols)
    for symbol in symbols:
        stake = int(state.equity * STAKE_FRACTION)
        room = state.weight_room(symbol)
        amount = min(per_buy, stake, room)
        if amount >= int(state.hello["fees"]["min_notional_quote_units"]):
            orders.append(
                {"side": "buy", "symbol": symbol,
                 "notional_quote_units": amount,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}
            )
    return orders


makefun_bars.run(on_batch)
