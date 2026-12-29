"""Bind this entry's predicted.gg agent by receipt.

Computes the deterministic mf1: nonce for (slug, make.fun account,
agent), places one far-below-touch resting BTC-USD limit buy carrying
it, and writes PREDICTED.json {handle, order, receipt} at the repo
root. The resting order at $1 never fills, so it adds no fill and is
excluded from the tagged-order ratio.

The agent key is read from PREDICTED_PRIVATE_FILE and reaches curl
through a mode-600 config file; it is never printed or put in argv.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys

from bot import curl_json

SLUG = "predicted-crypto-week-02"
API = "https://api.predicted.gg"


def bind_nonce(slug, account_id, agent_id):
    preimage = (f"makefun predicted bind v1\n{slug}\n"
                f"{account_id}\n{agent_id}").encode()
    digest = hashlib.sha256(preimage).digest()
    encoded = base64.b32encode(digest).decode().rstrip("=").lower()
    return "mf1:" + encoded[:40]


def main() -> int:
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "").strip()
    private_path = os.environ.get("PREDICTED_PRIVATE_FILE", "").strip()
    if not account_id or not private_path:
        print("MAKEFUN_ACCOUNT_ID and PREDICTED_PRIVATE_FILE required",
              file=sys.stderr)
        return 2
    with open(private_path) as fh:
        private = json.load(fh)
    nonce = bind_nonce(SLUG, account_id, private["agent_id"])
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    status, body = curl_json(f"{API}/v1/orders", payload,
                             api_key=private["api_key"])
    if status not in (200, 201, 202) or not isinstance(body, dict) \
            or "order" not in body or "receipt" not in body:
        print(f"bind order failed HTTP {status}: {str(body)[:300]}",
              file=sys.stderr)
        return 1
    out = {"handle": private["handle"], "order": body["order"],
           "receipt": body["receipt"]}
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "PREDICTED.json"), "w") as fh:
        json.dump(out, fh, indent=2)
        fh.write("\n")
    print(f"bound @{private['handle']} nonce={nonce} "
          f"order={body['receipt'].get('order_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
