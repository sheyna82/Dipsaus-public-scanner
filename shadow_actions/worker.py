"""Run unmodified frozen scanner logic with a local, neutral shadow runtime."""
import json, os, sys, traceback
from pathlib import Path
from unittest.mock import patch

lane, mode, state_root = sys.argv[1:]
state_root = Path(state_root).resolve()
sys.path.insert(0, str(Path.cwd()))
import safe_runner

class ShadowStore:
    def __init__(self, mode="prealert"):
        self.path = state_root / (mode + ".json")
    def load(self):
        if not self.path.exists():
            return {"signals": {}, "shadow_initialized": True}
        return json.loads(self.path.read_text())
    def save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(state))
        temp.replace(self.path)

def neutral_hydrate():
    Path("config").mkdir(exist_ok=True)
    configs = {
        "manual_recovery_triggers.json": {"candidates": {}},
        "manual_recovery_triggers_supplemental.json": {"candidates": {}},
        "portfolio_reentry_watch.json": {"candidates": {}},
        "profit_exit_watch.json": {"positions": {}, "positions_verified_empty": True},
        "notification_quality_gate.json": {"auto_us_notify_watchlist": [], "auto_us_silent_follow": []},
    }
    for name, data in configs.items():
        target = Path("config") / name
        if not target.exists():
            temp = target.with_name(name + "." + str(os.getpid()) + ".tmp")
            temp.write_text(json.dumps(data))
            temp.replace(target)

# No private repository, notifier, or account inputs are made available.
assert not any(os.getenv(key) for key in (
    "SCANNER_STATE_TOKEN", "SCANNER_STATE_REPOSITORY", "NTFY_TOPIC", "GH_TOKEN", "GITHUB_TOKEN"))
with patch.object(safe_runner, "hydrate", neutral_hydrate), patch.object(safe_runner, "PrivateStore", ShadowStore):
    sys.argv = ["safe_runner.py", mode]
    try:
        safe_runner.main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
