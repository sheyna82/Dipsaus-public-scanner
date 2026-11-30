"""Artifact-backed isolated paired shadow trial, executed only by GitHub Actions."""
import concurrent.futures, hashlib, io, json, os, shutil, signal, subprocess, sys, threading, time, urllib.request, zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path.cwd()
OUT = ROOT / "evidence"
OUT.mkdir(exist_ok=True)
PINS = {"improved": "7e774dbedd1911cb694b2266827bf061ca62a17d",
        "original": "688969a6161e0895dd1f2a070c5e80f9d98c2d1c"}
REPO = "sheyna82/Dipsaus-public-scanner"
BRANCH = "research/shadow-actions-20261130"
SCHEMA = 1
DEADLINE = float("inf")
REGISTRY_LOCKS = {lane: threading.Lock() for lane in PINS}

def now():
    return datetime.now(timezone.utc)

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))

class ArtifactRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
        if redirected is not None:
            redirected.remove_header("Authorization")
        return redirected

def api(path):
    req = urllib.request.Request("https://api.github.com/repos/" + REPO + path, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.build_opener(ArtifactRedirect()).open(req, timeout=60) as response:
        return response.read()

def restore():
    # Search only this trial's artifacts, including evidence from failed scan runs.
    artifacts = json.loads(api("/actions/artifacts?per_page=100"))["artifacts"]
    for artifact in artifacts:
        if not artifact["name"].startswith("isolated-shadow-"):
            continue
        if artifact["expired"]:
            if (artifact.get("workflow_run") or {}).get("head_branch") == BRANCH:
                raise RuntimeError("ISOLATED_STATE_RETENTION_EXPIRED")
            continue
        run = artifact.get("workflow_run") or {}
        if run.get("head_branch") != BRANCH:
            continue
        data = api("/actions/artifacts/" + str(artifact["id"]) + "/zip")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("pins") != PINS or manifest.get("schema") != SCHEMA:
                raise RuntimeError("PRIOR_STATE_MANIFEST_MISMATCH")
            state_items = [item for item in archive.infolist()
                           if item.filename.startswith("state/") and not item.is_dir()]
            if not state_items:
                # A failed download has no state and cannot replace the last checkpoint.
                continue
            if "SHA256SUMS" not in archive.namelist() or manifest.get("status") not in ("COMPLETED", "SCAN_STEP_FAILED"):
                print("SHADOW_CHECKPOINT_INCOMPLETE_SKIP " + str(artifact["id"]), flush=True)
                continue
            checksums = {}
            for line in archive.read("SHA256SUMS").decode().splitlines():
                digest, filename = line.split("  ", 1)
                checksums[filename] = digest
            for item in archive.infolist():
                path = Path(item.filename)
                if path.is_absolute() or ".." in path.parts:
                    raise RuntimeError("INVALID_ARTIFACT_PATH")
                if path.parts and path.parts[0] == "state" and not item.is_dir():
                    content = archive.read(item)
                    if hashlib.sha256(content).hexdigest() != checksums.get(item.filename):
                        raise RuntimeError("STATE_CHECKSUM_MISMATCH")
                    target = OUT / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
        return {"status": "RESTORED", "artifact_id": artifact["id"], "source_run": run.get("id")}
    return {"status": "FIRST_RUN_EXPLICIT_INITIALIZATION"}

def session():
    current = now()
    eu = current.astimezone(ZoneInfo("Europe/Amsterdam"))
    us = current.astimezone(ZoneInfo("America/New_York"))
    return {"eu": eu.weekday() < 5 and (9, 0) <= (eu.hour, eu.minute) < (17, 30),
            "us": us.weekday() < 5 and (9, 30) <= (us.hour, us.minute) < (16, 0)}

def execute(lane, mode, folder):
    log = folder / (lane + "-" + mode + ".log")
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    env.update(SCANNER_NOTIFICATIONS_ENABLED="false")
    with log.open("w") as stream:
        try:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / "harness/shadow_actions/worker.py"),
                 lane, mode, str(OUT / "state" / lane)],
                cwd=ROOT / lane, env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            code = process.wait(timeout=min(1500, max(1, DEADLINE - time.monotonic())))
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            code = 124
    target = folder / lane / mode
    source = ROOT / lane / "reports"
    if source.exists():
        shutil.copytree(source, target, dirs_exist_ok=True)
    return {"lane": lane, "mode": mode, "returncode": code, "log": str(log.relative_to(OUT))}

