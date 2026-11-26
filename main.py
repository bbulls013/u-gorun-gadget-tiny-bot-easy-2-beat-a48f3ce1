# Tiny paper-trading bot for hourly Solana bars (agent-fun/bars-replay/v1).
#
# Strategy, in plain words:
#   - For every symbol keep its hourly closes and an 8-bar momentum
#     reading (latest close against the close 8 bars back).
#   - From bar 8 on, buy the strongest-momentum symbols once each:
#     the top five by momentum, skipping any whose momentum is under
#     -1%. One equal slice of equity per symbol, at most five held.
#     Buying strength once and holding it beats chasing every wiggle:
#     each round trip pays fees, slippage and pool impact.
#   - Sell a position only on disaster protection: the price 12% under
#     the best close since entry (trailing stop), or the position 10%
#     under its cost (hard stop). Winners ride to the end of the window.
#   - Fallback pace rule: the contest needs at least 8 filled trades, and
#     the bot cannot see how many bars remain, so it keeps pace by bar
#     number. If it is behind pace it takes the best trade available:
#     sell the weakest held symbol, else buy the strongest-momentum
#     symbol it does not hold, in a smaller slice.
#
# The wire is spoken directly: one JSON line in, one JSON line out.
# A hello line opens the run, each batch line carries the new bar of
# every symbol plus the account, and the reply to a batch carries the
# orders decided on that bar. Orders fill at the next bar's open.
# Nothing here reads the clock, the environment, or any random source,
# so two runs over the same bars answer byte for byte alike.

import json
import sys

ENTRY_BAR = 8
MOM_BARS = 8
MOM_FLOOR = -0.01
TRAIL_PCT = 12
STOP_PCT = 10
MAX_SLIP_BPS = 150
CASH_RESERVE_PCT = 5
SLICE_DIV = 7
MAX_POSITIONS = 5


