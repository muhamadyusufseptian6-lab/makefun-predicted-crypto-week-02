# Strategy notes — Petir Current Lock

## Why this shape

MPPM at gamma = 10 is approximately `365 * (mu_day - 5 * sigma_day^2)`,
so variance is taxed hard and one deep-red day costs more than several
green days earn. Two consequences drive the design:

1. **Shape the daily distribution, not just the signal.** A daily lock
   (bank +0.8%, stop -0.4%, then flat for the rest of the UTC day)
   truncates both tails asymmetrically. In backtest on the venue's
   ten perpetuals, removing the lock entirely turned +2.6% into
   -57.5%.
2. **Moderate gross, diversified names.** The live leaderboard's first
   hours were dominated by concentrated single-name momentum (mostly
   ZEC) at high gross — that wins the first partial split and then has
   to survive seven more. A 1.8x gross basket across up to 5 names,
   capped at 0.60x per name, keeps a single crash hour survivable.

## Signal

- Universe: the ten Hyperliquid perpetuals the venue actually lists
  (AAVE, BTC, DOGE, ETH, HYPE, NEAR, SOL, UNI, XRP, ZEC; verified via
  `GET /v1/instruments`), traded as `<BASE>-PERP.HYPERLIQUID`,
  `asset_class: "crypto"`. A wider first draft was refused
  `unknown_symbol` for names like BCH/LTC and was cut to this list.
- Score: `0.4*t(6h) + 0.4*t(24h) + 0.2*t(72h)` where `t(h)` is the
  h-hour log return divided by hourly vol (72h) times sqrt(h).
- Basket: long top 3 / short bottom 2 with |score| > 0.8,
  inverse-volatility weights, longs 65% of gross when shorts exist.
- Rebalance at most every 12h; retry in 2h if the basket stayed empty;
  after 72h, if fills are still under 10, the threshold loosens to
  0.35 so the minimum-fills gate is not left to chance.
- Execution: market orders chunked to <= 18% of equity, one chunk per
  symbol per 30-minute cycle, deltas under 4% of equity ignored,
  full closes exempt from the chunk cap. Every order tagged
  `mf1.<commit8>.<n>`; the counter is persisted before each POST and an
  ambiguous POST is never blind-retried.

## Backtest (honest, selection-biased)

100 days of hourly Hyperliquid candles ending 29 Dec 2026 (a crash
regime: BTC -39% over the window, hourly moves to -11% on alts),
5 bps fee per unit turnover, funding at 3 bps/day on signed gross,
lock checked hourly (live: every 30 minutes), 98 scored days.

| variant | total | day mu | day sd | worst day | MPPM10 | wk median | wk > par |
|---|---|---|---|---|---|---|---|
| gross 1.8, thr 0.8, rebal 12h, lock +0.8/-0.4 (chosen) | +2.6% | +0.033% | 1.21% | -4.31% | -0.136 | +0.006 | 50% |
| gross 1.5, thr 0.8, rebal 12h, lock +0.8/-0.4 | +3.1% | +0.037% | 1.04% | -3.59% | -0.056 | -0.002 | 49% |
| gross 1.8, thr 0.8, rebal 12h, lock +1.2/-0.6 | +6.8% | +0.077% | 1.40% | -4.31% | -0.060 | -0.161 | 48% |
| gross 1.8, thr 0.8, rebal 12h, lock +1.8/-0.7 | +3.4% | +0.045% | 1.44% | -4.31% | -0.197 | -0.272 | 43% |
| gross 2.1, thr 0.8, rebal 12h, lock +0.8/-0.4 | +4.9% | +0.058% | 1.38% | -5.03% | -0.121 | +0.022 | 50% |
| chosen params, no daily lock | -57.5% | -0.834% | 2.59% | -12.73% | -4.546 | -4.345 | 2% |

Split-half for the +1.8/-0.7 lock variant: first 49 days -1.1%
(MPPM -0.533), last 49 days +4.6% (MPPM +0.141). The chosen cell was
picked from a grid of a few dozen variants, so even its near-par
result is overstated; neighbouring cells are mostly slightly
negative. The robust findings are the lock (huge effect), slower
rebalancing (12h beats 2-6h, fees), and a threshold near 0.8 (0.3
trades noise, 1.3 starves). Worst days gap through the stop in one
crash hour — the lock bounds ordinary days, not jumps. Live chunking
(18% per 30 minutes, and the venue's volume cap partially filling
large orders) also ramps exposure slower than the backtest's instant
fills, which cuts both tails a bit. First live fills paid 4.5 bps
fees, close to the 5 bps assumed.
