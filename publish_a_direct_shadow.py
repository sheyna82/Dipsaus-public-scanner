"""Advance the persistent A-direct shadow books and publish a Markdown report."""

from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from research_prospective_a_direct import BOOKS, MAX_HOLDING_SESSIONS, StateStore, atomic_write, run

STATE_DIR = Path("state/a-direct-live")
REPORT_PATH = Path("reports/a-direct-latest.md")
LOCAL_ZONE = ZoneInfo("Europe/Amsterdam")


def local_time(timestamp):
    return datetime.fromtimestamp(timestamp, LOCAL_ZONE).strftime("%d-%m %H:%M %Z")


def euro(amount):
    return f"€ {amount:,.2f}".translate(str.maketrans(",.", ".,"))


def quote(value, currency):
    return f"{currency} {value:.2f}"


def action_detail(event):
    kind = event["kind"]
    book = event["book"]
    currency = event["currency"]
    if kind == "ENTRY":
        signal = event["signal"]
        ticker, entry, quantity = signal["symbol"], event["entry"], event["quantity"]
        stop, target = signal["stop"], signal["target"]
        risk = (entry - stop) / entry * 100
        upside = (target - entry) / entry * 100
        generator = "ja" if signal["generator"] else "nee"
        return (
            f"INSTAP: {ticker} ({book}) · {quantity} × {quote(entry, currency)}"
            f" · positiewaarde {quote(entry * quantity, currency)} · kosten {euro(event['cost'])}. "
            f"Onderbouwing: sessiedip {signal['drop']:+.2%}, herstel vanaf sessiebodem "
            f"{signal['rebound']:+.2%}, generator {generator}. "
            f"Exitplan: stop-loss {quote(stop, currency)} ({risk:.2f}% koersrisico), "
            f"take-profit {quote(target, currency)} ({upside:.2f}% opwaarts), "
            f"netto R/R {event['recheck']['net_rr']:.2f}. "
            f"Tijdstop bij slot van handelssessie {MAX_HOLDING_SESSIONS}, met de instapsessie als dag 1."
        )
    if kind == "NEAR_EXIT":
        ticker, price = event["symbol"], quote(event["price"], currency)
        prefix = f"LET OP (NADERT EXIT): {ticker} ({book}, {price})"
        if event["trigger"] == "TIME":
            return f"{prefix} nadert de tijdstop bij het beursslot van {local_time(event['closes_at'])}."
        level = "take-profit" if event["trigger"] == "TARGET" else "stop-loss"
        return (
            f"{prefix} nadert {level} {quote(event['level'], currency)}, "
            f"nog {event['distance_pct']:.2f}% te gaan."
        )
    reason = {"WIN": "take-profit geraakt", "LOSS": "stop-loss geraakt", "TIMEOUT": "tijdstop bij beursslot"}
    ticker = event["signal_key"].split(":", 1)[0]
    return (
        f"UITSTAP: {ticker} ({book}) · {quote(event['exit_price'], currency)}"
        f" · {reason[event['outcome']]} · gerealiseerd netto {euro(event['net'])}"
        f" ({event['net_pct']:+.2f}%)."
    )


