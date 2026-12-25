"""Pump.fun 6H Paper Sprint bot.

Final strategy: buy each new coin once at 0.02 SOL when the size cap
allows at least 0.01 SOL (the round-trip minimum bar), then sell the
whole position at +60%, -45%, or after 120 batches, whichever first,
so round trips complete instead of holding to flatten. Small fixed
stakes keep drawdown bounded. Deterministic, sorted sells.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

STAKE = makefun_bot.LAMPORTS_PER_SOL // 50          # 0.02 SOL per coin
MIN_CAP = makefun_bot.LAMPORTS_PER_SOL // 100       # need cap >= 0.01 SOL
SLIPPAGE = 10_000

candidates = set()
bought_at = {}   # mint -> seq when buy was decided
entry_price = {}  # mint -> virtual quote/token at buy decision


def price(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    orders = []
    limit = caps["max_orders_per_batch"]

    # Sells first: free slots and complete round trips.
    for mint, holding in sorted(state.positions.items()):
        if len(orders) >= limit:
            break
        curve = state.curves.get(mint)
        if curve is None or curve.complete or holding.token_amount <= 0:
            continue
        now = price(curve)
        start = entry_price.get(mint)
        age = state.seq - bought_at.get(mint, state.seq)
        take_profit = start is not None and now is not None and now >= start * 1.6
        stop_loss = start is not None and now is not None and now <= start * 0.55
        if take_profit or stop_loss or age >= 120:
            orders.append({
                "side": "sell", "mint": mint,
                "token_amount": holding.token_amount,
                "max_slippage_bps": SLIPPAGE,
            })
            bought_at.pop(mint, None)
            entry_price.pop(mint, None)
            slots += 1

    # Buys: each new coin once, small fixed stake.
    for e in batch["events"]:
        mint = e["mint"]
        if e["event"] == "CreateEvent":
            candidates.add(mint)
        if mint not in candidates or mint in bought_at:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            candidates.discard(mint)
            continue
        cap = state.max_buy_lamports(mint)
        if cap < MIN_CAP:
            continue
        candidates.discard(mint)
        amount = min(cap, STAKE)
        if len(orders) >= limit or slots <= 0 or free < amount + tx:
            continue
        orders.append({
            "side": "buy", "mint": mint, "quote_lamports": amount,
            "max_slippage_bps": SLIPPAGE,
        })
        bought_at[mint] = state.seq
        p = price(curve)
        if p is not None:
            entry_price[mint] = p
        free -= amount + tx
        slots -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
