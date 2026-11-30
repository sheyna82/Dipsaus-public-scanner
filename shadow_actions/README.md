# Isolated frozen DIPSAUS shadow trial

Source under test: `7e774dbedd1911cb694b2266827bf061ca62a17d`.
Original comparison source: `688969a6161e0895dd1f2a070c5e80f9d98c2d1c` (main observed 2026-11-30).

Execution uses public GitHub-hosted ubuntu-latest runners. Neither source checkout is changed.
The harness substitutes only hydration and state storage: neutral configuration and an independent artifact-backed local store.
No personal holdings/watchlists, private repository reads/writes, notification secrets, external notifications, or orders.
This is an account-free comparison, not a validation of the user's actual portfolio or broker evidence.

A push to the isolated branch starts the workflow. Non-default branch cron does not start GitHub Actions.
A separate hourly heartbeat may trigger bounded intrahour scans; that heartbeat is a scheduling dependency, not scanner execution.
Runner queues, source outages and calendar holidays can create gaps. There is no guaranteed five-minute service level.

Evidence artifacts retain complete public market reports, per-lane/mode stdout logs, source pins, state restore lineage, candidate registry, timestamps, quote ages recomputed at audit time, phase counts and actual financial rejection reasons.
The registry's observation count records repeat observations, not successful trade predictions.
Original and improved provider requests run independently: these are contemporaneous paired runs, not identical recorded-input experiments.

A failed refresh never registers the last successful report as a new observation.
Both branches retain stale/missing provider and independent broker evidence blocks.
Financial confirmation requires the unchanged source gates: whole shares, realistic costs/spread/slippage/FX, first meaningful resistance, current invalidation/bottom evidence, net profit >= EUR150 and net R/R >=2, holding 5-15 days, account/portfolio capacity and human review.
No independent broker/account inputs are supplied in this public trial, so financial execution must remain blocked.

Artifacts are retained for 30 days; the next run restores only the latest matching isolated branch artifact with matching schema and pins.
There is no write access from the scanner job. Long inactivity beyond retention requires explicit reinitialization review.
