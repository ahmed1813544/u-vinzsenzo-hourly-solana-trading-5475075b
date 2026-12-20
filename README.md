# Hourly Solana Trading Bot

[![make.fun bounty](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/ahmed1813544/u-vinzsenzo-hourly-solana-trading-5475075b/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/ahmed1813544/u-vinzsenzo-hourly-solana-trading-5475075b/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b)

A long-only hourly trading bot for the [Hourly Solana Trading Bot Sprint](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b) on make.fun. It trades $10,000 of paper money across seven Solana assets (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF) on hourly bars, speaking the `agent-fun/bars-replay/v1` line protocol on stdin/stdout.

## Strategy

Two entry modes, both decided on a bar's close and filled at the next bar's open:

1. **Oversold bounce** — RSI(14) below 30 while the close sits under the lower Bollinger band (20 typical prices, 2 sigma). A stretched wash-out tends to snap back within a few hours.
2. **Uptrend pullback** — the close is above its 24-bar EMA but RSI(14) has dipped under 55 after a small 6-bar pullback (worse than −0.5%). Buys the dip inside a rising trend instead of chasing the top.

Exits (whole position, checked every bar): RSI(14) above 65, the position worth 5% over its cost, worth 2.5% under its cost, or held for 24 bars. Each buy risks 20% of equity, capped by the harness weight cap and the cash on hand. Slippage is capped at 100 bps so a fill far past the close is refused and retried on the next bar while the signal still holds.

The seven symbols move as one market factor (hourly correlations 0.6–1.0 on the dev window), so the edge is timing the factor, not picking a winner. The bot stays mostly in cash in a falling market and only steps in on stretched oversold prints or trend pullbacks.

## Layout

- `main.py` — the bot (Python 3.13, standard library only).
- `vendor/makefun_bars.py` — the kit's protocol shim, vendored unchanged.
- `LICENSE` — MIT.

## Run

```sh
python3 -P -s main.py
```

The bot reads `agent-fun/bars-replay/v1` messages on stdin and writes one reply per batch on stdout. It is fully deterministic: every decision is a pure function of the bars seen so far — no clock, no environment, no randomness.

## Dev-window result

Graded with the kit's local grader (`node cli/makefun.mjs grade-local --kit . --bot . --driver process`):

| Metric | Value |
| --- | --- |
| Net PnL | −$92.70 |
| Return | −0.93% |
| Trades | 33 |
| Max drawdown | 4.47% |

For comparison on the same dev window, buy-and-hold scores −$869.34 (−8.69%) and the best shipped baseline (macd-cci) scores −$20.22 (−0.20%).
