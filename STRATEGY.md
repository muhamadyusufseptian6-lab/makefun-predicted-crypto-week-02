# Strategy notes — Petir Current Lock

## Why this shape

MPPM at gamma = 10 is approximately `365 * (mu_day - 5 * sigma_day^2)`,
so variance is taxed hard and one deep-red day costs more than several
green days earn. Two consequences drive the design:

1. **Shape the daily distribution, not just the signal.** A daily lock
   (bank +1.8%, stop -0.7%, give back 45% of a >= +1.2% peak, then flat
   for the rest of the UTC day) truncates both tails asymmetrically.
   In backtest, removing the lock entirely turned +16% into -49%.
2. **Moderate gross, diversified names.** The live leaderboard's first
   hours were dominated by concentrated single-name momentum (mostly
   ZEC) at high gross — that wins the first partial split and then has
   to survive seven more. A 1.8x gross basket across up to 5 names,
   capped at 0.60x per name, keeps a single crash hour survivable.

## Signal

- Universe: 18 liquid Hyperliquid perpetuals (BTC, ETH, SOL, HYPE, ZEC,
  XRP, DOGE, NEAR, LINK, SUI, LTC, AAVE, UNI, TAO, ENA, ADA, BCH, WIF),
  traded as `<BASE>-PERP.HYPERLIQUID`, `asset_class: "crypto"`.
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
| gross 1.8, thr 0.8, rebal 12h, lock +1.8/-0.7 (chosen) | +18.3% | +0.185% | 1.63% | -4.31% | +0.208 | +0.307 | 51% |
| gross 1.8, thr 0.8, rebal 12h, lock +1.2/-0.6 | +16.0% | +0.163% | 1.55% | -4.31% | +0.173 | +0.077 | 51% |
| gross 1.5, thr 0.8, rebal 12h, lock +0.8/-0.4 | +11.8% | +0.121% | 1.14% | -3.59% | +0.207 | +0.163 | 52% |
| gross 2.4, thr 0.8, rebal 12h, lock +1.2/-0.6 | +16.8% | +0.175% | 1.80% | -5.75% | +0.055 | +0.060 | 50% |
| gross 1.8, thr 1.0, rebal 12h, lock +1.2/-0.6 | -1.9% | -0.011% | 1.26% | -4.31% | -0.322 | -0.568 | 32% |
| gross 1.8, thr 0.8, rebal 6h, lock +1.2/-0.6 | +4.5% | +0.059% | 1.69% | -4.31% | -0.275 | -0.689 | 40% |
| chosen params, no daily lock | -49.3% | -0.657% | 2.58% | -9.96% | -3.782 | -4.158 | 17% |

Split-half for the +1.2/-0.6 lock variant: first 49 days +4.9%
(MPPM -0.117), last 49 days +10.6% (MPPM +0.466). The chosen cell was
picked from a grid of a few dozen variants, so its edge is overstated;
neighbouring cells are mostly near zero. The robust findings are the
lock (huge effect), slower rebalancing (12h beats 2-6h, fees), and a
threshold near 0.8 (0.3 trades noise, 1.3 starves). Worst days gap
through the stop in one crash hour — the lock bounds ordinary days,
not jumps. Live chunking (18% per 30 minutes) also ramps exposure
slower than the backtest's instant fills, which cuts both tails a bit.