def rows_for(lane, mode):
    path = OUT / "state" / lane / (mode + ".json")
    state = json.loads(path.read_text()) if path.exists() else {}
    if mode == "eu":
        report = state.get("latest_eu_report") or {}
        return report.get("candidates", []), report
    report = (state.get("latest_watch_reports") or {}).get("entries", {})
    return report.get("rows", []), report

def register(lane, mode, run_id, folder, okay):
    state_path = OUT / "state" / lane / "candidate_registry.json"
    registry = json.loads(state_path.read_text()) if state_path.exists() else {}
    rows, report = rows_for(lane, mode)
    generated = report.get("generated_utc")
    checked = now()
    # A failed refresh must never recycle a prior successful handoff.
    fresh_report = False
    if generated:
        age = (checked - datetime.fromisoformat(generated.replace("Z", "+00:00"))).total_seconds()
        fresh_report = 0 <= age <= 1500
    records = []
    seen = set()
    for row in rows if okay and fresh_report else []:
        symbol = row.get("symbol")
        if not symbol or symbol in seen:
            raise RuntimeError("INVALID_OR_DUPLICATE_CANDIDATE")
        seen.add(symbol)
        stamp = row.get("provider_1m_quote_utc") or row.get("provider_quote_utc")
        quote_age = None
        if stamp:
            quote_age = (checked - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds()
        # Keep the legacy quote metric for comparison; never treat a bar as a broker quote.
        bar = row.get("completed_minute_bar")
        reference = row.get("provider_reference")
        bar_close_age = None
        reference_age = None
        if isinstance(bar, dict) and type(bar.get("ts")) is int:
            bar_close_age = checked.timestamp() - (bar["ts"] + 60)
        if isinstance(reference, dict) and type(reference.get("ts")) is int:
            reference_age = checked.timestamp() - reference["ts"]
        prior = registry.get(mode + "|" + symbol, {})
        financial = row.get("financial_entry") or {
            "status": "DATA_BLOCKED", "reason": "NO_INDEPENDENT_BROKER_EVIDENCE",
            "trade_ready": False, "order_placement_enabled": False}
        record = {
            "symbol": symbol, "market": "EU" if mode == "eu" else "US", "observed_utc": checked.isoformat(),
            "report_generated_utc": generated, "quote_utc": stamp, "quote_age_seconds": quote_age,
            "quote_live_at_audit": quote_age is not None and 0 <= quote_age <= 120,
            "provider_freshness_at_scanner": row.get("provider_freshness_pass"),
            "structure_bar_close_age_seconds": bar_close_age,
            "structure_bar_close_fresh_at_audit": bar_close_age is not None and 0 <= bar_close_age <= 120,
            "reference_quote_age_seconds": reference_age,
            "reference_quote_fresh_at_audit": reference_age is not None and 0 <= reference_age <= 120,
            "reference_quote": reference,

            "phase": row.get("recovery_phase") or row.get("status"),
            "financial": financial, "execution_blocks": row.get("execution_blocks", []),
            "first_seen_utc": prior.get("first_seen_utc", checked.isoformat()),
            "prior_seen_utc": prior.get("last_seen_utc"),
            "observation_count": prior.get("observation_count", 0) + 1,
            "prior_phase": prior.get("phase"),
            "provider_quote": row.get("provider_1m_quote") or row.get("provider_quote"),
            "prior_provider_quote": prior.get("provider_quote"),
            "trade_ready": False, "order_placement_enabled": False}
        registry[mode + "|" + symbol] = {
            "first_seen_utc": record["first_seen_utc"], "last_seen_utc": checked.isoformat(),
            "observation_count": record["observation_count"], "phase": record["phase"],
            "last_run": run_id, "quote_utc": stamp, "provider_quote": record["provider_quote"]}
        records.append(record)
    write(state_path, registry)
    summary = {"lane": lane, "mode": mode, "report_fresh": fresh_report and okay,
               "rows": len(records), "live_quotes_at_audit": sum(r["quote_live_at_audit"] for r in records),
               "structure_bar_close_available": sum(r["structure_bar_close_age_seconds"] is not None for r in records),
               "structure_bar_close_fresh": sum(r["structure_bar_close_fresh_at_audit"] for r in records),
               "reference_quote_available": sum(r["reference_quote_age_seconds"] is not None for r in records),
               "reference_quote_fresh": sum(r["reference_quote_fresh_at_audit"] for r in records),
               "followed_up": sum(r["observation_count"] > 1 for r in records),
               "phases": dict(Counter(r["phase"] for r in records)),
               "financial_reasons": dict(Counter(r["financial"].get("reason", r["financial"].get("status")) for r in records))}
    write(folder / (lane + "-" + mode + "-candidates.json"), records)
    return summary

def main():
    global DEADLINE
    assert os.getenv("GITHUB_ACTIONS") == "true", "Only run on GitHub Actions"
    assert os.getenv("GITHUB_REPOSITORY") == REPO
    assert os.getenv("GITHUB_REF") == "refs/heads/" + BRANCH
    for lane, sha in PINS.items():
        actual = subprocess.check_output(["git", "-C", lane, "rev-parse", "HEAD"], text=True).strip()
        assert actual == sha, (lane, actual)
    manifest = {"schema": SCHEMA, "pins": PINS, "run_id": os.environ["GITHUB_RUN_ID"],
                "branch": BRANCH, "started_utc": now().isoformat(),
                "runtime": "GitHub public ubuntu-latest; no paid services; neutral account-free configuration",
                "trade_conditions": {"capital_eur": 50000, "max_positions": 6, "indicative_tranche_eur": 3500,
                "holding_days": [5,15], "minimum_net_profit_eur": 150, "minimum_net_rr": 2,
                "max_broker_spread_pct": 0.35, "max_broker_quote_age_seconds": 120,
                "whole_shares": True, "manual_degiro_only": True, "automatic_orders": False},
                "scope": "Paired frozen scanner logic; neutral local state replaces private runtime only. Provider requests are independent per lane. Not a private-account execution test."}
    write(OUT / "manifest.json", manifest)
    try:
        restored = restore()
    except Exception as exc:
        manifest.update(status="RESTORE_FAILED", failure=type(exc).__name__, finished_utc=now().isoformat())
        write(OUT / "manifest.json", manifest)
        raise
    write(OUT / "restore.json", restored)
    print("SHADOW_RESTORE " + json.dumps(restored), flush=True)
    started = time.monotonic()
    DEADLINE = started + 3300
    heartbeat_path = ROOT / "harness/shadow_actions/heartbeat.json"
    heartbeat = json.loads(heartbeat_path.read_text()) if heartbeat_path.exists() else {"enabled": True, "window_seconds": 0}
    if heartbeat.get("enabled") is not True:
        print("SHADOW_DISABLED", flush=True)
        return
    window = min(3300, max(0, int(heartbeat.get("window_seconds", 0))))
    def market_loop(market):
        iterations = 0
        failed = False
        deep_budget = 1200
        while True:
            opened = session()
            active = opened["us"] if market in ("us", "prealert") else opened["eu"]
            if not active:
                remaining = window - (time.monotonic() - started)
                if remaining <= 0 or DEADLINE - time.monotonic() < 120:
                    break
                time.sleep(min(60, remaining))
                continue
            if iterations and time.monotonic() - started >= window:
                break
            if market == "us" and DEADLINE - time.monotonic() < deep_budget:
                # Do not start a deep sweep that cannot fit; fast monitoring keeps running.
                break
            if DEADLINE - time.monotonic() < 120:
                break
            iterations += 1
            folder = OUT / (market + "-round-" + str(iterations))
            folder.mkdir()
            began = time.monotonic()
            lanes = list(PINS)
            if market == "prealert":
                lanes = []
                for lane in PINS:
                    state_path = OUT / "state" / lane / "us.json"
                    if state_path.exists() and json.loads(state_path.read_text()).get("us_routes"):
                        lanes.append(lane)
                if not lanes:
                    print("SHADOW_PREALERT_WAITING_FOR_DISCOVERY", flush=True)
            results = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(execute, lane, market, folder) for lane in lanes]
                for future in concurrent.futures.as_completed(tasks):
                    result = future.result()
                    results.append(result)
                    print("SHADOW_STEP " + json.dumps(result), flush=True)
            summaries = []
            for result in results:
                lane = result["lane"]
                if market == "us":
                    state_path = OUT / "state" / lane / "us.json"
                    state = json.loads(state_path.read_text()) if state_path.exists() else {}
                    summaries.append({"lane": lane, "mode": "us", "returncode": result["returncode"],
                                      "sweep": state.get("us_last_sweep_status"),
                                      "next_batch": state.get("us_next_batch")})
                else:
                    with REGISTRY_LOCKS[lane]:
                        summaries.append(register(lane, market, manifest["run_id"], folder,
                                                  result["returncode"] == 0))
                failed |= result["returncode"] != 0
            write(folder / "summary.json", {"steps": results, "summaries": summaries})
            print("SHADOW_ROUND " + json.dumps(summaries), flush=True)
            for path in folder.glob("*-candidates.json"):
                sample = json.loads(path.read_text())[:3]
                print("SHADOW_AUDIT_SAMPLE " + path.name + " " + json.dumps(sample), flush=True)
            if market == "us":
                deep_budget = min(1500, max(1200, time.monotonic() - began + 60))
            wait = max(0, 300 - (time.monotonic() - began))
            if time.monotonic() - started + wait >= window:
                break
            time.sleep(wait)
        return {"mode": market, "rounds": iterations, "failed": failed}

    opened = session()
    # Idle loops recheck local sessions so a 15:00 CET window also catches the 15:30 US open.
    modes = ["eu", "us", "prealert"] if any(opened.values()) else []
    print("SHADOW_ACTIVE_LOOPS " + json.dumps(modes), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        loops = list(pool.map(market_loop, modes))
    failed = any(loop["failed"] for loop in loops)
    manifest.update(finished_utc=now().isoformat(), loops=loops,
                    scan_steps_failed=failed, status="SCAN_STEP_FAILED" if failed else "COMPLETED")
    manifest["source_checkouts_unchanged"] = all(
        subprocess.run(["git", "-C", lane, "diff", "--exit-code", "HEAD"], stdout=subprocess.DEVNULL).returncode == 0
        for lane in PINS)
    if not manifest["source_checkouts_unchanged"]:
        failed = True
        manifest.update(status="SOURCE_CHECKOUT_MUTATED", scan_steps_failed=True)
    write(OUT / "manifest.json", manifest)
    with (OUT / "SHA256SUMS").open("w") as stream:
        for path in sorted(OUT.rglob("*")):
            if path.is_file() and path.name != "SHA256SUMS":
                stream.write(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + str(path.relative_to(OUT)) + "\n")
    if failed:
        raise SystemExit("A scanner step failed; evidence retained, no successful repair claimed.")

if __name__ == "__main__":
    main()
