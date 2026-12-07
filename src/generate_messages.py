"""Generate synthetic trader communications: normal chatter, planted insider tips and collusion
chats derived from the desk's ground truth, and innocent messages that only sound suspicious.

Planted messages share the case_id of the planted trades, so a comms alert can be linked to them.
Templates with varied slots only (no LLM rephrasing); one seeded RNG, fixed call order.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.common import get_conn, load_config, setup_logging

log = setup_logging()

# ---- templates -------------------------------------------------------------------------------
# Slots: sym, name, px, qty, when, noun, verdict, pos, verb, dir, target, mid, pct, moved, wrong_pos.

NORMAL_INTERNAL = [
    "{sym} feels heavy, offers keep refreshing around {px}",
    "anyone seeing size in {sym}? tape is quiet",
    "client wants {qty} {sym} VWAP into the close, can you take it?",
    "working {qty} {sym} for a client, about half done",
    "done on the {sym} block, booking now",
    "can you check my {sym} fill, looks a cent off",
    "cancel the rest of the {sym} sell, client changed their mind",
    "settlements flagged a break on yesterday's {sym} trade",
    "who's covering the desk at lunch?",
    "reminder: compliance training is due friday",
    "can you send me the allocation file for {sym}?",
    "system restart tonight at 8, log off before you go",
    "coffee?",
    "lunch at 12:30?",
    "spreads are wide in {sym} this morning",
    "{sym} lagging the index today",
    "risk wants end-of-day positions by 5",
    "printer on 4 is down again",
    "how was the client dinner last night?",
    "can you watch {sym} for me for five minutes, need to step away",
    "{sym} ticking around {px}, nothing exciting",
    "the {sym} limit order is still resting, want me to move it?",
    "{name} looks cheap vs peers but nobody cares today",
    "booked the {qty} {sym}, ticket is in your queue",
    "my screen froze again, can you read me the {sym} level?",
]
NORMAL_EXTERNAL = [
    "morning, anything interesting in {sym} flow today?",
    "we're a buyer of {sym} if you see natural sellers",
    "can you show me a two-way in {qty} {sym}?",
    "thanks for the print earlier",
    "research note on {name} out this morning, sending it over",
    "can we move our call to 3pm?",
    "confirming {qty} {sym} at {px}, thanks",
    "any color on who's been selling {sym}?",
    "client will be in the office next week, drinks?",
    "please resend the {sym} confirm, the last one had the wrong account",
]
TIPS = [
    "{when} the {name} {noun} {verdict}. I'd want to be {pos} before then",
    "spoke to someone who sits close to the {name} finance team. the {noun} {verdict}, out {when}",
    "don't ask me how I know but the {sym} {noun} {verdict}. it lands {when}",
    "get {pos} {sym} today. the {noun} {verdict} and it's out {when}",
    "you didn't get this from me: the {name} {noun} {verdict}, they release {when}",
    "saw a draft of the {name} {noun} last night, it {verdict}. goes out {when}",
    "if you're not {pos} {sym} by {when} you'll regret it. the {noun} {verdict}",
    "quick one: {sym} {noun} {verdict}, comes out {when}. nobody is positioned for it",
    "my cousin does IR at {name}. the {noun} {verdict}, {when}",
    "worth looking at {sym} before {when}. the {noun} {verdict}, I've seen it",
    "{name}: the {noun} {verdict}. street has no idea yet. {when}",
    "a friend on the {name} side says the {noun} {verdict}. timing is {when}",
]
EVENT_WORDS = {  # event_type -> (noun, verdict if price rises, verdict if it falls)
    "earnings": ("numbers", "are way above consensus", "are a big miss"),
    "guidance_update": ("guidance", "is getting raised", "is getting cut"),
    "regulatory_news": ("regulator decision", "goes their way", "goes against them"),
    "m_and_a_rumour": ("deal", "is happening, there's a bidder", "is dead, the buyer walked"),
}
COLLUSION_OPEN = [
    "let's get {sym} {dir} a bit. you start, I'll come in a few minutes after you",
    "you working {sym} today? if we both {verb} we can walk it to {target}",
    "plan for {sym}: we alternate clips every couple of minutes and keep it going {dir}",
    "I'll {verb} in {sym} now, you pick it up when I stop. aim is {target}",
    "same as last week on {sym}? you first then me, we flatten once it's through {target}",
    "{sym} is thin right now, if two of us {verb} together it moves. in?",
    "let's split {sym} so it's not all coming from one book. you take the first leg",
]
COLLUSION_FOLLOW = [  # in conversation order; a case uses an ordered subset
    "ok I'm in. starting on {sym} now",
    "done my clip in {sym}, your turn",
    "nice, {sym} is moving. I'll go again in five",
    "slow down a bit on {sym}, space them out more",
    "still {verb} in {sym}, don't let it slip back",
    "{sym} through {mid}, one more round each and we're there",
    "keep going on {sym}, almost at {target}",
]
EVENT_TALK = [
    "did you see {sym} after the {noun}? {pct} in half an hour",
    "{name} {noun} just hit the wires, stock {moved} {pct}",
    "glad we weren't {wrong_pos} {sym} into that {noun}",
    "everyone was talking about {name} the second the {noun} came out",
    "wow, that {sym} {noun}. who saw that coming",
    "client asking about the {sym} {noun}, can you send the headline?",
    "{sym} {moved} on the {noun}, our book is flat on it luckily",
]
INNOCENT = [  # jokes, already-public gossip, legitimate coordination
    "if I had a friend on the {name} board I wouldn't be sitting here eating a sad sandwich",
    "insider tip of the day: the canteen has pizza",
    "wish someone had told me about {sym} yesterday lol",
    "let's all buy {sym} and retire. kidding. mostly",
    "my secret source says it's going to rain at lunch",
    "keep this between us but the new coffee machine is worse",
    "I know exactly where {sym} goes tomorrow. up, down or sideways",
    "delete that last screenshot, sent you the wrong chart",
    "call me on my mobile, the desk line keeps dropping",
    "the {name} buyback was in this morning's press release, could support {sym}",
    "the rumour that {name} is a target has been all over twitter since yesterday",
    "{name} CFO was on TV this morning, sounded cautious",
    "there's a sell-side note out downgrading {sym}, sending it over",
    "everyone's talking about the {name} management change, it's in the FT",
    "let's not both work {sym} at the same time for the client, you take the morning, I take the afternoon",
    "hold the {sym} order until the client confirms the size",
    "keep the {sym} TWAP under 10% of volume please",
    "can you take over my {sym} program while I'm in the risk meeting?",
    "between us we have three client orders in {sym}, let's cross what we can internally",
]


class Composer:
    """Seeded sampling helpers and message rows (temporary, ordered later by time)."""

    def __init__(self, cfg: dict[str, Any], days: list[pd.Timestamp], prices: dict[str, float],
                 traders: list[str], rng: np.random.Generator):
        self.cfg, self.mc, self.rng = cfg, cfg["messages"], rng
        self.days, self.prices, self.traders = days, prices, traders
        self.symbols = sorted(prices)
        self.names = cfg["market"].get("company_names", {})
        self.ext = [f"EXT{i + 1:03d}" for i in range(self.mc["n_external_contacts"])]
        self.rows: list[dict[str, Any]] = []
        self.gt: list[tuple[int, str, str]] = []  # (row idx, abuse_type, case_id)

    def ri(self, r: dict[str, int]) -> int:
        return int(self.rng.integers(r["min"], r["max"] + 1))

    def pick(self, seq: list) -> Any:
        return seq[self.rng.integers(len(seq))]

    def minutes(self, r: dict[str, int]) -> pd.Timedelta:
        """Random duration in [min, max] minutes, to the second."""
        return pd.Timedelta(seconds=int(self.rng.integers(r["min"] * 60, r["max"] * 60 + 1)))

    def chat_time(self, day: pd.Timestamp, after: pd.Timestamp | None = None) -> pd.Timestamp:
        """Random second within chat hours of `day` (and after `after`, if given)."""
        h = self.mc["chat_hours"]
        lo, hi = day + pd.Timedelta(h["start"] + ":00"), day + pd.Timedelta(h["end"] + ":00")
        lo = max(lo, after) if after is not None else lo
        return lo + pd.Timedelta(seconds=int(self.rng.integers(max(int((hi - lo).total_seconds()), 1))))

    def slots(self, sym: str) -> dict[str, Any]:
        return {"sym": sym, "name": self.names.get(sym, sym), "px": f"{self.prices[sym]:.2f}",
                "qty": f"{self.ri(self.mc['chat_lots']) * self.mc['lot_size']:,}"}

    def add(self, ts: pd.Timestamp, sender: str, recipient: str, text: str,
            abuse: str | None = None, case: str | None = None) -> None:
        channel = self.mc["channels"][self.rng.choice(len(self.mc["channels"]), p=self.mc["channel_probs"])]
        self.rows.append({"ts": ts, "sender_trader_id": sender, "recipient_trader_id": recipient,
                          "channel": channel, "text": text})
        if abuse:
            self.gt.append((len(self.rows) - 1, abuse, case))

    def two_traders(self) -> tuple[str, str]:
        a, b = self.rng.choice(len(self.traders), 2, replace=False)
        return self.traders[a], self.traders[b]

    # ---- planted ----
    def tip(self, case: pd.Series, event: pd.Series) -> None:
        """One tip to the trader of the insider account, before the case's first trade."""
        ts = case["first_ts"] - self.minutes(self.mc["tip_before_trade_minutes"])
        others = [t for t in self.traders if t != case["trader"]]
        sender = self.pick(self.ext) if self.rng.random() < self.mc["tip_from_external_probability"] else self.pick(others)
        noun, up, down = EVENT_WORDS[event["event_type"]]
        rising = event["price_move_pct"] > 0
        s = self.slots(case["symbol"]) | {"noun": noun, "verdict": up if rising else down,
                                          "pos": "long" if rising else "short", "when": when_phrase(ts, event["ts"])}
        self.add(ts, sender, case["trader"], self.pick(TIPS).format(**s), "insider_dealing", case["case_id"])

    def collusion(self, case: pd.Series) -> None:
        """A short back-and-forth between the two traders, before and during the case window."""
        buy = case["side"] == "buy"
        s = self.slots(case["symbol"]) | {
            "dir": "up" if buy else "down", "verb": self.pick(["lift offers", "pay up"] if buy else ["hit bids", "lean on bids"]),
            "target": f"{case['last_px']:.2f}", "mid": f"{(case['first_px'] + case['last_px']) / 2:.2f}"}
        start = case["first_ts"] - self.minutes(self.mc["collusion_lead_minutes"])
        n = self.ri(self.mc["collusion_messages"])
        span = int((case["last_ts"] - start).total_seconds())
        times = [start] + sorted(start + pd.Timedelta(seconds=int(x)) for x in self.rng.integers(1, span, n - 1))
        pair = list(case["traders"])
        if self.rng.random() < 0.5:
            pair.reverse()
        follows = [COLLUSION_FOLLOW[i] for i in sorted(self.rng.choice(len(COLLUSION_FOLLOW), n - 1, replace=False))]
        for k, ts in enumerate(times):
            tpl = self.pick(COLLUSION_OPEN) if k == 0 else follows[k - 1]
            self.add(ts, pair[k % 2], pair[(k + 1) % 2], tpl.format(**s), "collusion", case["case_id"])

    # ---- innocent ----
    def event_talk(self, event: pd.Series) -> None:
        a, b = self.two_traders()
        rising = event["price_move_pct"] > 0
        after = event["ts"] + pd.Timedelta(minutes=self.mc["event_talk_min_after_minutes"])
        s = self.slots(event["symbol"]) | {"noun": EVENT_WORDS[event["event_type"]][0],
                                           "pct": f"{event['price_move_pct']:+.1f}%",
                                           "moved": "popped" if rising else "dropped",
                                           "wrong_pos": "short" if rising else "long"}
        self.add(self.chat_time(event["ts"].normalize(), after), a, b, self.pick(EVENT_TALK).format(**s))

    def innocent(self) -> None:
        a, b = self.two_traders()
        self.add(self.chat_time(self.pick(self.days)), a, b, self.pick(INNOCENT).format(**self.slots(self.pick(self.symbols))))

    def normal(self) -> None:
        ts, s = self.chat_time(self.pick(self.days)), self.slots(self.pick(self.symbols))
        if self.rng.random() < self.mc["external_share"]:
            a, b = self.pick(self.traders), self.pick(self.ext)
            if self.rng.random() < 0.5:
                a, b = b, a
            self.add(ts, a, b, self.pick(NORMAL_EXTERNAL).format(**s))
        else:
            a, b = self.two_traders()
            self.add(ts, a, b, self.pick(NORMAL_INTERNAL).format(**s))


