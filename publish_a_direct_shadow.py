"""Advance the persistent A-direct shadow books and publish a Markdown report."""

from collections import Counter
from datetime import datetime, timezone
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
            + entry_context(event)
        )
    if kind == "NEAR_EXIT":
        ticker, price = event["symbol"], quote(event["price"], currency)
        prefix = f"LET OP (NADERT EXIT): {ticker} ({book}, {price})"
        if event["trigger"] == "TIME":
            return f"{prefix} nadert de tijdstop bij het beursslot van {local_time(event['closes_at'])}." + entry_context(event)
        level = "take-profit" if event["trigger"] == "TARGET" else "stop-loss"
        return (
            f"{prefix} nadert {level} {quote(event['level'], currency)}, "
            f"nog {event['distance_pct']:.2f}% te gaan." + entry_context(event)
        )
    if kind == "MOVE_STOP_BE":
        return (
            f"STOP NAAR BREAK-EVEN: {event['symbol']} ({book}) · +1R bereikt op een gesloten 30-minutenbar"
            f" · referentie voor de brokerstop {quote(event['new_stop'], currency)}"
            " · instapprijs vóór kosten. Controleer de actuele biedprijs en bestaande stop bij je broker."
            + entry_context(event)
        )
    reason = {"WIN": "take-profit geraakt", "LOSS": "stop-loss geraakt", "TIMEOUT": "tijdstop bij beursslot"}
    ticker = event.get("symbol") or event["signal_key"].rsplit(":", 1)[0].split(":")[-1]
    return (
        f"UITSTAP: {ticker} ({book}) · {quote(event['exit_price'], currency)}"
        f" · {reason[event['outcome']]} · gerealiseerd netto {euro(event['net'])}"
        f" ({event['net_pct']:+.2f}%)." + entry_context(event)
    )


def entry_context(event):
    if not event.get("sector"):
        return ""
    strength = event.get("relative_strength")
    relative = f"{strength:+.2%}" if strength is not None else "onbekend"
    earnings = ("onbekend, controleer de cijferdatum vóór een order"
                if event["earnings_status"] == "unknown" else "geen bevestigde cijfers in de komende vijf sessies")
    return (
        f" Sector {event['sector']} · {event['market']}/{event['exchange']} · regime {event['market_regime']}"
        f" · relatieve sterkte {relative} · cijfers {earnings}."
    )


def shortlist_section(rows, freshness):
    lines = ["", "## Actieve shortlist", ""]
    if rows is None:
        return lines + ["Geen geldige dagcache beschikbaar."]
    if freshness == "stale":
        lines.extend(["Laatste geldige shortlist uit een verouderde dagcache.", ""])
    for market in ("EU", "US"):
        lines.extend([f"### {market}", ""])
        sectors = {}
        for row in rows:
            if row["market"] == market:
                sectors.setdefault(row["sector"], []).append(row)
        if not sectors:
            lines.append("Geen kandidaten.")
        for sector, candidates in sorted(sectors.items()):
            names = []
            for row in candidates:
                ticker = row["yahoo_ticker"]
                name = " ".join((row.get("company_name") or "").split())
                strength = row.get("relative_strength")
                label = f"`{ticker}`"
                if name and name != ticker:
                    label += f" {name}"
                if strength is not None:
                    label += f" ({strength:+.1%} RS)"
                names.append(label)
            lines.append(f"- **{sector}** · " + " · ".join(names))
        lines.append("")
    return lines[:-1]


