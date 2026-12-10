"""Generate the synthetic desk around real bars: accounts, orders, trades, events and planted abuse.

Time is handled as integer "trading seconds" G since the first session open, so sequences and
look-backs never fall into overnight gaps. Everything is drawn from one seeded RNG in a fixed order.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

from src.common import get_conn, load_config, setup_logging

log = setup_logging()
Range = dict[str, float]


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


class Market:
    """Real 1-minute closes on a full per-minute grid (forward-filled), indexed by trading second."""

    def __init__(self, bars: pd.DataFrame, mcfg: dict[str, Any]):
        start = _hm(mcfg["session_start"])
        self.mpd = _hm(mcfg["session_end"]) - start           # minutes per day
        self.spd = self.mpd * 60                               # seconds per day
        days = sorted(pd.to_datetime(bars["ts"]).dt.normalize().unique())
        self.n_days = len(days)
        self.day_open = np.array([d + timedelta(minutes=start) for d in days], dtype="datetime64[s]")
        grid = pd.DatetimeIndex([pd.Timestamp(o) + timedelta(minutes=k) for o in self.day_open for k in range(self.mpd)])
        self.symbols = sorted(bars["symbol"].unique())
        # shortcut: ffill covers missing minutes (IEX bars are sparse); fine for reference prices
        self.close = {s: g.set_index("ts")["close"].reindex(grid).ffill().bfill().to_numpy()
                      for s, g in bars.assign(ts=pd.to_datetime(bars["ts"])).groupby("symbol")}

    @property
    def n_seconds(self) -> int:
        return self.n_days * self.spd

    def price(self, sym: str, g: int) -> float:
        """Bar close of the minute containing trading second g."""
        return float(self.close[sym][g // 60])

    def day_end(self, g: int) -> int:
        """Last trading second of g's session."""
        return (g // self.spd + 1) * self.spd - 1

    def to_ts(self, g: np.ndarray) -> np.ndarray:
        """Trading seconds -> naive exchange timestamps."""
        g = np.asarray(g, dtype=np.int64)
        return self.day_open[g // self.spd] + (g % self.spd).astype("timedelta64[s]")


def make_accounts(dcfg: dict[str, Any], rng: np.random.Generator) -> pd.DataFrame:
    """Traders manage beneficial owners; each owner holds 1..n accounts (same trader, same client type)."""
    traders = [f"TR{i + 1:03d}" for i in range(dcfg["n_traders"])]
    trader_desk = {t: dcfg["desks"][rng.integers(len(dcfg["desks"]))] for t in traders}
    order = rng.permutation(len(traders))  # round-robin so every trader gets at least one owner
    rows = []
    for o in range(dcfg["n_beneficial_owners"]):
        trader = traders[order[o % len(traders)]]
        ctype = dcfg["client_types"][rng.integers(len(dcfg["client_types"]))]
        n_acc = 1 + rng.choice(len(dcfg["accounts_per_owner_probs"]), p=dcfg["accounts_per_owner_probs"])
        for _ in range(n_acc):
            rows.append({"account_id": f"ACC{len(rows) + 1:04d}", "beneficial_owner_id": f"BO{o + 1:03d}",
                         "trader_id": trader, "desk": trader_desk[trader], "client_type": ctype})
    return pd.DataFrame(rows)


def pick_events(m: Market, ecfg: dict[str, Any], rng: np.random.Generator) -> pd.DataFrame:
    """Turn the most abnormal real moves (vs each symbol's own volatility; one per symbol and day,
    top n per day) into fictional announcements."""
    w, skip = ecfg["move_window_minutes"], ecfg["min_minutes_after_open"]
    daily = {s: [m.close[s][d * m.mpd:(d + 1) * m.mpd] for d in range(m.n_days)] for s in m.symbols}
    moves = {s: [c[w:] / c[:-w] - 1 for c in daily[s]] for s in m.symbols}
    vol = {s: float(np.std(np.concatenate(moves[s]))) or 1.0 for s in m.symbols}
    rows = []
    for d in range(m.n_days):
        best = []
        for s in m.symbols:
            r = moves[s][d].copy()
            r[:skip] = 0.0
            k = int(np.argmax(np.abs(r)))
            best.append((abs(r[k]) / vol[s], s, k, r[k]))
        for _, s, k, r in sorted(best, reverse=True)[:ecfg["n_per_day"]]:
            g = d * m.spd + k * 60
            rows.append({"symbol": s, "g": g, "event_type": ecfg["types"][rng.integers(len(ecfg["types"]))],
                         "price_move_pct": round(100 * r, 2)})
    return pd.DataFrame(rows)


class Desk:
    """Accumulates orders, trades and ground truth with temporary integer ids."""

    def __init__(self, cfg: dict[str, Any], m: Market, accounts: pd.DataFrame, rng: np.random.Generator):
        self.cfg, self.m, self.rng, self.acc = cfg, m, rng, accounts
        self.orders: list[tuple] = []   # (g, account, symbol, side, qty, price, status, cancel_g)
        self.trades: list[tuple] = []   # (g, symbol, buy_idx, sell_idx, qty, price)
        self.gt: list[tuple] = []       # (entity_type, idx, abuse_type, case_id)
        n_busy = cfg["hard_negatives"]["busy_innocent_accounts"]
        self.busy = set(map(str, rng.choice(accounts["account_id"], n_busy, replace=False)))
        self.eligible = [a for a in accounts["account_id"] if a not in self.busy]
        elig = accounts[accounts["account_id"].isin(self.eligible)]
        self.multi = [list(g["account_id"]) for _, g in elig.groupby("beneficial_owner_id") if len(g) > 1]
        if not self.multi:
            raise ValueError("No beneficial owner with 2+ accounts: raise desk.accounts_per_owner_probs")
        inst = accounts.loc[accounts["client_type"] == "institutional", "account_id"].tolist()
        self.institutional = inst or self.eligible
        self.info = accounts.set_index("account_id")

    # ---- random helpers ----
    def ri(self, r: Range) -> int:
        return int(self.rng.integers(r["min"], r["max"] + 1))

    def rf(self, r: Range) -> float:
        return float(self.rng.uniform(r["min"], r["max"]))

    def pick(self, seq: list) -> Any:
        return seq[self.rng.integers(len(seq))]

    def side(self) -> str:
        return "buy" if self.rng.random() < 0.5 else "sell"

    def start(self, day: int, room_s: int) -> int:
        """Random trading second on `day` leaving `room_s` seconds before the close."""
        return day * self.m.spd + int(self.rng.integers(0, self.m.spd - room_s))

    def any_day(self) -> int:
        return int(self.rng.integers(self.m.n_days))

    # ---- primitives ----
    def order(self, g: int, acct: str, sym: str, side: str, qty: int, price: float,
              status: str = "filled", cancel_g: int | None = None) -> tuple[str, int]:
        self.orders.append((g, acct, sym, side, qty, round(price, 2), status, cancel_g))
        return ("order", len(self.orders) - 1)

    def trade(self, g: int, sym: str, qty: int, price: float, buy: int | None, sell: int | None) -> tuple[str, int]:
        self.trades.append((g, sym, buy, sell, qty, round(price, 2)))
        return ("trade", len(self.trades) - 1)

    def filled(self, g: int, acct: str, sym: str, side: str, qty: int, price: float, delay: int = 0) -> list[tuple]:
        """Order filled against an external counterparty (one trade, other side NULL)."""
        o = self.order(g, acct, sym, side, qty, price)
        tg = min(g + delay, self.m.day_end(g))
        t = self.trade(tg, sym, qty, price, o[1] if side == "buy" else None, o[1] if side == "sell" else None)
        return [o, t]

    def mark(self, entities: list[tuple], abuse: str, case: str) -> None:
        self.gt += [(kind, idx, abuse, case) for kind, idx in entities]

    def walk(self, g0: int, sym: str, side: str, plan: list[tuple[int, str, int]], move: float) -> list[tuple]:
        """Fill (offset, account, qty) steps with prices walking `move` away from the bar in the trade direction."""
        base, sign, n = self.m.price(sym, g0), (1 if side == "buy" else -1), len(plan)
        ents = []
        for j, (off, acct, qty) in enumerate(sorted(plan)):
            ents += self.filled(g0 + off, acct, sym, side, qty, base * (1 + sign * move * j / max(n - 1, 1)))
        return ents

    # ---- planted abuse ----
    def plant_wash(self, day: int, case: str) -> None:
        p = self.cfg["planted"]["wash_trading"]
        a, c = map(str, self.rng.choice(self.pick(self.multi), 2, replace=False))
        sym, trips = self.pick(self.m.symbols), self.ri(p["round_trips"])
        g = self.start(day, trips * (p["round_trip_spacing_seconds"]["max"] + p["leg_gap_seconds"]["max"]))
        ents = []
        for t in range(trips):
            buyer, seller = (a, c) if t % 2 == 0 else (c, a)
            qty, px = self.ri(self.cfg["desk"]["order_qty"]), self.m.price(sym, g)
            if self.rng.random() < p["cross_probability"]:
                ob, os_ = self.order(g, buyer, sym, "buy", qty, px), self.order(g, seller, sym, "sell", qty, px)
                ents += [ob, os_, self.trade(g, sym, qty, px, ob[1], os_[1])]
                gap = 0
            else:
                gap = self.ri(p["leg_gap_seconds"])
                diff = self.rf(p["price_diff_bps"]) / 1e4 * self.pick([-1, 1])
                ents += self.filled(g, buyer, sym, "buy", qty, px)
                ents += self.filled(g + gap, seller, sym, "sell", qty, px * (1 + diff))
            g += gap + self.ri(p["round_trip_spacing_seconds"])
        self.mark(ents, "wash_trading", case)

    def plant_spoof(self, day: int, case: str) -> None:
        p = self.cfg["planted"]["spoofing"]
        acct, sym, side = self.pick(self.eligible), self.pick(self.m.symbols), self.side()
        g = self.start(day, p["opposite_fill_seconds"]["max"] + p["spoof_orders"]["max"])
        px, ents = self.m.price(sym, g), []
        for k in range(self.ri(p["spoof_orders"])):  # layered one second apart
            away = self.rf(p["away_bps"]) / 1e4
            lim = px * (1 - away) if side == "buy" else px * (1 + away)
            ents.append(self.order(g + k, acct, sym, side, self.ri(p["qty"]), lim, "cancelled",
                                   g + k + self.ri(p["cancel_seconds"])))
        go = g + self.ri(p["opposite_fill_seconds"])
        opp = "sell" if side == "buy" else "buy"
        ents += self.filled(go, acct, sym, opp, self.ri(self.cfg["desk"]["order_qty"]), self.m.price(sym, go))
        self.mark(ents, "spoofing", case)

    def plant_ramp(self, day: int, case: str) -> None:
        p = self.cfg["planted"]["ramping"]
        acct, sym, side = self.pick(self.eligible), self.pick(self.m.symbols), self.side()
        w = self.ri(p["window_minutes"]) * 60
        g = self.start(day, w)
        plan = [(int(self.rng.integers(w)), acct, self.ri(p["qty"])) for _ in range(self.ri(p["orders"]))]
        self.mark(self.walk(g, sym, side, plan, self.rf(p["move_pct"]) / 100), "ramping", case)

    def plant_close(self, day: int, case: str) -> None:
        """Same-side trades bunched just before the closing bell, walking the price in their direction."""
        p = self.cfg["planted"]["marking_close"]
        acct, sym, side = self.pick(self.eligible), self.pick(self.m.symbols), self.side()
        w = self.ri(p["window_minutes"]) * 60
        g = (day + 1) * self.m.spd - w
        plan = [(int(self.rng.integers(w)), acct, self.ri(p["qty"])) for _ in range(self.ri(p["orders"]))]
        self.mark(self.walk(g, sym, side, plan, self.rf(p["move_pct"]) / 100), "marking_close", case)

    def plant_insider(self, event: pd.Series, case: str) -> None:
        p = self.cfg["planted"]["insider"]
        acct = self.pick(self.eligible)
        side = "buy" if event["price_move_pct"] > 0 else "sell"
        ents = []
        for _ in range(self.ri(p["orders"])):
            g = self.before(event, p["trade_before_event_minutes"])
            ents += self.filled(g, acct, event["symbol"], side, self.ri(p["qty"]), self.m.price(event["symbol"], g))
        self.mark(ents, "insider_dealing", case)

    def before(self, event: pd.Series, lead_r: Range) -> int:
        """Random trading second `lead_r` minutes before the event, never before the first open."""
        lead_max = min(lead_r["max"], int(event["g"]) // 60 - 1)
        g = int(event["g"]) - self.ri({"min": min(lead_r["min"], lead_max), "max": lead_max}) * 60
        return g - int(self.rng.integers(60))  # off the minute boundary

    # ---- hard negatives ----
    def fast_cancel(self) -> None:
        p = self.cfg["hard_negatives"]["fast_cancels"]
        acct, sym, side = self.pick(list(self.acc["account_id"])), self.pick(self.m.symbols), self.side()
        g = self.start(self.any_day(), 2 * p["cancel_seconds"]["max"] + self.cfg["desk"]["fill_delay_seconds"]["max"])
        cancel = g + self.ri(p["cancel_seconds"])
        self.order(g, acct, sym, side, self.ri(p["qty"]), self.limit(sym, g), "cancelled", cancel)
        if self.rng.random() < p["replace_probability"]:
            g2 = cancel + self.ri(self.cfg["desk"]["fill_delay_seconds"])
            self.filled(g2, acct, sym, side, self.ri(p["qty"]), self.m.price(sym, g2))

    def large_institutional(self) -> None:
        p = self.cfg["hard_negatives"]["large_institutional"]
        sym, g = self.pick(self.m.symbols), self.start(self.any_day(), 1)
        self.filled(g, self.pick(self.institutional), sym, self.side(), self.ri(p["qty"]), self.limit(sym, g))

    def twap(self, key: str = "twap_programs", at_close: bool = False) -> None:
        p = self.cfg["hard_negatives"][key]
        acct, sym, side = self.pick(self.institutional), self.pick(self.m.symbols), self.side()
        w = self.ri(p["window_minutes"]) * 60
        g = (self.any_day() + 1) * self.m.spd - w if at_close else self.start(self.any_day(), w)
        for off in sorted(self.rng.integers(0, w, self.ri(p["child_orders"]))):
            gi = g + int(off)
            self.filled(gi, acct, sym, side, self.ri(p["child_qty"]), self.m.price(sym, gi))

    def pre_event(self, events: pd.DataFrame) -> None:
        """Large innocent trade shortly before an event, in the move's direction or against it."""
        p = self.cfg["hard_negatives"]["pre_event_trades"]
        ev = events.iloc[int(self.rng.integers(len(events)))]
        with_move = self.rng.random() < p["with_move_probability"]
        side = "buy" if (ev["price_move_pct"] > 0) == with_move else "sell"
        g = self.before(ev, p["trade_before_event_minutes"])
        self.filled(g, self.pick(list(self.acc["account_id"])), ev["symbol"], side, self.ri(p["qty"]),
                    self.m.price(ev["symbol"], g))

    def related(self) -> None:
        p = self.cfg["hard_negatives"]["related_accounts"]
        a, c = map(str, self.rng.choice(self.pick(self.multi), 2, replace=False))
        sym, side = self.pick(self.m.symbols), self.side()
        g = self.start(self.any_day(), p["opposite_gap_seconds"]["max"])
        if self.rng.random() < p["same_side_probability"]:
            g2, side2 = g + self.ri(p["same_side_gap_seconds"]), side
        else:
            g2, side2 = g + self.ri(p["opposite_gap_seconds"]), ("sell" if side == "buy" else "buy")
        qty = self.ri(self.cfg["desk"]["order_qty"])
        self.filled(g, a, sym, side, qty, self.m.price(sym, g))
        self.filled(g2, c, sym, side2, qty, self.m.price(sym, g2))

    # ---- background flow ----
    def limit(self, sym: str, g: int) -> float:
        lo = self.cfg["desk"]["limit_offset_bps"]
        return self.m.price(sym, g) * (1 + self.rng.normal(lo["mean"], lo["sd"]) / 1e4)

    def background(self) -> None:
        """Fill up to desk.n_orders with ordinary flow (busy accounts weighted up)."""
        d = self.cfg["desk"]
        ids = list(self.acc["account_id"])
        w = np.array([d["busy_account_weight"] if a in self.busy else 1.0 for a in ids])
        w /= w.sum()
        owner = self.info["beneficial_owner_id"]
        while len(self.orders) < d["n_orders"]:
            acct = ids[self.rng.choice(len(ids), p=w)]
            sym, side, qty = self.pick(self.m.symbols), self.side(), self.ri(d["order_qty"])
            g = int(self.rng.integers(self.m.n_seconds))
            px, u = self.limit(sym, g), self.rng.random()
            if u < d["fill_probability"]:
                if self.rng.random() < d["internal_cross_probability"]:
                    other = self.pick([x for x in ids if owner[x] != owner[acct]])
                    buyer, seller = (acct, other) if side == "buy" else (other, acct)
                    ob, os_ = self.order(g, buyer, sym, "buy", qty, px), self.order(g, seller, sym, "sell", qty, px)
                    self.trade(g, sym, qty, px, ob[1], os_[1])
                else:
                    self.filled(g, acct, sym, side, qty, px, self.ri(d["fill_delay_seconds"]))
            elif u < d["fill_probability"] + d["cancel_probability"]:
                self.order(g, acct, sym, side, qty, px, "cancelled",
                           min(g + self.ri(d["cancel_delay_seconds"]), self.m.day_end(g)))
            else:
                self.order(g, acct, sym, side, qty, px, "expired")

    # ---- output ----
    def frames(self) -> dict[str, pd.DataFrame]:
        """Assign time-ordered ids and return orders, trades and ground_truth tables."""
        o = pd.DataFrame(self.orders, columns=["g", "account_id", "symbol", "side", "qty", "limit_price", "status", "cancel_g"])
        o = o.sort_values("g", kind="stable")
        oid = pd.Series([f"ORD{k + 1:07d}" for k in range(len(o))], index=o.index).sort_index()
        o.insert(0, "order_id", oid[o.index].values)
        o.insert(1, "ts", self.m.to_ts(o["g"]))
        cg = o["cancel_g"]
        o["cancel_ts"] = pd.Series(self.m.to_ts(cg.fillna(0).astype("int64")), index=o.index).where(cg.notna())

        t = pd.DataFrame(self.trades, columns=["g", "symbol", "buy", "sell", "qty", "price"]).sort_values("g", kind="stable")
        tid = pd.Series([f"TRD{k + 1:07d}" for k in range(len(t))], index=t.index).sort_index()
        t.insert(0, "trade_id", tid[t.index].values)
        t.insert(1, "ts", self.m.to_ts(t["g"]))
        for col in ("buy", "sell"):
            t[f"{col}_order_id"] = t[col].map(lambda i: None if pd.isna(i) else oid[int(i)])

        gt = pd.DataFrame(self.gt, columns=["entity_type", "idx", "abuse_type", "case_id"])
        gt.insert(0, "entity_id", [oid[i] if k == "order" else tid[i] for k, i in zip(gt["entity_type"], gt["idx"])])
        return {
            "orders": o[["order_id", "ts", "account_id", "symbol", "side", "qty", "limit_price", "status", "cancel_ts"]]
            .reset_index(drop=True),
            "trades": t[["trade_id", "ts", "symbol", "buy_order_id", "sell_order_id", "qty", "price"]].reset_index(drop=True),
            "ground_truth": gt[["entity_id", "entity_type", "abuse_type", "case_id"]].drop_duplicates(["entity_type", "entity_id"]),
        }


def build_desk(cfg: dict[str, Any], bars: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Pure, seeded generation of accounts, events, orders, trades and order/trade ground truth."""
    rng = np.random.default_rng(cfg["seed"])
    m = Market(bars, cfg["market"])
    accounts = make_accounts(cfg["desk"], rng)
    events = pick_events(m, cfg["events"], rng)
    desk = Desk(cfg, m, accounts, rng)

    planters = [("wash_trading", "WASH", desk.plant_wash), ("spoofing", "SPOOF", desk.plant_spoof),
                ("ramping", "RAMP", desk.plant_ramp), ("marking_close", "CLOSE", desk.plant_close)]
    for key, tag, fn in planters:
        for i in range(cfg["planted"][key]["cases"]):
            fn(i % m.n_days, f"GT-{tag}-{i + 1:03d}")
    for i in range(cfg["planted"]["insider"]["cases"]):
        desk.plant_insider(events.iloc[i % len(events)], f"GT-INS-{i + 1:03d}")

    hn = cfg["hard_negatives"]
    for fn, n in [(desk.fast_cancel, hn["fast_cancels"]["count"]), (desk.large_institutional, hn["large_institutional"]["count"]),
                  (desk.twap, hn["twap_programs"]["count"]),
                  (lambda: desk.twap("closing_twap", at_close=True), hn["closing_twap"]["count"]), (desk.related, hn["related_accounts"]["count"]),
                  (lambda: desk.pre_event(events), hn["pre_event_trades"]["count"])]:
        for _ in range(n):
            fn()
    desk.background()

    out = desk.frames()
    events["ts"] = m.to_ts(events["g"])
    out["accounts"] = accounts
    out["events"] = events[["symbol", "ts", "event_type", "price_move_pct"]]
    return out


def write(con, tables: dict[str, pd.DataFrame]) -> None:
    """Replace desk tables (and order/trade ground truth) in DuckDB."""
    for name in ("accounts", "orders", "trades", "events"):
        con.execute(f"DELETE FROM {name}")
        con.register("df", tables[name])
        con.execute(f"INSERT INTO {name} BY NAME SELECT * FROM df")
    con.execute("DELETE FROM ground_truth WHERE entity_type IN ('order', 'trade')")
    con.register("df", tables["ground_truth"])
    con.execute("INSERT INTO ground_truth BY NAME SELECT * FROM df")


def main() -> None:
    """Generate the desk from market_bars and log a summary."""
    cfg = load_config()
    with get_conn() as con:
        bars = con.execute("SELECT * FROM market_bars").df()
        if bars.empty:
            raise SystemExit("market_bars is empty: run `python -m src.fetch_market_data` first")
        tables = build_desk(cfg, bars)
        write(con, tables)
        for name in ("accounts", "orders", "trades", "events", "ground_truth"):
            log.info("%-13s %7d rows", name, con.execute(f"SELECT count(*) FROM {name}").fetchone()[0])
        share = con.execute("SELECT 100.0 * count(*) / (SELECT count(*) FROM orders) FROM ground_truth "
                            "WHERE entity_type = 'order'").fetchone()[0]
    log.info("planted orders = %.2f %% of all orders", share)


if __name__ == "__main__":
    main()
