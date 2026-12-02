"""Public research only; provider bars are not executable broker quotes."""
import json, sys, math
from datetime import datetime, timezone
from pathlib import Path
from us_momentum_recovery_discovery import chart

def main():
    source, output = map(Path, sys.argv[1:3])
    first = json.loads(source.read_text())
    rows = []
    for c in first["candidates"]:
        symbol = c["symbol"]
        discovered = datetime.fromisoformat(c["discovered_utc"])
        row = {"symbol": symbol, "discovered_utc": discovered.isoformat(),
               "reference_price_usd": c["reference_price_usd"],
               "source_observation": source.name, "execution_ready": False}
        try:
            bars = chart(symbol, "1mo", "5m")
            now = datetime.now(timezone.utc)
            valid = [b for b in bars if b["ts"] is not None and discovered.timestamp() <= b["ts"] <= now.timestamp()-300]
            if not valid:
                row["status"] = "NO_COMPLETED_POST_DISCOVERY_BAR"
            else:
                last = max(valid, key=lambda b:b["ts"])
                row.update(status="PROVIDER_BAR_ONLY", bar_start_utc=datetime.fromtimestamp(last["ts"],timezone.utc).isoformat(),
                           bar_close_usd=last["close"], completed_bar_count=len(valid),
                           observed_high_usd=max(b["high"] for b in valid),
                           observed_low_usd=min(b["low"] for b in valid),
                           window_first_bar_utc=datetime.fromtimestamp(min(b["ts"] for b in valid),timezone.utc).isoformat(),
                           bar_age_seconds=now.timestamp()-last["ts"]-300,
                           change_from_reference_pct=100*(last["close"]/c["reference_price_usd"]-1))
        except Exception as exc:
            row.update(status="PROVIDER_ERROR", error=type(exc).__name__)
        row["observed_utc"] = datetime.now(timezone.utc).isoformat()
        row["reference_quote_utc"] = c.get("reference_quote_utc")
        row["freshness_status"] = ("UNKNOWN" if "bar_age_seconds" not in row else "FRESH" if 0 <= row["bar_age_seconds"] <= 900 else "STALE")
        rows.append(row)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps({"source":source.name,"rows":rows},indent=2,allow_nan=False))
if __name__ == "__main__":
    main()