def render_report(snapshot, previous_event_count=None, run_result=None):
    ledger = snapshot.ledger
    events = ledger.active_events
    signals = [event for event in events if event["kind"] == "SIGNAL"]
    epoch_start = len(ledger.events) - len(events)
    new_events = [] if previous_event_count is None else ledger.events[max(previous_event_count, epoch_start):]
    new_ids = {event["id"] for event in new_events}
    counts = Counter(event["kind"] for event in new_events)
    as_of = datetime.fromtimestamp(snapshot.checkpoint["as_of"], LOCAL_ZONE)
    lines = [
        "# A-direct shadowrapport",
        "",
        f"**Revisie {snapshot.revision}** · {as_of:%d-%m-%Y %H:%M %Z} · {len(events)} actieve logevents",
        "",
        "Publieke Yahoo Finance-koersen. Posities, instappen en uitstappen zijn gesimuleerd.",
        "",
    ]
    if previous_event_count is None:
        start = ("De zes boeken starten opnieuw met alleen kas. De vorige portefeuille staat in het auditlog."
                 if ledger.reset_time is not None else "Beginstand uit de shadowpilot van 8 december 2026.")
        lines.extend([start, ""])
    else:
        lines.extend([
            f"Deze run voegde {counts['SIGNAL']} signalen, {counts['ENTRY']} instappen, "
            f"{counts['REJECT']} afwijzingen en {counts['EXIT']} uitstappen toe. "
            f"Nadert exit: {counts['NEAR_EXIT']}. Stop naar break-even: {counts['MOVE_STOP_BE']}.",
            "",
        ])
    if run_result and run_result.get("diagnostics"):
        diagnostics = run_result["diagnostics"]
        sectors = " · ".join(
            f"{market}: " + (", ".join(f"{sector} {count}" for sector, count in counts.items()) or "geen")
            for market, counts in diagnostics["sectors"].items()
        )
        age = diagnostics["cache_age_hours"]
        cache = diagnostics["freshness"] if age is None else f"{diagnostics['freshness']} ({age} u)"
        lines.extend([
            f"Scanner: {run_result['duration_seconds']:.3f} s · regime {diagnostics['regime']} · dagcache {cache}"
            f" · intradayfeeds {diagnostics['requested']}, onbeschikbaar {diagnostics['unavailable']}.",
            "",
            f"Shortlist per regio en sector: {sectors}.",
            "",
        ])
        if "gate_counts" in diagnostics:
            gate_counts = diagnostics["gate_counts"]
            lines.extend(["Filterdiagnose (één uitkomst per opgehaalde instrumentfeed): " +
                          (", ".join(f"{key} {value}" for key, value in gate_counts.items()) or
                           "geen actieve of behouden feeds"), "",
                          "Dagcache-label betreft aanmaaktijd; de vorige afgesloten beurssessie wordt per instrument apart geverifieerd.", ""])
    actions = [action_detail(event) for event in new_events
               if event["kind"] in {"ENTRY", "MOVE_STOP_BE", "NEAR_EXIT", "EXIT"}]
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
    diagnostics = (run_result or {}).get("diagnostics") or {}
    if "shortlist" in diagnostics:
        lines.extend(shortlist_section(diagnostics["shortlist"], diagnostics["freshness"]))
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
    symbol = event.get("symbol") or event["signal_key"].rsplit(":", 1)[0].split(":")[-1]
    if kind == "ENTRY":
        return f"{local_time(event['fill_ts'])} · {symbol} × {event['quantity']} à {event['entry']:.2f}"
    if kind == "EXIT":
        return (
            f"{local_time(event['exit_ts'])} · {symbol} · {event['outcome']}"
            f" · netto {euro(event['net'])}"
        )
    recorded_at = datetime.fromisoformat(event["recorded_at"]).timestamp()
    return f"{local_time(recorded_at)} · {symbol} afgewezen · `{event['reason']}`"


def publish(state_dir=STATE_DIR, report_path=REPORT_PATH, *, cache_dir=None):
    store = StateStore(state_dir)
    before = store.load()
    options = {} if cache_dir is None else {"cache_dir": cache_dir}
    result = run(state_dir=state_dir, smoke=False, **options)
    after = store.load()
    if after.revision != result["revision"]:
        raise RuntimeError("State revision changed before rendering the report")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(report_path, render_report(after, len(before.ledger.events), result).encode("utf-8"))
    return after.revision


def reset_live(expected_revision, *, state_dir=STATE_DIR, report_path=REPORT_PATH, now=None):
    if now is None:
        now = datetime.now(timezone.utc).timestamp()
    snapshot = StateStore(state_dir).reset(expected_revision, now)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(report_path, render_report(snapshot).encode("utf-8"))
    return snapshot.revision


def ensure_daily_cache(cache_dir, *, now=None):
    """Try a bounded refresh before scanning, preserving the previous valid cache on failure."""
    import subprocess
    import sys

    from a_direct_run_support import daily_cache_gaps, is_current_daily
    from a_direct_universe import load_snapshot

    if now is None:
        now = datetime.now(timezone.utc).timestamp()
    daily = load_snapshot(cache_dir, "daily", now)
    gaps = daily_cache_gaps(daily, now)
    if is_current_daily(daily, now) and not gaps:
        print("Dagcache is actueel: vorige beurssessies bevestigd", flush=True)
        return
    print(f"Dagcache ontbreekt, is verouderd of mist beurssessies ({len(gaps)}). "
          "Inhaalrefresh (max. 120 s).", flush=True)
    for key, item in gaps.items():
        print(f"Dagcache {key}: verwacht {item['expected']}, gevonden {item['observed']} "
              f"({item['status']})", flush=True)
    try:
        subprocess.run([sys.executable, "a_direct_universe.py", "catch-up", "--directory", str(cache_dir)],
                       check=True, timeout=120)
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"::warning::Inhaalrefresh niet voltooid ({exc}). De scanner gebruikt de laatste geldige cache.",
              flush=True)
    # A successful subprocess exit alone is not proof of fresh market data.
    refreshed = load_snapshot(cache_dir, "daily", now)
    remaining = daily_cache_gaps(refreshed, now)
    if not is_current_daily(refreshed, now):
        print("::warning::Dagcache: geen actuele snapshot na inhaalrefresh.", flush=True)
    if remaining:
        print(f"::warning::Dagcache: {len(remaining)} instrumenten/benchmarks missen nog sessiebewijs.",
              flush=True)


if __name__ == "__main__":
    import argparse
    from a_direct_universe import DATA

    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--ensure-daily-cache", action="store_true")
    modes.add_argument("--reset-from-revision", type=int, metavar="REVISION",
                        help="Start fresh books only if the committed live revision matches")
    args = parser.parse_args()
    if args.ensure_daily_cache:
        ensure_daily_cache(DATA)
    elif args.reset_from_revision is None:
        print(f"Published A-direct shadow revision {publish(cache_dir=DATA)}")
    else:
        print(f"Reset A-direct live state to revision {reset_live(args.reset_from_revision)}")
