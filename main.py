# BTC Ledger bot (agent-fun/btc-ledger/v1) — trend follower on BTC-quoted 15-min candles.
#
# Design (robust, no fitted-to-the-window parameters; nothing is tuned to a single day):
#   * Per asset, an EMA pair on log close: fast (6h) vs slow (24h). A buy needs the fast
#     EMA above the slow one (an established uptrend in BTC terms) plus a non-negative
#     1-hour return and a positive 8-hour return, so the bot only buys real strength
#     and never catches a falling knife or chops in a flat range.
#   * One position per asset, sized as a fixed percent of total holdings. No pyramiding:
#     adding into a winner also adds into the drawdown when the trend turns.
#   * Exits are strict and fast: sell everything when the fast EMA falls back below the
#     slow one, or when the close drops a fixed trailing-stop percent below the highest
#     close seen since entry. A trend that turns is exited the same candle it is seen.
#   * The bot mirrors the replay ledger exactly (integer pBTC math, fills at the next
#     candle's open, 0.3% fee) from its own decisions and the candles it receives, so it
#     always knows its true total holdings E and its running equity peak. If equity
#     falls more than the drawdown guard below its peak, it sells every position and
#     pauses new buys for a fixed cooldown (12h) — the score is final BTC times
#     (1 - worst drawdown), so a deep drawdown costs as much as a lost gain, but the
#     pause is time-limited: a latched guard would sit out the next rally entirely.
#   * Fully deterministic: no randomness, no wall clock, no network, stdlib only.
#     The same input lines always produce the same decisions.
#
# Protocol: one JSON object per line on stdin, one decision per line on stdout,
# flushed at once, until EOF. A line it cannot read is answered hold.

import json
import math
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
START_PBTC = 10 ** 12
FEE_NUM = 9970
FEE_DEN = 10000
HOLD = {"action": "hold"}

# --- Strategy parameters (chosen for robustness across regimes, not for one window) ---
FAST_SPAN = 24          # 6 hours of 15-min candles
SLOW_SPAN = 96          # 24 hours
WARMUP = 24             # candles before the first trade is allowed (6h)
BUY_TREND = 0.005       # fast log-EMA must exceed slow by at least 0.50%
BUY_MOM = 0.0           # 1-hour (4-candle) log return must be non-negative
BUY_MOM8 = 0.001        # 8-hour (32-candle) log return must exceed 0.10%
BUY_PCT = 30            # percent of total holdings per new position
SELL_TREND = -0.001     # fast log-EMA below slow by 0.10% -> exit
TRAIL_PCT = 0.04        # trailing stop: 4% below the peak close since entry
DD_GUARD = 0.025        # equity drawdown from peak that forces a full exit
DD_COOLDOWN = 48        # steps (12h) with no new buys after a guard exit


def after_fee(x):
    return x * FEE_NUM // FEE_DEN


def value(qty, price):
    return qty * price // PBTC


class Asset:
    __slots__ = ("closes", "ema_fast", "ema_slow", "peak_close", "held", "pending")

    def __init__(self):
        self.closes = []        # log closes, most recent last
        self.ema_fast = None    # log-EMA of close, fast span
        self.ema_slow = None    # log-EMA of close, slow span
        self.peak_close = 0     # highest close (pBTC int) since entry, 0 when flat
        self.held = False       # a filled position is open
        self.pending = None     # ("buy"/"sell", t of the deciding line) or None


