"""Petir Current Lock - live crypto perp bot for predicted.gg.

One cycle per invocation (cron every 30 minutes):

  1. Read account equity and open positions from predicted.gg.
  2. Daily lock (UTC day): bank the day and flatten when the day is up
     +0.8% or down -0.4%. A locked day stays flat until the next UTC
     day.
  3. Otherwise, at most every 12 hours, rebuild the basket: rank the
     ten Hyperliquid perpetuals the venue lists by a
     volatility-normalised trend
     score (6h/24h/72h), go long the top 3 and short the bottom 2 when
     |score| > 0.8, inverse-volatility weighted, gross 1.8x equity,
     single name capped at 0.60x equity.
  4. Trade toward the target in chunks of at most 18% of equity per
     order (venue cap is 25%), one chunk per symbol per cycle, every
     order tagged mf1.<commit8>.<n>.

Transport is curl with the agent key in a mode-600 config file, never
in argv and never printed. An order POST is sent exactly once; on an
ambiguous failure the cycle stops and the next cycle re-reads orders
and positions before trading again.

Self-limit: no new risk after 45 minutes before the race deadline
(2027-01-04T21:54:00Z); flatten only from then on, nothing after it.

Environment:
  PREDICTED_PRIVATE_FILE  JSON file (mode 600) holding the agent key
  BOT_STATE               state JSON path (counter, locks, fills)
  BOT_LOG                 append-only JSON-lines log path
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

API = "https://api.predicted.gg"
HL = "https://api.hyperliquid.xyz/info"
# The venue lists exactly these ten Hyperliquid perpetuals
# (GET /v1/instruments, asset_class=crypto); anything else is refused
# unknown_symbol, so the universe is this list and nothing wider.
ASSETS = ["AAVE", "BTC", "DOGE", "ETH", "HYPE", "NEAR", "SOL", "UNI",
          "XRP", "ZEC"]
GROSS = 1.8
NAME_CAP = 0.60          # max |weight| per symbol, fraction of equity
THRESHOLD = 0.8          # min |trend score| to take a name
N_LONG, N_SHORT = 3, 2
REBALANCE_SEC = 12 * 3600
RETRY_EMPTY_SEC = 2 * 3600
CHUNK = 0.18             # max order notional, fraction of equity
MIN_TRADE = 0.04         # ignore target deltas below this weight
MIN_NOTIONAL = 50.0      # USD; flatten orders are exempt
TP_DAY = 0.008           # bank the day at +0.8%
SL_DAY = -0.004          # stop the day at -0.4%
GIVEBACK_PEAK = 0.012    # give-back rule arms at +1.2% peak
GIVEBACK_FRAC = 0.45     # ... and locks after retracing 45% of it
RACE_START = 1798494840  # 2026-12-28T21:54:00Z
RACE_END = 1799099640    # 2027-01-04T21:54:00Z
FLATTEN_BEFORE = 45 * 60


# ---------------------------------------------------------------- curl

def curl_json(url, payload=None, api_key=None, timeout=30):
    """One HTTP call via curl. Returns (status, parsed_json_or_none)."""
    args = ["curl", "-sS", "-m", str(timeout), "-w", "\n%{http_code}",
            "-H", "Accept: application/json",
            "-H", "Content-Type: application/json",
            "-A", "petir-current-lock/1.0"]
    cfg_path = None
    if api_key:
        fd, cfg_path = tempfile.mkstemp(prefix="pred-curl-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(f'header = "Authorization: Bearer {api_key}"\n')
        except BaseException:
            os.close(fd)
            raise
        args += ["-K", cfg_path]
    if payload is not None:
        args += ["-X", "POST", "--data-binary", json.dumps(payload)]
    args.append(url)
    try:
        out = subprocess.run(args, capture_output=True, text=True,
                             timeout=timeout + 10)
    finally:
        if cfg_path:
            try:
                os.unlink(cfg_path)
            except OSError:
                pass
    if out.returncode != 0:
        raise RuntimeError(f"curl failed rc={out.returncode}: "
                           f"{out.stderr.strip()[:200]}")
    body, _, code = out.stdout.rpartition("\n")
    try:
        parsed = json.loads(body) if body.strip() else None
    except json.JSONDecodeError:
        parsed = None
    return int(code or 0), parsed


# ---------------------------------------------------------------- state

def load_state(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {"counter": 0, "fills": 0, "last_rebalance": 0,
                "targets": {}, "day": None, "day_start_equity": None,
                "day_peak": 0.0, "locked": False, "lock_reason": None}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def log_line(path, record):
    record = {"ts": datetime.now(timezone.utc).isoformat(), **record}
    line = json.dumps(record, sort_keys=True)
    print(line, flush=True)
    if path:
        with open(path, "a") as fh:
            fh.write(line + "\n")


# ---------------------------------------------------------------- signal

def trend_score(closes):
    """Vol-normalised trend: weighted t-stats of 6h/24h/72h log returns.

    Returns (score, daily_vol) or None when history is too short.
    """
    if len(closes) < 80 or any(c <= 0 for c in closes[-80:]):
        return None
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 72, len(closes))]
    vol = statistics.pstdev(rets)
    if vol <= 0:
        return None
    score = 0.0
    for hours, weight in ((6, 0.4), (24, 0.4), (72, 0.2)):
        score += weight * sum(rets[-hours:]) / (vol * math.sqrt(hours))
    return score, vol * math.sqrt(24)


def build_targets(scores, gross=GROSS, threshold=THRESHOLD):
    """Long top names / short bottom names, inverse-vol weighted.

    scores: {asset: (score, daily_vol)}. Returns {asset: weight} where
    weight is signed notional as a fraction of equity.
    """
    ranked = sorted(scores, key=lambda a: scores[a][0], reverse=True)
    longs = [a for a in ranked[:N_LONG] if scores[a][0] > threshold]
    shorts = [a for a in ranked[-N_SHORT:] if scores[a][0] < -threshold]
    targets = {}
    long_gross = gross * (0.65 if shorts else 1.0)
    short_gross = gross - long_gross

    def alloc(names, total, sign):
        if not names or total <= 0:
            return
        inv = {a: 1.0 / max(scores[a][1], 0.01) for a in names}
        denom = sum(inv.values())
        for a in names:
            w = min(total * inv[a] / denom, NAME_CAP)
            targets[a] = targets.get(a, 0.0) + sign * w

    alloc(longs, long_gross, 1)
    alloc(shorts, short_gross, -1)
    return {a: w for a, w in targets.items() if abs(w) > 1e-9}


def fetch_marks():
    """Mark prices and size decimals from Hyperliquid (public)."""
    status, meta = None, None
    for attempt in range(4):  # public read: safe to retry, incl. 429
        status, meta = curl_json(HL, {"type": "metaAndAssetCtxs"})
        if status == 200 and isinstance(meta, list):
            break
        time.sleep(5 * (attempt + 1))
    if status != 200 or not isinstance(meta, list):
        raise RuntimeError(f"hyperliquid meta HTTP {status}")
    universe, ctxs = meta[0]["universe"], meta[1]
    marks, sz_dec = {}, {}
    for i, u in enumerate(universe):
        if u["name"] in ASSETS:
            marks[u["name"]] = float(ctxs[i]["markPx"])
            sz_dec[u["name"]] = int(u.get("szDecimals", 4))
    return marks, sz_dec


def fetch_market():
    """Marks, size decimals and hourly closes from Hyperliquid (public)."""
    marks, sz_dec = fetch_marks()
    end = int(time.time() * 1000)
    start = end - 100 * 3600 * 1000
    scores = {}
    for asset in ASSETS:
        if asset not in marks:
            continue
        candles = None
        for attempt in range(3):  # public read: safe to retry
            status, body = curl_json(HL, {
                "type": "candleSnapshot",
                "req": {"coin": asset, "interval": "1h",
                        "startTime": start, "endTime": end}})
            if status == 200 and isinstance(body, list):
                candles = body
                break
            time.sleep(2 * (attempt + 1))
        if candles is None:
            continue
        closes = [float(c["c"]) for c in candles]
        got = trend_score(closes)
        if got:
            scores[asset] = got
    if len(scores) < 8:
        # Never trade a basket ranked on a partial universe; the next
        # 30-minute cycle retries the rebalance.
        raise RuntimeError(f"only {len(scores)} of {len(ASSETS)} "
                           "assets scored; skipping rebalance")
    return marks, sz_dec, scores


# ---------------------------------------------------------------- venue

class Venue:
    def __init__(self, api_key):
        self.key = api_key

    def account(self):
        status, body = curl_json(f"{API}/v1/account", api_key=self.key)
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(f"account HTTP {status}: {str(body)[:200]}")
        return body

    def positions(self):
        status, body = curl_json(f"{API}/v1/positions", api_key=self.key)
        if status != 200:
            raise RuntimeError(f"positions HTTP {status}: {str(body)[:200]}")
        items = body.get("items", []) if isinstance(body, dict) else body
        out = {}
        for p in items or []:
            symbol = p.get("symbol", "")
            if not symbol.endswith("-PERP.HYPERLIQUID"):
                continue
            asset = symbol.split("-PERP")[0]
            qty = float(p.get("qty") or 0)
            mark = float(p.get("mark_price") or 0)
            if qty != 0:
                out[asset] = {"qty": qty, "mark": mark, "symbol": symbol}
        return out

    def filled_race_orders(self):
        """Count filled race orders from the venue (fills land async,
        so the POST response alone undercounts them)."""
        status, body = curl_json(f"{API}/v1/orders?limit=200",
                                 api_key=self.key)
        if status != 200 or not isinstance(body, dict):
            return None
        count = 0
        for order in body.get("items", []):
            cid = order.get("client_order_id", "")
            if cid.startswith("mf1.") and float(
                    order.get("filled_qty") or 0) > 0:
                count += 1
        return count

    def place(self, symbol, side, qty, client_order_id, effect):
        payload = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": qty,
            "time_in_force": "gtc",
            "position_effect": effect,
        }
        return curl_json(f"{API}/v1/orders", payload, api_key=self.key)


def fmt_qty(qty, decimals):
    text = f"{abs(qty):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# ---------------------------------------------------------------- cycle

def lock_reason(day_ret, day_peak):
    if day_ret >= TP_DAY:
        return "bank_profit"
    if day_ret <= SL_DAY:
        return "stop_loss"
    if day_peak >= GIVEBACK_PEAK and day_ret <= day_peak * (1 - GIVEBACK_FRAC):
        return "give_back"
    return None


def run_cycle(args, now=None):
    now = int(time.time()) if now is None else now
    state = load_state(args.state)
    log = lambda rec: log_line(args.log, rec)  # noqa: E731

    if args.dry_run:
        marks, sz_dec, scores = fetch_market()
        targets = build_targets(scores)
        log({"event": "dry_run", "scores":
             {a: round(s[0], 3) for a, s in sorted(scores.items())},
             "targets": {a: round(w, 4) for a, w in targets.items()},
             "marks": {a: marks[a] for a in targets}})
        return 0

    with open(args.private_file) as fh:
        private = json.load(fh)
    venue = Venue(private["api_key"])

    if now >= RACE_END:
        log({"event": "race_over", "fills": state["fills"]})
        return 0

    account = venue.account()
    equity = float(account["equity"])
    positions = venue.positions()
    venue_fills = venue.filled_race_orders()
    if venue_fills is not None:
        state["fills"] = max(state["fills"], venue_fills)
    today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    if state["day"] != today:
        state.update(day=today, day_start_equity=equity, day_peak=0.0,
                     locked=False, lock_reason=None)
    day_ret = equity / state["day_start_equity"] - 1.0
    state["day_peak"] = max(state["day_peak"], day_ret)

    flatten = args.flatten or now >= RACE_END - FLATTEN_BEFORE
    if not state["locked"] and not flatten:
        reason = lock_reason(day_ret, state["day_peak"])
        if reason:
            state["locked"] = True
            state["lock_reason"] = reason
            log({"event": "daily_lock", "reason": reason,
                 "day_ret": round(day_ret, 5), "equity": equity})
    save_state(args.state, state)  # day anchor/lock durable before trading

    if flatten or state["locked"]:
        targets = {}
        marks, sz_dec = fetch_marks()
    elif now - state["last_rebalance"] >= REBALANCE_SEC or (
            not state["targets"]
            and now - state["last_rebalance"] >= RETRY_EMPTY_SEC):
        marks, sz_dec, scores = fetch_market()
        # Fill floor: if the basket never formed, loosen the gate late
        # in the race so the >=10 fills gate is not left to chance.
        threshold = THRESHOLD
        if state["fills"] < 10 and now > RACE_START + 72 * 3600:
            threshold = 0.35
        targets = build_targets(scores, threshold=threshold)
        state["targets"] = targets
        state["last_rebalance"] = now
        log({"event": "rebalance", "threshold": threshold,
             "scores": {a: round(s[0], 3) for a, s in sorted(scores.items())},
             "targets": {a: round(w, 4) for a, w in targets.items()}})
    else:
        targets = state["targets"]
        marks, sz_dec = fetch_marks()

    # Current weights from live positions (venue mark preferred).
    current = {}
    for asset, pos in positions.items():
        mark = pos["mark"] or marks.get(asset, 0)
        if mark > 0 and equity > 0:
            current[asset] = pos["qty"] * mark / equity

    placed = 0
    for asset in sorted(set(targets) | set(current)):
        price = marks.get(asset) or positions.get(asset, {}).get("mark", 0)
        if not price:
            continue
        want_w = targets.get(asset, 0.0)
        have_w = current.get(asset, 0.0)
        delta_w = want_w - have_w
        closing_all = want_w == 0.0 and have_w != 0.0
        if abs(delta_w) < MIN_TRADE and not closing_all:
            continue
        # One chunk per symbol per cycle, capped at CHUNK of equity;
        # a full close is exempt from the chunk cap (reduce-only).
        step_w = delta_w if closing_all else max(
            -CHUNK, min(CHUNK, delta_w))
        qty = abs(step_w) * equity / price
        if closing_all:
            qty_text = fmt_qty(positions[asset]["qty"], 10)
        else:
            if qty * price < MIN_NOTIONAL:
                continue
            qty_text = fmt_qty(qty, sz_dec.get(asset, 4))
            if float(qty_text) <= 0:
                continue
        side = "buy" if delta_w > 0 else "sell"
        pos_qty = positions.get(asset, {}).get("qty", 0.0)
        reducing = pos_qty != 0 and (delta_w > 0) != (pos_qty > 0)
        effect = "close" if reducing else "open"
        state["counter"] += 1
        client_id = f"mf1.{args.commit8}.{state['counter']}"
        save_state(args.state, state)  # counter durable before the POST
        status, body = venue.place(f"{asset}-PERP.HYPERLIQUID", side,
                                   qty_text, client_id, effect)
        order = (body or {}).get("order", {}) if isinstance(body, dict) else {}
        filled = float(order.get("filled_qty") or 0)
        if status in (200, 201, 202) and order:
            if filled > 0:
                state["fills"] += 1
            placed += 1
            log({"event": "order", "asset": asset, "side": side,
                 "qty": qty_text, "client_order_id": client_id,
                 "effect": effect, "status": order.get("status"),
                 "filled_qty": order.get("filled_qty"),
                 "avg_fill_price": order.get("avg_fill_price")})
        else:
            # Never blind-retry an order POST. Record and move on; the
            # next cycle re-reads positions before trading again.
            log({"event": "order_refused", "asset": asset, "side": side,
                 "qty": qty_text, "client_order_id": client_id,
                 "http": status, "body": str(body)[:300]})
        save_state(args.state, state)

    log({"event": "cycle_done", "equity": equity,
         "day_ret": round(day_ret, 5), "locked": state["locked"],
         "lock_reason": state["lock_reason"], "placed": placed,
         "fills_total": state["fills"],
         "positions": {a: round(w, 4) for a, w in current.items()}})
    save_state(args.state, state)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit8", required=True,
                        help="first 8 hex of the frozen submitted commit")
    parser.add_argument("--private-file",
                        default=os.environ.get("PREDICTED_PRIVATE_FILE"))
    parser.add_argument("--state", default=os.environ.get("BOT_STATE",
                                                          "bot-state.json"))
    parser.add_argument("--log", default=os.environ.get("BOT_LOG",
                                                        "bot-log.jsonl"))
    parser.add_argument("--dry-run", action="store_true",
                        help="signal only; no venue calls, no orders")
    parser.add_argument("--flatten", action="store_true",
                        help="close every position, take no new risk")
    args = parser.parse_args(argv)
    if len(args.commit8) != 8 or any(
            c not in "0123456789abcdef" for c in args.commit8):
        parser.error("--commit8 must be 8 lowercase hex characters")
    if not args.dry_run and not args.private_file:
        parser.error("PREDICTED_PRIVATE_FILE or --private-file is required")
    return run_cycle(args)


if __name__ == "__main__":
    raise SystemExit(main())
