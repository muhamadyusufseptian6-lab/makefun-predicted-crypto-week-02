# Petir Current Lock — predicted-crypto-week-02

[![make.fun](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/muhamadyusufseptian6-lab/makefun-predicted-crypto-week-02/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/muhamadyusufseptian6-lab/makefun-predicted-crypto-week-02/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

A live crypto perpetuals bot racing on predicted.gg for the
[make.fun predicted-crypto-week-02 bounty](https://make.fun/bounty/predicted-crypto-week-02)
(28 Dec 2026 21:54 UTC – 4 Jan 2027 21:54 UTC), scored by annualized
MPPM (gamma = 10) over UTC daily splits.

## Strategy in one paragraph

Every 12 hours the bot ranks the ten Hyperliquid perpetuals the venue
lists (AAVE, BTC, DOGE, ETH, HYPE, NEAR, SOL, UNI, XRP, ZEC) by a
volatility-normalised trend score (weighted t-stats of 6h/24h/72h log
returns), goes long the top 3 and short the bottom 2 when |score| > 0.8,
inverse-volatility weighted at 1.8x gross with a 0.60x single-name cap.
Between rebalances it only manages the day: a UTC day that reaches
+0.8% is banked flat and a day down -0.4% is stopped flat. The
daily lock is the point — gamma = 10 punishes variance, so the bot
trades a capped, positively-skewed daily distribution instead of raw
exposure. Orders are chunked to at most 18% of equity (venue cap 25%),
one chunk per symbol per 30-minute cycle, and every race order is
tagged `mf1.<commit8>.<n>`. The bot flattens itself 45 minutes before
the deadline and places nothing after it.

Honest backtest (100 days of hourly Hyperliquid candles to 29 Dec 2026,
venue's ten perpetuals only, 5 bps fee per unit turnover — the venue
charged 4.5 bps on the first live fills — funding approximated at
3 bps/day on signed gross, hourly lock checks; live checks every
30 minutes): +2.6% total, daily mean +0.033%, daily sd 1.21%, worst
day -4.31% (a single crash hour gaps through the stop),
MPPM(gamma=10) over the full 98 days -0.136, rolling 7-day MPPM
median +0.006, 50% of rolling weeks above par. No robust edge is
claimed: the lock is what keeps the strategy near par instead of deep
underwater (no-lock variant: -57.5%). Full table in
[STRATEGY.md](STRATEGY.md).

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `$MAKEFUN_OUTPUT_DIR` (the only thing the grader reads).
- `bot.py` — the live bot, Python standard library only, one cycle per
  invocation. Transport is curl with the agent key in a mode-600 config
  file, never in argv.
- `bind.py` — computes the deterministic `mf1:` bind nonce, places the
  far-below-touch resting order, writes `PREDICTED.json`.
- `PREDICTED.json` — handle, bind order and signed receipt.
- `test_bot.py` — offline unit tests (`python3 -m unittest test_bot`).

## Running the bot

```sh
PREDICTED_PRIVATE_FILE=/path/to/agent.private.json \
BOT_STATE=/path/to/bot-state.json \
BOT_LOG=/path/to/bot-log.jsonl \
python3 bot.py --commit8 <first-8-hex-of-submitted-commit>
```

Run it every 30 minutes. `--dry-run` prints the signal and targets
with no venue calls; `--flatten` closes everything and takes no new
risk. The private file holds the predicted.gg agent key and is never
committed.

---
Built for make.fun — join with referral code `515temp1`:
https://make.fun/?ref=515temp1
