"""Scheduled A-direct cache and opening notification support."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

from research_prospective_a_direct import atomic_write, encode

OPENING_WINDOWS = {
    "7 8-14 * * 1-5": ("EU", "XAMS", 8, 11),
    "37 14-21 * * 1-5": ("US", "XNYS", 14, 17),
}
OPENING_STATE = Path("state/a-direct-live/opening-notifications.json")


def opening_key(schedule, created_at):
    import exchange_calendars as xc

    try:
        stamp = datetime.fromisoformat(created_at.strip())
        if stamp.tzinfo is None:
            return None
        stamp = stamp.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None

    # GitHub can attach the other cron expression to a scheduled run.
    # The UTC windows are disjoint, so the timestamp resolves the ambiguity.
    hint = OPENING_WINDOWS.get(" ".join((schedule or "").split()))
    windows = ([hint] if hint else []) + [
        window for window in OPENING_WINDOWS.values() if window != hint
    ]
    day = stamp.date().isoformat()
    for region, exchange, first_hour, end_hour in windows:
        if first_hour <= stamp.hour < end_hour and xc.get_calendar(exchange).is_session(day):
            return f"{day}:{region}"
    return None


def opening_claims(path=OPENING_STATE):
    try:
        return set(json.loads(path.read_bytes())["reserved"])
    except FileNotFoundError:
        return set()


def reserve_opening(key, path=OPENING_STATE):
    """Push the reservation before sending, under the workflow's shared concurrency group."""
    subprocess.run(["git", "pull", "--rebase", "origin", "main"], check=True, timeout=15)
    reserved = opening_claims(path)
    if key in reserved:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, encode({"reserved": sorted(reserved | {key})}) + b"\n")
    for args in (
        ["add", "--", str(path)],
        ["-c", "user.name=github-actions[bot]", "-c",
         "user.email=41898282+github-actions[bot]@users.noreply.github.com",
         "commit", "-m", f"Reserve A-direct opening notification {key}"],
        ["pull", "--rebase", "origin", "main"],
        ["push", "origin", "HEAD:refs/heads/main"],
    ):
        subprocess.run(["git", *args], check=True, timeout=15)
    return True


def is_current_daily(snapshot, now):
    """Compare with the current trading date shared by the EU and US jobs."""
    if snapshot is None:
        return False

    import exchange_calendars as xc

    zone = ZoneInfo("Europe/Amsterdam")
    day = datetime.fromtimestamp(now, zone).date()
    calendars = [xc.get_calendar(exchange) for exchange in ("XAMS", "XNYS")]
    while not any(calendar.is_session(day.isoformat()) for calendar in calendars):
        day -= timedelta(days=1)
    return datetime.fromtimestamp(snapshot["generated_at"], zone).date() == day



def prior_session_evidence(calendar, session_day, daily_bars):
    """Check instrument bars, not just snapshot generation time.

    Session labels are venue-specific, including weekends and holidays.
    Exclude the current (possibly incomplete) session and refuse unknown history.
    """
    prior_days = [point.get("date") for point in daily_bars
                  if isinstance(point.get("date"), str) and point["date"] < session_day]
    observed = max(prior_days, default=None)
    try:
        if not calendar.is_session(session_day):
            return dict(status="CALENDAR_UNVERIFIED", expected=None, observed=observed)
        expected = calendar.previous_session(session_day).date().isoformat()
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):
        return dict(status="CALENDAR_UNVERIFIED", expected=None, observed=observed)
    return dict(status="OK" if observed == expected else "DAILY_LAST_SESSION_MISSING",
                expected=expected, observed=observed)



def daily_history_evidence(exchange, now, bars):
    """The last session strictly before the local date (also on holidays)."""
    import exchange_calendars as xc
    from a_direct_universe import EXCHANGES

    calendar = xc.get_calendar(EXCHANGES[exchange][2])
    day = datetime.fromtimestamp(now, calendar.tz).date().isoformat()
    try:
        session = calendar.date_to_session(day, direction="next").date().isoformat()
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):
        return dict(status="CALENDAR_UNVERIFIED", expected=None, observed=None)
    # Exclude today even when it is a non-session date; do not accept future rows.
    return prior_session_evidence(calendar, session, [bar for bar in bars if bar["date"] < day])


def daily_cache_gaps(snapshot, now):
    """Return gaps in active/retained histories and required benchmark evidence."""
    from a_direct_universe import DAILY_BENCHMARK_VENUES

    if snapshot is None:
        return {}
    rows = snapshot.get("instruments", {})
    active = (set(snapshot.get("shortlist", [])) | set(snapshot.get("daily_retry_keys", []))
              | {k for k, row in rows.items() if "bars" in row})
    evidence = {key: daily_history_evidence(rows[key]["exchange"], now, rows[key].get("bars", []))
                for key in sorted(active)}
    dates = snapshot.get("benchmark_last_dates", {})
    for ticker, venue in DAILY_BENCHMARK_VENUES.items():
        day = dates.get(ticker)
        evidence[ticker] = daily_history_evidence(venue, now, [{"date": day}] if isinstance(day, str) else [])
    return {key: item for key, item in evidence.items() if item["status"] != "OK"}