class SymbolState:
    """Closes seen for one symbol, its momentum, and its entry bookkeeping."""

    def __init__(self):
        self.closes = []
        self.peak_close = None
        self.last_sell_seq = -10 ** 9

    def push(self, close):
        self.closes.append(close)
        if self.peak_close is None or close > self.peak_close:
            self.peak_close = close

    def momentum(self):
        if len(self.closes) <= MOM_BARS:
            return None
        base = self.closes[-1 - MOM_BARS]
        if base <= 0:
            return None
        return (self.closes[-1] - base) / base


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.scales = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.caps = hello["caps"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.warmup = hello.get("warmup_bars", 0)
        self.state = {sym: SymbolState() for sym in self.symbols}
        self.orders_sent = 0
        self.next_id = 1
        self.prev_held = set()
        self.bought_once = set()

    def _value(self, symbol, qty, price):
        s = self.scales[symbol]
        return qty * price * 10 ** self.quote_scale // 10 ** (s["qty_scale"] + s["price_scale"])

    def _client_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    def _pace_target(self, seq):
        # Filled-trade pace by bar number: 5 by bar 20, 8 by bar 40, 10 by bar 60.
        # The contest floor is 8 filled trades; pacing to 10 leaves room
        # for an order the market refuses.
        if seq >= 60:
            return 10
        if seq >= 40:
            return 8
        if seq >= 20:
            return 5
        return 0

    def on_batch(self, batch):
        seq = batch["seq"]
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        held = {}
        for p in account["positions"]:
            held[p["symbol"]] = (int(p["qty"]), int(p["cost_quote_units"]))
        fresh = set()
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.state:
                self.state[sym].push(int(bar["c"]))
                fresh.add(sym)
        # A position that just appeared was filled at this bar's open:
        # restart its trailing-stop peak from the latest close.
        for sym in held:
            if sym not in self.prev_held and self.state[sym].closes:
                self.state[sym].peak_close = self.state[sym].closes[-1]
        self.prev_held = set(held)
        if seq < self.warmup:
            return []
        max_orders = self.caps["max_orders_per_bar"]
        max_open = self.caps["max_open_positions"]
        weight_cap = self.caps["max_weight_bps"] * equity // 10000
        orders = []
        # Exits first, in universe order.
        for sym in self.symbols:
            if sym not in held or sym not in fresh or len(orders) >= max_orders:
                continue
            qty, cost = held[sym]
            st = self.state[sym]
            close = st.closes[-1]
            value = self._value(sym, qty, close)
            trailed = st.peak_close is not None and close * 100 <= st.peak_close * (100 - TRAIL_PCT)
            stopped = value * 100 <= cost * (100 - STOP_PCT)
            if trailed or stopped:
                orders.append({"side": "sell", "client_id": self._client_id(),
                               "symbol": sym, "qty": str(qty), "max_slippage_bps": MAX_SLIP_BPS})
                st.last_sell_seq = seq
                st.peak_close = close
        # Entries next: from ENTRY_BAR on, buy the top-momentum symbols
        # once each, strongest first.
        spendable = cash - equity * CASH_RESERVE_PCT // 100
        slice_full = equity // SLICE_DIV
        candidates = []
        if seq >= ENTRY_BAR:
            for sym in self.symbols:
                if sym in held or sym not in fresh or sym in self.bought_once:
                    continue
                mom = self.state[sym].momentum()
                if mom is not None and mom > MOM_FLOOR:
                    candidates.append((-mom, sym))
            candidates.sort()
            candidates = candidates[:MAX_POSITIONS]
        room = min(max_open, MAX_POSITIONS) - len(held)
        for _neg_mom, sym in candidates:
            if room <= 0 or len(orders) >= max_orders or spendable < self.min_notional:
                break
            amount = min(slice_full, weight_cap, spendable)
            if amount < self.min_notional:
                break
            orders.append({"side": "buy", "client_id": self._client_id(), "symbol": sym,
                           "notional_quote_units": str(amount), "max_slippage_bps": MAX_SLIP_BPS})
            self.bought_once.add(sym)
            spendable -= amount
            room -= 1
        # Fallback pace rule: never drift toward the end short of trades.
        if not orders and self.orders_sent < self._pace_target(seq) and len(orders) < max_orders:
            fallback = self._fallback_order(seq, held, fresh, cash, equity, weight_cap)
            if fallback is not None:
                orders.append(fallback)
        self.orders_sent += len(orders)
        return orders

    def _fallback_order(self, seq, held, fresh, cash, equity, weight_cap):
        # Prefer selling the weakest held symbol; else buy the strongest
        # momentum symbol not held, in a half slice.
        weakest = None
        for sym in self.symbols:
            if sym in held and sym in fresh:
                mom = self.state[sym].momentum()
                key = (mom if mom is not None else 0.0, sym)
                if weakest is None or key < weakest:
                    weakest = key
        if weakest is not None:
            sym = weakest[1]
            qty, _cost = held[sym]
            self.state[sym].last_sell_seq = seq
            return {"side": "sell", "client_id": self._client_id(), "symbol": sym,
                    "qty": str(qty), "max_slippage_bps": MAX_SLIP_BPS}
        strongest = None
        for sym in self.symbols:
            if sym not in held and sym in fresh and self.state[sym].closes:
                mom = self.state[sym].momentum()
                key = (-(mom if mom is not None else 0.0), sym)
                if strongest is None or key < strongest:
                    strongest = key
        if strongest is None:
            return None
        amount = min(equity // 14, weight_cap, cash)
        if amount < self.min_notional:
            return None
        return {"side": "buy", "client_id": self._client_id(), "symbol": strongest[1],
                "notional_quote_units": str(amount), "max_slippage_bps": MAX_SLIP_BPS}


def main():
    bot = None
    out = sys.stdout
    for raw in sys.stdin.buffer:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line.decode("utf-8"))
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            reply = {"type": "reply", "seq": msg["seq"], "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":"), ensure_ascii=False) + "\n")
            out.flush()
        elif kind == "done":
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