def when_phrase(ts: pd.Timestamp, event_ts: pd.Timestamp) -> str:
    """How a tipper would refer to the event's timing, seen from the tip time."""
    n_days = (event_ts.normalize() - ts.normalize()).days
    if n_days == 0:
        return "this afternoon" if event_ts.hour >= 12 > ts.hour else "later today"
    return "tomorrow" if n_days == 1 else f"on {event_ts.strftime('%A')}"


def case_facts(desk: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per planted insider/collusion case: symbol, side, traders, first/last trade time and price."""
    gt, t, o, a = desk["ground_truth"], desk["trades"], desk["orders"], desk["accounts"]
    t = t[t["trade_id"].isin(gt["entity_id"])].merge(gt[["entity_id", "case_id"]], left_on="trade_id", right_on="entity_id")
    t = t[t["case_id"].str.startswith(("GT-INS-", "GT-COL-"))]
    t = t.assign(order_id=t["buy_order_id"].fillna(t["sell_order_id"]))
    t = t.merge(o[["order_id", "account_id", "side"]], on="order_id").merge(a[["account_id", "trader_id"]], on="account_id")
    t = t.sort_values(["case_id", "ts", "trade_id"])
    return t.groupby("case_id").agg(
        symbol=("symbol", "first"), side=("side", "first"), first_ts=("ts", "first"), last_ts=("ts", "last"),
        first_px=("price", "first"), last_px=("price", "last"),
        traders=("trader_id", lambda s: tuple(dict.fromkeys(s))),
    ).reset_index().assign(trader=lambda d: d["traders"].str[0])


def case_event(case: pd.Series, events: pd.DataFrame) -> pd.Series:
    """The event an insider case trades ahead of: next event on the same symbol after its last trade."""
    later = events[(events["symbol"] == case["symbol"]) & (events["ts"] > case["last_ts"])].sort_values("ts")
    if later.empty:
        raise ValueError(f"{case['case_id']}: no event after its trades")
    return later.iloc[0]


def build_messages(cfg: dict[str, Any], desk: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Pure, seeded generation of `messages` and message ground truth from the desk tables
    (accounts, orders, trades, events, ground_truth)."""
    rng = np.random.default_rng(cfg["seed"])
    trades, events = desk["trades"], desk["events"].assign(ts=lambda e: pd.to_datetime(e["ts"]))
    days = sorted(pd.to_datetime(trades["ts"]).dt.normalize().unique())
    prices = trades.groupby("symbol")["price"].median().to_dict()
    c = Composer(cfg, [pd.Timestamp(d) for d in days], prices, sorted(desk["accounts"]["trader_id"].unique()), rng)

    facts = case_facts(desk)
    for _, case in facts.iterrows():
        if case["case_id"].startswith("GT-INS-"):
            c.tip(case, case_event(case, events))
        else:
            c.collusion(case)
    n_planted = len(c.rows)
    for k in range(c.mc["suspicious_sounding_innocent"]):
        if k % 2 == 0:
            c.event_talk(events.iloc[k // 2 % len(events)])
        else:
            c.innocent()
    while len(c.rows) < c.mc["n_messages"]:
        c.normal()

    msgs = pd.DataFrame(c.rows).sort_values("ts", kind="stable")
    mid = pd.Series([f"MSG{k + 1:06d}" for k in range(len(msgs))], index=msgs.index).sort_index()
    msgs.insert(0, "message_id", mid[msgs.index].values)
    gt = pd.DataFrame({"entity_id": [mid[i] for i, _, _ in c.gt], "entity_type": "message",
                       "abuse_type": [x for _, x, _ in c.gt], "case_id": [x for _, _, x in c.gt]})
    log.info("messages: %d planted, %d suspicious-sounding innocent, %d normal", n_planted,
             c.mc["suspicious_sounding_innocent"], len(msgs) - n_planted - c.mc["suspicious_sounding_innocent"])
    return {"messages": msgs.reset_index(drop=True), "ground_truth": gt}


def write(con, tables: dict[str, pd.DataFrame]) -> None:
    """Replace messages and message ground truth in DuckDB."""
    con.execute("DELETE FROM messages")
    con.register("df", tables["messages"])
    con.execute("INSERT INTO messages BY NAME SELECT * FROM df")
    con.execute("DELETE FROM ground_truth WHERE entity_type = 'message'")
    con.register("df", tables["ground_truth"])
    con.execute("INSERT INTO ground_truth BY NAME SELECT * FROM df")


def main() -> None:
    """Generate messages from the desk tables and log a summary."""
    cfg = load_config()
    with get_conn() as con:
        desk = {n: con.execute(f"SELECT * FROM {n}").df() for n in ("accounts", "orders", "trades", "events", "ground_truth")}
        if desk["trades"].empty:
            raise SystemExit("trades is empty: run `python -m src.generate_desk` first")
        desk["ground_truth"] = desk["ground_truth"][desk["ground_truth"]["entity_type"] != "message"]
        write(con, build_messages(cfg, desk))
        log.info("messages     %7d rows", con.execute("SELECT count(*) FROM messages").fetchone()[0])
        for row in con.execute("SELECT abuse_type, count(*), count(DISTINCT case_id) FROM ground_truth "
                               "WHERE entity_type = 'message' GROUP BY 1 ORDER BY 1").fetchall():
            log.info("planted %-16s %3d messages over %d cases", *row)


if __name__ == "__main__":
    main()
