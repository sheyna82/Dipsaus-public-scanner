# Professional early capital rotation — research plan

Priority: detect changes in demand before substantial price extension, across all sectors and industries. Separate discovery from entry. Compare against original DIPSAUS and independent ChatGPT research.

1. Audit free data coverage, latency, timestamps, completed bars, historical intraday depth and feasible universe/cadence. Start with representative sector/industry ETFs and liquid constituents; expand toward S&P 1500 only after coverage validation.
2. Test individually: time-of-day RVOL, volume acceleration, relative strength and its acceleration, RRG-inspired rotation, breadth, VWAP, volume profile, signed OHLCV volume proxy, absorption proxy and limited price extension. Do not label OHLCV proxies as true CVD or institutional flow. Investigate accessible ETF fund flows, options flow and block trades separately, including publication delays and coverage.
3. Compare combinations and ablations, including early sector rotation + breadth + volume acceleration + limited extension. Learn weights only on training data; use chronological walk-forward validation, purging overlapping horizons and untouched holdout. Include failed signals, quiet periods, sector/regime controls, survivorship and data availability limitations.
4. Measure detection lead time versus reactive baseline, false positives, missed opportunities, price extension at discovery, executable entry after signal, target hit rate, net returns, drawdown and adverse excursion over 5/10/15 sessions. Record timestamps and rejected candidates. Compare equal capital and cost assumptions; original EUR3500, EUR150 net, RR2, whole shares, manual DEGIRO verification; no automatic orders.
5. Test second entry after pullback/higher low, stock-specific volatility and historical recovery, without chasing. Keep experimental thresholds separate.
6. Repair live preview completed-bar selection and verify actual runs before prospective isolated shadow trial. No main/private changes, no paid services, no merge PR65. Preserve existing portfolio trials. Do not claim direct capital flows or predictive edge before evidence.

Status: planned, not implemented or validated.