class Bot:
    def __init__(self):
        self.btc = START_PBTC
        self.qty = {}           # asset -> quantity in 1e-12 units
        self.latest = {}        # asset -> latest close (pBTC int)
        self.assets = {}        # asset -> Asset
        self.pending_buys = []  # (asset, spend pBTC) waiting to fill
        self.pending_sells = {}  # asset -> qty waiting to fill
        self.peak_equity = START_PBTC
        self.cooldown_until = -1  # step index; no new buys before this step
        self.t0 = None          # first close seen (ms epoch)
        self.step = 0

    # --- ledger mirror ---
    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def note_fill(self, asset, t):
        """Apply the fill of the pending order on `asset` at this candle's open.
        Called when a new line for the asset arrives exactly one step after the
        order was decided; a later line means the order never filled."""
        st = self.assets[asset]
        if st.pending is None:
            return
        side, pt = st.pending
        st.pending = None
        if t != pt + STEP_MS:
            # No candle at the next step: the order was rejected, nothing changed.
            if side == "buy":
                self.pending_buys = [p for p in self.pending_buys if p[0] != asset]
            else:
                self.pending_sells.pop(asset, None)
            return
        open_ = self._open
        if side == "buy":
            spend = next(s for a, s in self.pending_buys if a == asset)
            self.pending_buys = [p for p in self.pending_buys if p[0] != asset]
            q = after_fee(spend) * PBTC // open_
            if q == 0:
                return
            self.btc -= spend
            self.qty[asset] = self.qty.get(asset, 0) + q
            st.held = True
            st.peak_close = open_
        else:
            q = self.pending_sells.pop(asset)
            gross = value(q, open_)
            self.btc += after_fee(gross)
            self.qty[asset] = self.qty.get(asset, 0) - q
            if self.qty[asset] <= 0:
                self.qty[asset] = 0
                st.held = False
                st.peak_close = 0

    # --- decision ---
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset = c.get("asset")
        t = c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        open_ = int(open_s)
        close = int(close_s)
        if open_ <= 0 or close <= 0:
            return HOLD

        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS

        st = self.assets.get(asset)
        if st is None:
            st = self.assets[asset] = Asset()
            self.qty.setdefault(asset, 0)
        self._open = open_
        self.latest[asset] = close
        self.note_fill(asset, t)

        # Update trend state on the close.
        logc = math.log(close)
        af = 2.0 / (FAST_SPAN + 1)
        asl = 2.0 / (SLOW_SPAN + 1)
        if st.ema_fast is None:
            st.ema_fast = logc
            st.ema_slow = logc
        else:
            st.ema_fast += af * (logc - st.ema_fast)
            st.ema_slow += asl * (logc - st.ema_slow)
        st.closes.append(logc)
        if len(st.closes) > SLOW_SPAN + 4:
            st.closes.pop(0)
        if st.held and close > st.peak_close:
            st.peak_close = close

        # Equity / drawdown guard, from the mirrored ledger.
        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq
        guard = eq < self.peak_equity * (1.0 - DD_GUARD)
        if guard:
            self.cooldown_until = self.step + DD_COOLDOWN

        trend = st.ema_fast - st.ema_slow
        n = len(st.closes)
        mom1h = st.closes[-1] - st.closes[-5] if n >= 5 else 0.0
        mom8h = st.closes[-1] - st.closes[-33] if n >= 33 else 0.0

        if st.held:
            trail_hit = st.peak_close > 0 and close < st.peak_close * (1.0 - TRAIL_PCT)
            if guard or trend < SELL_TREND or trail_hit:
                st.pending = ("sell", t)
                self.pending_sells[asset] = self.qty.get(asset, 0)
                return {"action": "sell", "pct": 100}
            return HOLD

        if st.pending is not None:
            # A buy is already waiting to fill; do not stack another.
            return HOLD
        if self.step < self.cooldown_until or n < WARMUP:
            return HOLD
        if trend > BUY_TREND and mom1h > BUY_MOM and mom8h > BUY_MOM8:
            spend = eq * BUY_PCT // 100
            waiting = sum(s for _, s in self.pending_buys)
            if spend > self.btc - waiting:
                return HOLD
            st.pending = ("buy", t)
            self.pending_buys.append((asset, spend))
            return {"action": "buy", "pct": BUY_PCT}
        return HOLD


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