def render_report(snapshot, previous_event_count=None):
    events = snapshot.ledger.events
    signals = [event for event in events if event["kind"] == "SIGNAL"]
    new_events = [] if previous_event_count is None else events[previous_event_count:]
    new_ids = {event["id"] for event in new_events}
    counts = Counter(event["kind"] for event in new_events)
    as_of = datetime.fromtimestamp(snapshot.checkpoint["as_of"], LOCAL_ZONE)
    lines = [
        "# A-direct shadowrapport",
        "",
        f"**Revisie {snapshot.revision}** · {as_of:%d-%m-%Y %H:%M %Z} · {len(events)} logevents",
        "",
        "Publieke Yahoo Finance-koersen. Posities, instappen en uitstappen zijn gesimuleerd.",
        "",
    ]
    if previous_event_count is None:
        lines.extend(["Beginstand uit de shadowpilot van 8 december 2026.", ""])
    else:
        lines.extend([
            f"Deze run voegde {counts['SIGNAL']} signalen, {counts['ENTRY']} instappen, "
            f"{counts['REJECT']} afwijzingen en {counts['EXIT']} uitstappen toe. "
            f"Nadert exit: {counts['NEAR_EXIT']}.",
            "",
        ])
    actions = [action_detail(event) for event in new_events
               if event["kind"] in {"ENTRY", "NEAR_EXIT", "EXIT"}]
    if actions:
        lines.extend(["## Nieuwe acties", ""])
        lines.extend(f"- {action}" for action in actions)
        lines.append("")
    lines.extend(["| Boek | Kas | Open posities |", "|---|---:|---|"])
    for book in BOOKS:
        portfolio = snapshot.portfolios[book]
        positions = [
            f"{position['signal']['symbol']} × {position['quantity']}"
            for position in portfolio["open_positions"].values()
        ]
        lines.append(f"| {book} | {euro(portfolio['cash'])} | {', '.join(positions) or 'Geen'} |")

    for book, (generator_required, _, _) in BOOKS.items():
        lines.extend(["", f"## {book}", ""])
        positions = snapshot.portfolios[book]["open_positions"].values()
        for position in positions:
            symbol = position["signal"]["symbol"]
            lines.append(
                f"- **Open {symbol}** · {position['quantity']} stuks · "
                f"instap {position['entry']:.2f} in noteringsvaluta · kosten {euro(position['cost'])}"
            )

        book_events = [event for event in events if event.get("book") == book]
        eligible_signals = [event for event in signals if not generator_required or event["signal"]["generator"]]
        orders = [event for event in book_events if event["kind"] in {"ENTRY", "REJECT"}]
        exits = [event for event in book_events if event["kind"] == "EXIT"]
        for title, recent in (("Signalen", eligible_signals), ("Instappen en afwijzingen", orders), ("Uitstappen", exits)):
            lines.extend(["", f"**{title}**", ""])
            if not recent:
                lines.append("Geen.")
            # Keep recent history compact while showing every event from this run.
            start = max(0, len(recent) - 5)
            for index in range(len(recent) - 1, -1, -1):
                event = recent[index]
                is_new = event["id"] in new_ids
                if index < start and not is_new:
                    continue
                lines.append(f"- {'**Nieuw** · ' if is_new else ''}{describe(event)}")
    return "\n".join(lines) + "\n"


def describe(event):
    kind = event["kind"]
    if kind == "SIGNAL":
        signal = event["signal"]
        generator = "ja" if signal["generator"] else "nee"
        return (
            f"{local_time(signal['signal_ts'])} · {signal['symbol']} op {signal['price']:.2f}"
            f" · netto R/R {signal['financial']['net_rr']:.2f} · generator {generator}"
        )
    symbol = event["signal_key"].split(":", 1)[0]
    if kind == "ENTRY":
        return f"{local_time(event['fill_ts'])} · {symbol} × {event['quantity']} à {event['entry']:.2f}"
    if kind == "EXIT":
        return (
            f"{local_time(event['exit_ts'])} · {symbol} · {event['outcome']}"
            f" · netto {euro(event['net'])}"
        )
    recorded_at = datetime.fromisoformat(event["recorded_at"]).timestamp()
    return f"{local_time(recorded_at)} · {symbol} afgewezen · `{event['reason']}`"


def publish(state_dir=STATE_DIR, report_path=REPORT_PATH):
    store = StateStore(state_dir)
    before = store.load()
    result = run(state_dir=state_dir, smoke=False)
    after = store.load()
    if after.revision != result["revision"]:
        raise RuntimeError("State revision changed before rendering the report")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(report_path, render_report(after, len(before.ledger.events)).encode("utf-8"))
    return after.revision


if __name__ == "__main__":
    print(f"Published A-direct shadow revision {publish()}")
