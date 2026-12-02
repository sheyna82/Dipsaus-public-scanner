"""Synthetic storage probe only; never use as market evidence."""
import sys
from pathlib import Path
from datetime import timedelta
from test_research_net_execution import NetExecutionTests
from research_assessment_store import append, load

mode, filename = sys.argv[1:]
path = Path(filename)
f = NetExecutionTests()
f.setUp()
discoveries = {'SYNTHETIC': {g: {'discovered_utc': (f.now-timedelta(minutes=1)).isoformat()} for g in 'ABCD'}}
if mode == 'write':
    for g in 'ABCD':
        for key, evidence in [('rejected', dict(f.e, first_meaningful_resistance_usd=103)), ('review', f.e)]:
            append(path, discoveries, symbol='SYNTHETIC', group=g,
                   evidence_id=key, evidence=evidence, now=f.now, max_risk_eur=150)
elif mode == 'read':
    rows = load(path)['SYNTHETIC']
    assert set(rows) == set('ABCD')
    for g in 'ABCD':
        assert set(rows[g]) == {'rejected','review'}
        assert rows[g]['rejected']['result']['status'] == 'MONEY_OR_RISK_BLOCKED'
        assert rows[g]['review']['result']['status'] == 'HUMAN_REVIEW_REQUIRED'
        assert not rows[g]['review']['result']['trade_ready']
    print('Verified eight synthetic assessments across four groups')
else:
    raise ValueError('Unknown mode')
