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

## Operation

The enabled heartbeat is initiated hourly on weekdays from 09:00 through 21:00 Europe/Amsterdam by a ChatGPT task that only updates this branch through the GitHub connector. It does not execute scanner code or start a Codex environment.
The heartbeat push starts GitHub Actions. This external scheduling dependency is required because main may not be changed and non-default-branch cron does not run.
A heartbeat window is bounded to 55 minutes. Within a window, EU discovery, US discovery and US PRE-ALERT have independent loops; slow deep discovery does not serialize fast checks.
The US deep loop only starts a sweep when its complete timeout budget fits. Local market session checks use Europe/Amsterdam and America/New_York.
The cadence is a five-minute target. Provider delays, long scans, GitHub queues and hourly startup gaps are observable limitations.
The old local Codex shadow-check task was paused during the migration.

To pause future scans, set enabled=false in heartbeat.json and pause the starter task. A job already running finishes within its bounded window.
The workflow has a separate concurrency group and a read-only GitHub token. Each child scanner process receives neither that token nor private secrets.
Download redirects strip Authorization before following GitHub's signed artifact-storage URL.
State checksums are verified on restore. Failed downloads do not overwrite the last usable checkpoint.

The first successful paired EU run was 46390694339. Run 46391386189 independently restored artifact 15362073903, completed both scanners and followed up 88/89 improved rows.
Its audit at 2026-11-30T09:34:33Z counted 19 quotes <=120 seconds old, 10 EARLY_RECOVERY rows, 62 DEGIRO_VERIFICATION rows, and 17 rows without a current qualifying phase.
All 89 improved financial evaluations were DATA_BLOCKED / NO_INDEPENDENT_BROKER_EVIDENCE.
The two frozen checkouts independently request provider data; their 88 versus 89 report-row counts are not, by themselves, evidence of superior trading performance.
79 selected frozen recovery/freshness/notification-safety regressions passed in that run.
US market-hours execution remains unverified until an actual US session run completes; passing synthetic regressions does not replace that check.

## Five-minute continuity verification

Run 46392196158 completed two paired EU rounds at 09:38:46Z and 09:43:48Z on 2026-11-30 after restoring run 46391386189.
The last improved round recorded 88 rows, all 88 followed up, 18 quotes <=120 seconds old, 14 EARLY_RECOVERY phases, 65 DEGIRO_VERIFICATION phases, and 9 rows without a qualifying phase.
All 88 improved financial evaluations remained DATA_BLOCKED / NO_INDEPENDENT_BROKER_EVIDENCE.
Original: 87 rows, 87 followed up, 18 quotes <=120 seconds old. Both scanners returned zero exit codes in both rounds.
79 frozen safety regressions passed. The 5.1 MiB evidence artifact is 15363717923, SHA256 a80b80b200d622f52433365cf737af116a3484513eadb3bdec81b992f4b6ea30.
The 55-minute execution window was activated after this verification. Market-opening wake-up logic will be checked against actual US market-hour output; it has not been claimed as market-verified.
A separate ChatGPT verification task is scheduled for 2026-11-30 16:10 Europe/Amsterdam. It is instructed to check real US discovery, PRE-ALERT, source ages and the actual external heartbeat.
